"""One durable SQLite queue and one inference worker per installation."""
import base64
import hashlib
import hmac
import json
import os
import sqlite3
import shutil
import re
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from .pipeline import Pipeline, validate_reference, normalize_reference

ROOT = Path(os.environ.get('SPEECH_DATA', './data'))
ROOT.mkdir(parents=True, exist_ok=True)
TOKEN = os.environ.get('SPEECH_TOKEN', '')
if len(TOKEN) < 32:
    raise RuntimeError('Set SPEECH_TOKEN to a random secret of at least 32 characters')
PIPE = None
MODEL_LOCK = threading.Lock()


@contextmanager
def db():
    conn = sqlite3.connect(ROOT / 'jobs.sqlite', timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA secure_delete=ON')
    try:
        with conn:
            yield conn
    finally:
        conn.close()


with db() as conn:
    conn.execute('CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, requestkey TEXT UNIQUE, '
                 'digest TEXT, payload TEXT, status TEXT, result TEXT, created REAL)')


def worker(stop):
    global PIPE
    with db() as conn:
        conn.execute("UPDATE jobs SET status='queued' WHERE status='running'")
    while not stop.is_set():
        with db() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
            if row:
                conn.execute("UPDATE jobs SET status='running' WHERE id=?", (row['id'],))
        if not row:
            stop.wait(1)
            continue
        try:
            with MODEL_LOCK:
                if PIPE is None:
                    PIPE = Pipeline(ROOT)
                def progress(done, total, started):
                    with db() as conn:
                        current = conn.execute('SELECT status FROM jobs WHERE id=?', (row['id'],)).fetchone()
                        if current['status'] == 'deleted':
                            raise RuntimeError('job_deleted')
                        conn.execute("UPDATE jobs SET result=? WHERE id=?", (json.dumps({
                            'done_slides': done, 'total_slides': total,
                            'elapsed_seconds': round(time.time() - started)}), row['id']))
                result = PIPE.run(row['id'], json.loads(row['payload']), progress_cb=progress)
            status = 'done'
        except Exception:
            # Do not return model exceptions, source text or filesystem paths to clients.
            result, status = {'error': 'synthesis_failed'}, 'failed'
        with db() as conn:
            conn.execute("UPDATE jobs SET status=?,result=?,payload=? WHERE id=? AND status != 'deleted'",
                         (status, json.dumps(result), '{}', row['id']))
            deleted = conn.execute('SELECT status FROM jobs WHERE id=?', (row['id'],)).fetchone()['status'] == 'deleted'
        if deleted:
            shutil.rmtree(ROOT / row['id'], ignore_errors=True)


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    thread = threading.Thread(target=worker, args=(stop,), daemon=True)
    thread.start()
    yield
    stop.set()
    thread.join(timeout=5)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None)


