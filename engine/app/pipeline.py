"""Local synthesis. No hosted speech API or remote reference URLs."""
import base64
import hashlib
import io
import json
import os
import re
import subprocess
import wave
from pathlib import Path


def split_text(text, limit=350):
    words = re.sub(r'\s+', ' ', text).strip().split(' ')
    parts, current = [], ''
    for word in words:
        if len(word) > limit:
            raise ValueError('word_too_long')
        if len(current) + len(word) + 1 > limit and current:
            parts.append(current)
            current = ''
        current = (current + ' ' + word).strip()
        if current and current[-1] in '.!?;':
            parts.append(current)
            current = ''
    if current:
        parts.append(current)
    if not parts:
        raise ValueError('empty_text')
    return parts


def validate_reference(encoded):
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > 5 * 1024 * 1024:
        raise ValueError('reference_too_large')
    with wave.open(io.BytesIO(raw), 'rb') as wav:
        duration = wav.getnframes() / wav.getframerate()
        if (not 3 <= duration <= 30 or wav.getnchannels() not in (1, 2)
                or wav.getsampwidth() != 2 or not 8000 <= wav.getframerate() <= 96000):
            raise ValueError('reference_requires_3_to_30_seconds_pcm16_wav')
        samples = wav.readframes(wav.getnframes())
        if len(samples) != wav.getnframes() * wav.getnchannels() * wav.getsampwidth():
            raise ValueError('reference_truncated')
        import array
        values = array.array('h', samples)
        if not values or max(values) - min(values) < 100:
            raise ValueError('reference_silent')
    return raw


def normalize_reference(encoded, kind, max_mb=20):
    """Decode a bounded local upload; never allow FFmpeg to access network URLs."""
    import tempfile
    if kind not in ('wav', 'mp3', 'm4a', 'flac', 'ogg'):
        raise ValueError('unsupported_reference')
    raw = base64.b64decode(encoded, validate=True)
    if not raw or len(raw) > max_mb * 1024 * 1024:
        raise ValueError('reference_too_large')
    with tempfile.TemporaryDirectory(prefix='voice-') as directory:
        source = Path(directory) / ('input.' + kind)
        target = Path(directory) / 'reference.wav'
        source.write_bytes(raw)
        # Automatically trim long recordings to a clean 20s segment for reference enrollment.
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y',
                        '-protocol_whitelist', 'file,pipe', '-i', str(source),
                        '-map', '0:a:0', '-vn', '-t', '20', '-ac', '1', '-ar', '24000',
                        '-c:a', 'pcm_s16le', str(target)],
                       check=True, capture_output=True, timeout=60)
        result = base64.b64encode(target.read_bytes()).decode()
        validate_reference(result)
        return result


def materialize_model_cache(root):
    """Keep ONNX graph and external weights together without disabling path validation.

    Recent hub caches use symlinks to sharded blobs. Hardlinks preserve bytes and
    disk space, but give ONNX a real file in the snapshot directory.
    """
    root = Path(root).resolve()
    for path in root.glob('models--*/snapshots/**/*'):
        if not path.is_symlink() or not path.is_file():
            continue
        source = path.resolve()
        if root not in source.parents:
            raise ValueError('model_cache_target_outside_cache')
        temporary = path.with_name(path.name + '.materializing')
        temporary.unlink(missing_ok=True)
        os.link(source, temporary)
        temporary.replace(path)


