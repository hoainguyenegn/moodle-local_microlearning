import io
import json
import zipfile
import pytest
from app.documents import extract


def pptx():
    content = io.BytesIO()
    with zipfile.ZipFile(content, 'w') as archive:
        archive.writestr('ppt/presentation.xml', '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><p:sldIdLst><p:sldId r:id="b"/><p:sldId r:id="a"/></p:sldIdLst></p:presentation>')
        archive.writestr('ppt/_rels/presentation.xml.rels', '<Relationships><Relationship Id="a" Target="slides/slide1.xml"/><Relationship Id="b" Target="slides/slide2.xml"/></Relationships>')
        for i in (1, 2):
            archive.writestr(f'ppt/slides/slide{i}.xml', f'<s xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:p><a:r><a:t>Content {i}</a:t></a:r></a:p></s>')
        archive.writestr('ppt/slides/_rels/slide2.xml.rels', '<Relationships><Relationship Type="x/notesSlide" Target="../notesSlides/notesSlide2.xml"/></Relationships>')
        archive.writestr('ppt/notesSlides/notesSlide2.xml', '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><p:sp><p:ph type="body"/><a:p><a:r><a:t>Teacher notes</a:t></a:r></a:p></p:sp><p:sp><p:ph type="sldNum"/><a:p><a:r><a:t>2</a:t></a:r></a:p></p:sp></p:notes>')
    return content.getvalue()


def pdf(text=None, encrypted=False):
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject
    writer = PdfWriter()
    page = writer.add_blank_page(600, 400)
    if text:
        font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
        page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
        stream = DecodedStreamObject()
        stream.set_data(('BT /F1 12 Tf 50 300 Td ('+text+') Tj ET').encode())
        page[NameObject('/Contents')] = writer._add_object(stream)
    if encrypted:
        writer.encrypt('secret')
    target = io.BytesIO()
    writer.write(target)
    return target.getvalue()


def test_pptx_order_and_teacher_notes():
    result = extract(pptx(), 'pptx')
    assert [s['text'] for s in result['slides']] == ['Content 2', 'Content 1']
    assert result['slides'][0]['notes'] == 'Teacher notes'


def test_pdf_text_empty_and_encrypted():
    assert extract(pdf('Microlearning'), 'pdf')['slides'][0]['text'] == 'Microlearning'
    assert extract(pdf(), 'pdf')['warnings']
    with pytest.raises(ValueError):
        extract(pdf(encrypted=True), 'pdf')


def test_text_input_and_chunking():
    from app.documents import text_document
    assert extract('Xin chào'.encode(), 'txt')['slides'][0]['text'] == 'Xin chào'
    assert len(text_document('Phần một\n---\nPhần hai')['slides']) == 2
    assert all(len(s['text']) <= 8000 for s in text_document('a '*6000)['slides'])
    for text in ('', 'a'*50001, '\x00binary'):
        with pytest.raises(ValueError):
            text_document(text)
    with pytest.raises(UnicodeDecodeError):
        extract(b'\xff\xff', 'txt')



def test_audio_validation_is_local(monkeypatch):
    from app.documents import validate_audio
    import base64
    monkeypatch.setattr('urllib.request.urlopen', lambda *a, **k: pytest.fail('Unexpected network'))
    class Probe:
        stdout = b'{"format":{"duration":"10"},"streams":[{"codec_type":"audio"}]}'
    monkeypatch.setattr('subprocess.run', lambda *a, **k: Probe())
    assert validate_audio(base64.b64encode(b'test').decode(), 'mp3')['duration'] == 10
    Probe.stdout = b'{"format":{"duration":"2701"},"streams":[{"codec_type":"audio"}]}'
    with pytest.raises(ValueError):
        validate_audio(base64.b64encode(b'test').decode(), 'mp3')
