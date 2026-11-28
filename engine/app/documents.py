"""Local extraction and audio validation. Gemini credentials stay in Moodle."""
import base64
import io
import json
import os
import posixpath
import re
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET


def text_document(text):
    text = text.replace('\r\n', '\n').strip()
    if not text or len(text) > 50000 or '\x00' in text:
        raise ValueError('Văn bản cần 1–50000 ký tự, không chứa dữ liệu nhị phân.')
    parts = []
    for part in re.split(r'^---\s*$', text, flags=re.M):
        part = part.strip()
        while len(part) > 8000:
            cut = part.rfind(' ', 0, 8000)
            cut = cut if cut > 0 else 8000
            parts.append(part[:cut]); part = part[cut:].strip()
        if part:
            parts.append(part)
    if len(parts) > 120:
        raise ValueError('Tối đa 120 slide.')
    return {'slides': [{'title': f'Slide {i+1}', 'text': t, 'notes': ''}
                       for i, t in enumerate(parts)], 'warnings': []}


def validate_audio(encoded, kind):
    if kind not in ('mp3', 'wav', 'm4a'):
        raise ValueError('Định dạng không hỗ trợ.')
    raw = base64.b64decode(encoded, validate=True)
    if not raw or len(raw) > 50 * 1024 * 1024:
        raise ValueError('File ghi âm tối đa 50 MB.')
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, 'audio.' + kind)
        compressed = os.path.join(folder, 'compressed.mp3')
        with open(source, 'wb') as f:
            f.write(raw)
        probe = subprocess.run(['ffprobe', '-v', 'error', '-protocol_whitelist', 'file,pipe',
            '-show_entries', 'format=duration:stream=codec_type', '-of', 'json', source],
            capture_output=True, timeout=15, check=True)
        info = json.loads(probe.stdout)
        duration = float(info.get('format', {}).get('duration', 0))
        if not 0 < duration <= 2700 or not any(x.get('codec_type') == 'audio' for x in info.get('streams', [])):
            raise ValueError('Ghi âm cần có tiếng, tối đa 45 phút.')
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-y',
            '-protocol_whitelist', 'file,pipe', '-i', source,
            '-map', '0:a:0', '-vn', '-ac', '1', '-ar', '16000',
            '-c:a', 'libmp3lame', '-b:a', '32k', compressed],
            capture_output=True, timeout=60, check=True)
        result = {'duration': duration}
        if os.path.exists(compressed):
            with open(compressed, 'rb') as f:
                result['content'] = base64.b64encode(f.read()).decode()
            result['kind'] = 'mp3'
    return result


def extract(raw, kind):
    if kind == 'txt':
        return text_document(raw.decode('utf-8-sig'))
    if kind == 'pdf':
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise ValueError('PDF có mật khẩu. Hãy xuất bản PDF không mã hóa.')
        if not 1 <= len(reader.pages) <= 120:
            raise ValueError('Tài liệu cần có từ 1 đến 120 trang.')
        slides = [{'title': f'Slide {i+1}', 'text': p.extract_text() or '', 'notes': ''}
                  for i, p in enumerate(reader.pages)]
    elif kind == 'pptx':
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if len(archive.infolist()) > 5000 or sum(f.file_size for f in archive.infolist()) > 100 * 1024 * 1024:
                raise ValueError('PowerPoint giải nén quá lớn.')
            ns = {'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
                  'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
                  'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
            def xml(path):
                content = archive.read(path)
                if b'<!DOCTYPE' in content or b'<!ENTITY' in content:
                    raise ValueError('XML không được hỗ trợ.')
                return ET.fromstring(content)
            def texts(tree):
                return '\n'.join(''.join(t.text or '' for t in p.findall('.//a:t', ns)).strip()
                                 for p in tree.findall('.//a:p', ns))
            relationships = {r.attrib['Id']: r.attrib for r in xml('ppt/_rels/presentation.xml.rels')}
            ids = xml('ppt/presentation.xml').findall('./p:sldIdLst/p:sldId', ns)
            if not 1 <= len(ids) <= 120:
                raise ValueError('Tài liệu cần có từ 1 đến 120 slide.')
            slides = []
            for i, ident in enumerate(ids):
                rel = relationships[ident.attrib['{' + ns['r'] + '}id']]
                if rel.get('TargetMode') == 'External':
                    raise ValueError('Không đọc slide từ liên kết ngoài.')
                path = posixpath.normpath(posixpath.join('ppt', rel['Target']))
                if not path.startswith('ppt/slides/'):
                    raise ValueError('Đường dẫn slide không hợp lệ.')
                tree = xml(path)
                title, text, notes = f'Slide {i+1}', texts(tree), ''
                relpath = posixpath.join(posixpath.dirname(path), '_rels', posixpath.basename(path)+'.rels')
                if relpath in archive.namelist():
                    for note in xml(relpath):
                        if note.attrib.get('Type', '').endswith('/notesSlide') and note.attrib.get('TargetMode') != 'External':
                            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), note.attrib['Target']))
                            if target.startswith('ppt/notesSlides/'):
                                # Ignore slide-number/header/footer placeholders.
                                for shape in xml(target).findall('.//p:sp', ns):
                                    ph = shape.find('.//p:ph', ns)
                                    if ph is None or ph.attrib.get('type') == 'body':
                                        notes += texts(shape) + '\n'
                slides.append({'title': title, 'text': text.strip(), 'notes': notes.strip()})
    else:
        raise ValueError('Chỉ hỗ trợ PDF và PPTX.')
    if sum(len(s['text']) + len(s['notes']) for s in slides) > 50000:
        raise ValueError('Tài liệu có quá nhiều chữ; hãy chia thành các phần nhỏ hơn.')
    warnings = []
    for i, slide in enumerate(slides):
        if not slide['text'].strip() and not slide['notes'].strip():
            warnings.append(f'Slide {i+1} không có chữ trích xuất được. Có thể là ảnh quét; cần bổ sung thủ công.')
        if max(len(slide['text']), len(slide['notes'])) > 10000:
            raise ValueError('Một slide quá dài; hãy chia nhỏ trước khi nhập.')
    return {'slides': slides, 'warnings': warnings}


def extract_isolated(encoded, kind):
    raw = base64.b64decode(encoded, validate=True)
    if len(raw) > 10 * 1024 * 1024:
        raise ValueError('Tối đa 10 MB.')
    # Separate process bounds parsing time and memory, including compressed PDF streams.
    proc = subprocess.run([sys.executable, '-m', 'app.documents', kind], input=raw,
                          capture_output=True, timeout=25)
    if proc.returncode:
        raise ValueError('Không đọc được tài liệu. Kiểm tra PDF/PPTX, mật khẩu và giới hạn 50 slide / 10 MB.')
    return json.loads(proc.stdout)



if __name__ == '__main__':
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    print(json.dumps(extract(sys.stdin.buffer.read(10 * 1024 * 1024 + 1), sys.argv[1]), ensure_ascii=False))