def format_voice_label(label):
    label = re.sub(r'^[\s⭐\u2600-\u2BFF\U0001F000-\U0001FAFF\uFE0F]+', '', label).strip()
    replacements = [
        ('GiangVien — Giọng giảng viên (Fine-tuned)', 'Giảng viên — Giọng đã huấn luyện riêng'),
        ('GiangVien —', 'Giảng viên —'),
        ('Adam bựa —', 'Hoàng Nam —'),
        ('Nam · Bắc', 'Nam miền Bắc'),
        ('Nữ · Bắc', 'Nữ miền Bắc'),
        ('Nam · Trung', 'Nam miền Trung'),
        ('Nữ · Trung', 'Nữ miền Trung'),
        ('Nam · Nam', 'Nam miền Nam'),
        ('Nữ · Nam', 'Nữ miền Nam'),
        (' · Phong cách tự nhiên', ', giọng tự nhiên'),
        (' · Giọng đọc tự nhiên', ', giọng tự nhiên'),
        (' · Phong cách kể chuyện', ', giọng kể chuyện'),
        (' · Phong cách đọc truyện', ', giọng đọc truyện'),
        (' · Phong cách tin tức', ', giọng thuyết trình'),
    ]
    for old, new in replacements:
        label = label.replace(old, new)
    return label


