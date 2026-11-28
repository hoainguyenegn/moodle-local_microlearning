import base64
import io
import wave
import pytest
from app.pipeline import split_text, validate_reference


def reference(seconds=4, amplitude=1000):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        pair = (int(amplitude).to_bytes(2, 'little', signed=True)
                + int(-amplitude).to_bytes(2, 'little', signed=True))
        wav.writeframes(pair * int(8000 * seconds))
    return base64.b64encode(buf.getvalue()).decode()


def test_chunking_preserves_words_and_limits():
    text = 'Xin chào các bạn. ' * 100
    parts = split_text(text, 80)
    assert ' '.join(parts) == text.strip()
    assert all(len(p) <= 80 for p in parts)


def test_empty_and_oversized_word_rejected():
    for text in (' ', 'x' * 351):
        with pytest.raises(ValueError):
            split_text(text)


def test_reference_rejects_silence_and_bad_duration():
    validate_reference(reference())
    for clip in (reference(.5), reference(31), reference(4, 0), 'bad'):
        with pytest.raises(Exception):
            validate_reference(clip)


def test_reference_rejects_truncated_wav():
    raw = base64.b64decode(reference())
    with pytest.raises(ValueError, match='truncated'):
        validate_reference(base64.b64encode(raw[:-100]).decode())


def test_custom_voice_uses_reference_and_invalidates_cache(tmp_path, monkeypatch):
    from app.pipeline import Pipeline
    import shutil
    calls = []
    class FakeTTS:
        def infer(self, text, **kwargs):
            assert 'voice' not in kwargs
            calls.append(__import__('pathlib').Path(kwargs['ref_audio']).read_bytes())
            return b'\x10\x00' * 48000
        def save(self, audio, path):
            with wave.open(path, 'wb') as wav:
                wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                wav.writeframes(audio)
    monkeypatch.setattr('app.pipeline.subprocess.run',
                        lambda args, **kwargs: shutil.copyfile(args[args.index('-i') + 1], args[-1]))
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.tts, pipeline.root = FakeTTS(), tmp_path
    payload = {'owner': 1, 'voice': 'custom', 'speed': 1, 'pitch': 0,
               'reference': reference(), 'slides': [{'title': 'Test', 'text': 'Xin chào.'}]}
    pipeline.run('custom1', payload)
    pipeline.run('custom2', payload)
    assert len(calls) == 1
    payload['reference'] = reference(amplitude=2000)
    pipeline.run('custom3', payload)
    assert len(calls) == 2
    assert not list(tmp_path.glob('*/reference.wav'))


def test_pipeline_reuses_cache_and_builds_real_wav(tmp_path, monkeypatch):
    from app.pipeline import Pipeline
    import shutil
    calls = []
    class FakeTTS:
        def infer(self, text, **kwargs):
            calls.append(text)
            return b'\x10\x00' * 48000
        def save(self, audio, path):
            with wave.open(path, 'wb') as wav:
                wav.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
                wav.writeframes(audio)
    def convert(args, **kwargs):
        shutil.copyfile(args[args.index('-i') + 1], args[-1])
    monkeypatch.setattr('app.pipeline.subprocess.run', convert)
    pipeline = Pipeline.__new__(Pipeline)
    pipeline.tts, pipeline.root = FakeTTS(), tmp_path
    payload = {'owner': 1, 'voice': 'sample', 'speed': 1, 'pitch': 0,
               'slides': [{'title': 'One', 'text': 'Xin chào.'}, {'title': 'Two', 'text': 'Bài học.'}]}
    manifest = pipeline.run('first', payload)
    assert manifest[0]['start'] == 0
    assert manifest[1]['start'] == manifest[0]['end'] == 1.2
    assert manifest[1]['end'] == 2.4
    pipeline.run('second', payload)
    assert len(calls) == 2
    with wave.open(str(tmp_path / 'second' / 'audio.wav')) as wav:
        assert wav.getnframes() == 115200
    payload['owner'] = 2
    pipeline.run('third', payload)
    assert len(calls) == 4  # Never share a teacher's generated audio cache with another owner.


def test_onnx_cache_materialization_preserves_bytes_and_rejects_escape(tmp_path):
    from app.pipeline import materialize_model_cache
    root = tmp_path / 'hub'
    blob = root / 'blobs' / 'weight'
    blob.parent.mkdir(parents=True)
    blob.write_bytes(b'model-weights')
    snapshot = root / 'models--demo' / 'snapshots' / 'revision'
    snapshot.mkdir(parents=True)
    linked = snapshot / 'weights.data'
    linked.symlink_to(blob)
    materialize_model_cache(root)
    assert not linked.is_symlink()
    assert linked.read_bytes() == blob.read_bytes()
    outside = tmp_path / 'outside'
    outside.write_bytes(b'not-a-model')
    (snapshot / 'bad').symlink_to(outside)
    with pytest.raises(ValueError):
        materialize_model_cache(root)


def test_normalize_reference_rejects_unsupported_and_large_input():
    from app.pipeline import normalize_reference
    with pytest.raises(ValueError, match='unsupported'):
        normalize_reference(reference(), 'mp4')
    with pytest.raises(ValueError, match='too_large'):
        normalize_reference(base64.b64encode(b'x' * (20 * 1024 * 1024 + 1)).decode(), 'm4a')


@pytest.mark.parametrize('kind', ['wav', 'm4a', 'mp3', 'flac', 'ogg'])
def test_normalize_formats_with_ffmpeg(tmp_path, kind):
    import shutil
    import subprocess
    from app.pipeline import normalize_reference
    if not shutil.which('ffmpeg'):
        pytest.skip('FFmpeg required for conversion integration test')
    source = tmp_path / ('sample.' + kind)
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                    'sine=frequency=440:duration=4', '-y', str(source)], check=True)
    encoded = normalize_reference(base64.b64encode(source.read_bytes()).decode(), kind)
    with wave.open(io.BytesIO(base64.b64decode(encoded))) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 24000)
        assert 3 <= wav.getnframes() / wav.getframerate() <= 30