class LimitBody:
    """Bound buffering before FastAPI parses base64 JSON uploads."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope.get('path') == '/v1/import-finetune':
            return await self.app(scope, receive, send)
        messages, total = [], 0
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                return
            total += len(message.get('body', b''))
            if total > (145 if scope.get('path') == '/v1/normalize-reference' else (75 if scope.get('path') == '/v1/documents/validate-audio' else (29 if scope.get('path') == '/v1/documents/extract' else 8))) * 1024 * 1024:
                await send({'type': 'http.response.start', 'status': 413, 'headers': []})
                await send({'type': 'http.response.body', 'body': b'request_too_large'})
                return
            messages.append(message)
            if not message.get('more_body', False):
                break
        async def replay():
            if messages:
                return messages.pop(0)
            return await receive()
        await self.app(scope, replay, send)


app.add_middleware(LimitBody)


async def auth(request: Request):
    if not hmac.compare_digest(request.headers.get('Authorization', ''), 'Bearer ' + TOKEN):
        raise HTTPException(401, 'unauthorized')


class Slide(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=10000)


class Job(BaseModel):
    requestkey: str = Field(pattern=r'^[a-zA-Z0-9_-]{1,100}$')
    owner: int = Field(gt=0)
    slides: list[Slide] = Field(min_length=1, max_length=120)
    voice: str = Field(min_length=1, max_length=200)
    speed: float = Field(default=1, ge=0.8, le=1.2)
    pitch: float = Field(default=0, ge=-3, le=3)
    reference: str = Field(default='', max_length=7000000)
    consent: bool = False


@app.get('/v1/health', dependencies=[Depends(auth)])
def health():
    return {'status': 'ok', 'model_loaded': PIPE is not None}


@app.get('/v1/voices', dependencies=[Depends(auth)])
def voices():
    global PIPE
    if PIPE is None:
        with MODEL_LOCK:
            if PIPE is None:
                PIPE = Pipeline(ROOT)
    return PIPE.voices()


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    voice: str = Field(default='', max_length=200)
    speed: float = Field(default=1, ge=0.8, le=1.2)
    pitch: float = Field(default=0, ge=-3, le=3)
    reference: str = Field(default='', max_length=7000000)


@app.post('/v1/speak', dependencies=[Depends(auth)])
def speak(req: SpeakRequest):
    global PIPE
    try:
        with MODEL_LOCK:
            if PIPE is None:
                PIPE = Pipeline(ROOT)
            target = PIPE.speak(req.text, req.voice, req.speed, req.pitch, req.reference)
    except ValueError as error:
        raise HTTPException(422, str(error))
    except Exception:
        raise HTTPException(500, 'synthesis_failed')
    return FileResponse(target, media_type='audio/wav')


@app.post('/v1/jobs', dependencies=[Depends(auth)], status_code=202)
def submit(job: Job):
    if sum(len(s.text) for s in job.slides) > 50000:
        raise HTTPException(422, 'script_too_large')
    if any(not s.text.strip() or not s.title.strip() for s in job.slides):
        raise HTTPException(422, 'empty_slide')
    if job.reference:
        if not job.consent:
            raise HTTPException(422, 'consent_required')
        try:
            validate_reference(job.reference)
        except Exception:
            raise HTTPException(422, 'invalid_reference_wav')
    payload = job.model_dump_json()
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        old = conn.execute('SELECT id,digest FROM jobs WHERE requestkey=?', (job.requestkey,)).fetchone()
        if old:
            if old['digest'] != digest:
                raise HTTPException(409, 'request_conflict')
            return {'id': old['id']}
        if conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0] >= 100:
            raise HTTPException(429, 'queue_full')
        ident = uuid4().hex
        conn.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?)',
                     (ident, job.requestkey, digest, payload, 'queued', 'null', time.time()))
    return {'id': ident}


def getjob(ident):
    with db() as conn:
        row = conn.execute('SELECT * FROM jobs WHERE id=?', (ident,)).fetchone()
    if row is None:
        raise HTTPException(404, 'not_found')
    return row


@app.get('/v1/jobs/{ident}', dependencies=[Depends(auth)])
def status(ident: str):
    row = getjob(ident)
    return {'id': ident, 'status': row['status'], 'result': json.loads(row['result'])}


class DeleteJob(BaseModel):
    requestkey: str


@app.post('/v1/jobs/{ident}/delete', dependencies=[Depends(auth)])
def delete_job(ident: str, request: DeleteJob):
    if not re.fullmatch(r'[a-f0-9]{32}', ident):
        raise HTTPException(404, 'not_found')
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute('SELECT * FROM jobs WHERE id=?', (ident,)).fetchone()
        if row is None:
            return {'deleted': True}
        if not hmac.compare_digest(row['requestkey'], request.requestkey):
            raise HTTPException(403, 'forbidden')
        conn.execute("UPDATE jobs SET status='deleted',payload='{}',result='null' WHERE id=?", (ident,))
    if row['status'] in ('queued', 'done', 'failed'):
        shutil.rmtree(ROOT / ident, ignore_errors=True)
    return {'deleted': True}


@app.get('/v1/jobs/{ident}/audio', dependencies=[Depends(auth)])
def audio(ident: str):
    row = getjob(ident)
    if row['status'] != 'done':
        raise HTTPException(409, 'not_ready')
    return FileResponse(ROOT / row['id'] / 'audio.wav', media_type='audio/wav')


class Reference(BaseModel):
    reference: str = Field(max_length=7000000)


@app.post('/v1/validate-reference', dependencies=[Depends(auth)])
def validate(reference: Reference):
    try:
        validate_reference(reference.reference)
    except Exception:
        raise HTTPException(422, 'invalid_reference_wav')
    return {'valid': True}


class ReferenceUpload(BaseModel):
    content: str = Field(max_length=145000000)
    kind: str = Field(pattern=r'^(wav|mp3|m4a|flac|ogg)$')


@app.post('/v1/normalize-reference', dependencies=[Depends(auth)])
def normalize(upload: ReferenceUpload):
    try:
        return {'reference': normalize_reference(upload.content, upload.kind, max_mb=100)}
    except Exception:
        raise HTTPException(422, 'invalid_reference_audio')


@app.post('/v1/import-finetune', dependencies=[Depends(auth)])
async def import_finetune(request: Request):
    global PIPE
    import tempfile
    name_b64 = request.headers.get('X-Voice-Name-B64') or ''
    desc_b64 = request.headers.get('X-Voice-Desc-B64') or ''
    try:
        name = base64.b64decode(name_b64).decode('utf-8').strip() if name_b64 else (request.headers.get('X-Voice-Name') or '').strip()
        desc = base64.b64decode(desc_b64).decode('utf-8').strip() if desc_b64 else (request.headers.get('X-Voice-Desc') or '').strip()
    except Exception:
        raise HTTPException(422, 'invalid_voice_headers')
    if not name or len(name) > 200:
        raise HTTPException(422, 'invalid_voice_name')
    with tempfile.NamedTemporaryFile(prefix='ft-', suffix='.zip', delete=False) as tmp:
        tmp_path = Path(tmp.name)
        total = 0
        try:
            async for chunk in request.stream():
                total += len(chunk)
                if total > 500 * 1024 * 1024:
                    raise HTTPException(413, 'archive_too_large')
                tmp.write(chunk)
            tmp.flush()
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
    try:
        with MODEL_LOCK:
            if PIPE is None:
                PIPE = Pipeline(ROOT)
            return PIPE.import_finetune_archive(tmp_path, name, desc or 'Giọng giảng viên đã huấn luyện')
    except ValueError as error:
        raise HTTPException(422, str(error))
    except Exception:
        raise HTTPException(422, 'invalid_finetune_archive')
    finally:
        tmp_path.unlink(missing_ok=True)


class DocumentUpload(BaseModel):
    kind: str = Field(pattern=r'^(pdf|pptx|txt)$')
    content: str = Field(max_length=15000000)
    consent: bool = False


class ExplainSlide(BaseModel):
    title: str = Field(max_length=200)
    text: str = Field(max_length=10000)
    notes: str = Field(default='', max_length=10000)


class ExplainRequest(BaseModel):
    slides: list[ExplainSlide] = Field(min_length=1, max_length=15)
    audience: str = Field(default='Sinh viên mới bắt đầu', max_length=500)
    objectives: str = Field(default='', max_length=2000)
    consent: bool = False


@app.get('/v1/documents/config', dependencies=[Depends(auth)])
def document_config():
    return {'enabled': False, 'provider': 'Configure personal Gemini key in Moodle', 'model': ''}


@app.post('/v1/documents/extract', dependencies=[Depends(auth)])
def extract_document(document: DocumentUpload):
    from .documents import extract_isolated
    try:
        return extract_isolated(document.content, document.kind)
    except ValueError as error:
        raise HTTPException(422, str(error))
    except Exception:
        raise HTTPException(422, 'Không đọc được nội dung. Kiểm tra định dạng, giới hạn dung lượng hoặc cấu hình Gemini.')


class AudioValidation(BaseModel):
    kind: str = Field(pattern=r'^(mp3|wav|m4a)$')
    content: str = Field(max_length=70000000)


@app.post('/v1/documents/validate-audio', dependencies=[Depends(auth)])
def validate_audio_document(document: AudioValidation):
    from .documents import validate_audio
    try:
        return validate_audio(document.content, document.kind)
    except Exception:
        raise HTTPException(422, 'Audio không hợp lệ. Tối đa 50 MB / 45 phút.')


@app.post('/v1/documents/explain', dependencies=[Depends(auth)])
def explain_document(request: ExplainRequest):
    raise HTTPException(410, 'Use personal Gemini configuration in Moodle.')