class Pipeline:
    def __init__(self, root):
        from vieneu import Vieneu
        hf_home = Path(os.environ.get('HF_HOME', Path.home() / '.cache/huggingface'))
        self.finetuned = {}
        self.finetuned_meta = {}
        self.hf_home = hf_home
        self.reload_finetuned()
        self.tts = None
        self._active_key = None
        for attempt in range(4):
            try:
                if self.finetuned_meta:
                    first_name = next(iter(self.finetuned_meta))
                    ft_dir, _ = self.finetuned_meta[first_name]
                    self.tts = Vieneu(mode='v3turbo', backend='onnx',
                                      backbone_repo=str(ft_dir), onnx_dir=str(ft_dir / 'onnx_update'))
                    self._active_key = ft_dir.name
                else:
                    self.tts = Vieneu(mode='v3turbo', backend='onnx')
                    self._active_key = 'base'
                break
            except Exception as error:
                if 'External data path escapes model directory' not in str(error) or attempt == 3:
                    raise
                materialize_model_cache(hf_home / 'hub')
        self.root = Path(root)

    def _select_tts(self, voice_name, has_reference=False):
        import gc
        meta = None if has_reference else getattr(self, 'finetuned_meta', {}).get(voice_name)
        target_key = meta[0].name if meta else 'base'
        current_key = getattr(self, '_active_key', None)
        if self.tts is not None and (current_key is None or current_key == target_key):
            model_id = f'vieneu-3.8.3-v3turbo-{target_key}' if meta else 'vieneu-3.8.3-v3turbo'
            return self.tts, model_id
        from vieneu import Vieneu
        if self.tts is not None and hasattr(self.tts, 'close'):
            self.tts.close()
        self.tts = None
        gc.collect()
        if meta:
            ft_dir = meta[0]
            self.tts = Vieneu(mode='v3turbo', backend='onnx',
                              backbone_repo=str(ft_dir), onnx_dir=str(ft_dir / 'onnx_update'))
            self._active_key = target_key
            return self.tts, f'vieneu-3.8.3-v3turbo-{target_key}'
        self.tts = Vieneu(mode='v3turbo', backend='onnx')
        self._active_key = 'base'
        return self.tts, 'vieneu-3.8.3-v3turbo'

    def reload_finetuned(self):
        ft_root = self.hf_home / 'finetuned'
        if ft_root.is_dir():
            for ft_dir in sorted(ft_root.iterdir()):
                voices_file = ft_dir / 'voices_v3_turbo.json'
                onnx_dir = ft_dir / 'onnx_update'
                if ft_dir.is_dir() and voices_file.is_file() and onnx_dir.is_dir():
                    data = json.loads(voices_file.read_text(encoding='utf-8'))
                    for name, info in data.get('presets', {}).items():
                        desc = info.get('description') or 'Giọng giảng viên đã huấn luyện'
                        self.finetuned_meta[name] = (ft_dir, f'{name} — {desc}')

    def import_finetune_archive(self, zip_path, voice_name, description='Giọng giảng viên đã huấn luyện'):
        import struct
        import zipfile
        import numpy as np
        from vieneu import Vieneu
        snaps = sorted((self.hf_home / 'hub/models--pnnbao-ump--VieNeu-TTS-v3-Turbo/snapshots').glob('*'))
        if not snaps:
            raise ValueError('base_model_not_found')
        snap = snaps[0]
        slug = re.sub(r'[^a-zA-Z0-9_-]+', '_', voice_name).strip('_') or 'teacher'
        ft_dir = self.hf_home / 'finetuned' / f'{slug}_{int(os.path.getmtime(zip_path))}'
        onnx_dir = ft_dir / 'onnx_update'
        onnx_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path) as z:
            names = z.namelist()
            adapter_cfg_path = next((n for n in names if n.endswith('adapter/adapter_config.json') or n == 'adapter_config.json'), None)
            adapter_st_path = next((n for n in names if n.endswith('adapter/adapter_model.safetensors') or n == 'adapter_model.safetensors'), None)
            if not adapter_cfg_path or not adapter_st_path:
                raise ValueError('missing_lora_adapter_in_zip')
            adapter_cfg = json.loads(z.read(adapter_cfg_path))
            a_raw = z.read(adapter_st_path)
            voices_path = next((n for n in names if n.endswith('voices_v3_turbo.json')), None)
            voices_json = json.loads(z.read(voices_path)) if voices_path else {'presets': {}}
            ref_path = next((n for n in names if n.endswith('reference.wav')), None)
            ref_bytes = z.read(ref_path) if ref_path else None
            extra_path = next((n for n in names if n.endswith('extra_trainable.safetensors')), None)
            extra_bytes = z.read(extra_path) if extra_path else None

        def parse_st(raw):
            hlen = struct.unpack('<Q', raw[:8])[0]
            header = json.loads(raw[8:8 + hlen])
            base = 8 + hlen
            out = {}
            for k, info in header.items():
                if k == '__metadata__':
                    continue
                s, e = info['data_offsets']
                if info['dtype'] == 'F32':
                    arr = np.frombuffer(raw[base + s:base + e], dtype=np.float32).reshape(info['shape'])
                elif info['dtype'] == 'BF16':
                    u16 = np.frombuffer(raw[base + s:base + e], dtype=np.uint16)
                    arr = (u16.astype(np.uint32) << 16).view(np.float32).reshape(info['shape'])
                else:
                    raise ValueError('unsupported_dtype')
                out[k] = arr
            return out

        for fn in ('config.json', 'speaker_encoder.onnx', 'denoiser.onnx'):
            dst = ft_dir / fn
            dst.unlink(missing_ok=True)
            os.link((snap / fn).resolve(), dst)
        for fn in ('config.json', 'tokenizer.json', 'vieneu_acoustic_cached.onnx', 'vieneu_decode_step.onnx', 'vieneu_prefill.onnx'):
            dst = onnx_dir / fn
            dst.unlink(missing_ok=True)
            os.link((snap / 'onnx_update' / fn).resolve(), dst)

        heads_dst = onnx_dir / 'vieneu_v3_heads.npz'
        heads_dst.unlink(missing_ok=True)
        if extra_bytes:
            extra = parse_st(extra_bytes)
            base_heads = dict(np.load((snap / 'onnx_update/vieneu_v3_heads.npz').resolve()))
            for src_k, dst_k in [('xvec_proj.0.weight', 'xvec_w'), ('xvec_proj.0.bias', 'xvec_b'),
                                 ('xvec_proj.1.weight', 'xvec_ln_w'), ('xvec_proj.1.bias', 'xvec_ln_b')]:
                if src_k in extra:
                    base_heads[dst_k] = extra[src_k].astype(np.float32)
            np.savez(heads_dst, **base_heads)
        else:
            os.link((snap / 'onnx_update/vieneu_v3_heads.npz').resolve(), heads_dst)

        adapter = parse_st(a_raw)
        scale = float(adapter_cfg['lora_alpha']) / float(adapter_cfg['r'])
        data = bytearray((snap / 'onnx_update/vieneu_backbone_shared.data').resolve().read_bytes())
        offset = 82944
        projs = [
            ('self_attn.q_proj', (768, 768)), ('self_attn.k_proj', (256, 768)),
            ('self_attn.v_proj', (256, 768)), ('self_attn.o_proj', (768, 768)),
            ('mlp.gate_proj', (3072, 768)), ('mlp.up_proj', (3072, 768)), ('mlp.down_proj', (768, 3072)),
        ]
        for layer in range(12):
            for proj_name, (out_f, in_f) in projs:
                nbytes = out_f * in_f * 4
                w_onnx = np.frombuffer(data[offset:offset + nbytes], dtype=np.float32).reshape(in_f, out_f).copy()
                pk = f'base_model.model.semantic_backbone.layers.{layer}.{proj_name}'
                lA, lB = adapter[f'{pk}.lora_A.weight'], adapter[f'{pk}.lora_B.weight']
                data[offset:offset + nbytes] = (w_onnx + (lA.T @ lB.T) * scale).astype(np.float32).tobytes()
                offset += nbytes
        (onnx_dir / 'vieneu_backbone_shared.data').write_bytes(data)

        vinfo = next(iter(voices_json.get('presets', {}).values()), {})
        if ref_bytes:
            ref_tmp = ft_dir / 'reference.wav'
            ref_tmp.write_bytes(ref_bytes)
            spk, codes = self.tts.encode_reference(str(ref_tmp), denoise=True)
            vinfo['speaker_emb'] = [round(float(x), 6) for x in spk.reshape(-1)]
            vinfo['codes'] = [[int(x) for x in row] for row in codes]
        if not vinfo.get('speaker_emb'):
            raise ValueError('missing_speaker_embedding_or_reference_wav')
        vinfo['description'] = description
        vinfo['featured'] = 1
        (ft_dir / 'voices_v3_turbo.json').write_text(
            json.dumps({'presets': {voice_name: vinfo}, 'default_voice': voice_name}, ensure_ascii=False),
            encoding='utf-8')
        self.finetuned.pop(voice_name, None)
        self.reload_finetuned()
        return {'id': voice_name, 'label': format_voice_label(f'{voice_name} — {description}')}

    def voices(self):
        seen, result = set(), []
        for name, (_, raw_label) in getattr(self, 'finetuned_meta', {}).items():
            if name not in seen:
                result.append({'label': format_voice_label(raw_label), 'id': name})
                seen.add(name)
        for label, ident in self.tts.list_preset_voices():
            if ident not in seen:
                result.append({'label': format_voice_label(label), 'id': ident})
                seen.add(ident)
        return result

    def speak(self, text, voice='', speed=1.0, pitch=0.0, reference=''):
        import shutil
        ref_bytes = validate_reference(reference) if reference else None
        ref_hash = hashlib.sha256(ref_bytes).hexdigest() if ref_bytes else ''
        if not ref_bytes and not voice:
            voice = next(iter(getattr(self, 'finetuned_meta', {})), '')
        tts, model_id = self._select_tts(voice, has_reference=bool(ref_bytes))
        cache = self.root / 'cache' / 'shared'
        cache.mkdir(parents=True, exist_ok=True)
        full_cfg = {'text': text.strip(), 'voice': voice, 'speed': speed, 'pitch': pitch,
                    'model': model_id, 'reference': ref_hash}
        full_key = hashlib.sha256(json.dumps(full_cfg, sort_keys=True).encode()).hexdigest()
        full_target = cache / (full_key + '_full.wav')
        if full_target.exists():
            return full_target
        parts = split_text(text)
        chunks = []
        folder = self.root / ('speak-' + full_key[:16])
        folder.mkdir(exist_ok=True)
        try:
            ref_path = None
            if ref_bytes:
                ref_path = folder / 'reference.wav'
                ref_path.write_bytes(ref_bytes)
            for part_text in parts:
                cfg = {'text': part_text, 'voice': voice, 'speed': speed, 'pitch': pitch,
                       'model': model_id, 'reference': ref_hash}
                key = hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()
                target = cache / (key + '.wav')
                if not target.exists():
                    rawpath = folder / 'raw.wav'
                    kwargs = {'ref_audio': str(ref_path)} if ref_path else ({'voice': voice} if voice else {})
                    audio = tts.infer(part_text, **kwargs)
                    tts.save(audio, str(rawpath))
                    factor = 2 ** (pitch / 12)
                    filters = f'asetrate=48000*{factor},aresample=48000,atempo={speed / factor}'
                    temp = folder / 'converted.wav'
                    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(rawpath),
                                    '-af', filters, '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le',
                                    str(temp)], check=True, timeout=120, capture_output=True)
                    temp.replace(target)
                chunks.append(target)
                chunks.append(None)
            temp_full = folder / 'full.wav'
            with wave.open(str(temp_full), 'wb') as wav:
                wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                for part in chunks:
                    if part is None:
                        wav.writeframes(b'\0\0' * 9600)
                    else:
                        with wave.open(str(part), 'rb') as source:
                            while True:
                                data = source.readframes(48000)
                                if not data:
                                    break
                                wav.writeframes(data)
            temp_full.replace(full_target)
            return full_target
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def run(self, jobid, payload, progress_cb=None):
        import time
        folder = self.root / jobid
        folder.mkdir(exist_ok=True)
        reference = None
        if payload.get('reference'):
            reference = folder / 'reference.wav'
            reference.write_bytes(validate_reference(payload['reference']))
        tts, model_id = self._select_tts(payload['voice'], has_reference=bool(reference))
        cache = self.root / 'cache' / str(payload['owner'])
        cache.mkdir(parents=True, exist_ok=True)
        chunks, manifest, offset = [], [], 0
        total_slides = len(payload['slides'])
        started_at = time.time()
        if progress_cb:
            progress_cb(0, total_slides, started_at)
        try:
            for index, slide in enumerate(payload['slides']):
                start = offset
                for text in split_text(slide['text']):
                    if progress_cb:
                        progress_cb(index, total_slides, started_at)
                    config = {k: payload[k] for k in ('voice', 'speed', 'pitch')}
                    config.update(text=text, model=model_id,
                                  reference=hashlib.sha256(reference.read_bytes()).hexdigest() if reference else '')
                    key = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
                    target = cache / (key + '.wav')
                    if not target.exists():
                        rawpath = folder / 'raw.wav'
                        kwargs = {'ref_audio': str(reference)} if reference else {'voice': payload['voice']}
                        audio = tts.infer(text, **kwargs)
                        tts.save(audio, str(rawpath))
                        factor = 2 ** (payload['pitch'] / 12)
                        filters = f'asetrate=48000*{factor},aresample=48000,atempo={payload["speed"] / factor}'
                        temp = folder / 'converted.wav'
                        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y', '-i', str(rawpath),
                                        '-af', filters, '-ar', '48000', '-ac', '1', '-c:a', 'pcm_s16le',
                                        str(temp)], check=True, timeout=120, capture_output=True)
                        temp.replace(target)
                    with wave.open(str(target), 'rb') as wav:
                        if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getframerate() != 48000:
                            raise ValueError('invalid_cached_audio')
                        offset += wav.getnframes()
                        chunks.append(target)
                    chunks.append(None)
                    offset += 9600
                manifest.append({'index': index, 'title': slide['title'],
                                 'start': start / 48000, 'end': offset / 48000})
                if progress_cb:
                    progress_cb(index + 1, total_slides, started_at)
            with wave.open(str(folder / 'audio.wav'), 'wb') as wav:
                wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                for part in chunks:
                    if part is None:
                        wav.writeframes(b'\0\0' * 9600)
                    else:
                        with wave.open(str(part), 'rb') as source:
                            while True:
                                data = source.readframes(48000)
                                if not data:
                                    break
                                wav.writeframes(data)
            return manifest
        finally:
            for name in ('reference.wav', 'raw.wav', 'converted.wav'):
                (folder / name).unlink(missing_ok=True)
