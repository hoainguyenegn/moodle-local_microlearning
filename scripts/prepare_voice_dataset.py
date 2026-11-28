#!/usr/bin/env python3
"""Chuẩn bị dataset.zip từ video YouTube hoặc tệp video/âm thanh cục bộ để fine-tune VieNeu-TTS trên Google Colab.

Yêu cầu cài sẵn:
    pip install yt-dlp faster-whisper
    (và có lệnh ffmpeg trong PATH)

Ví dụ dùng:
    # Từ video YouTube (lấy 25 phút kể từ phút 20:00, tối đa 120 đoạn):
    python3 scripts/prepare_voice_dataset.py \
        --input "https://www.youtube.com/watch?v=nHxzvLzIufM" \
        --start 00:20:00 --duration 00:25:00 --max-clips 120 \
        --out samples/dataset_custom.zip

    # Từ file ghi âm / video có sẵn trên máy:
    python3 scripts/prepare_voice_dataset.py \
        --input ~/Downloads/bai_giang.mp4 --max-clips 120 \
        --out dataset_custom.zip
"""
import argparse
import pathlib
import re
import shutil
import subprocess
import tempfile
import zipfile


def run(cmd):
    subprocess.run(cmd, check=True)


def extract_audio_segment(source: str, wav_path: pathlib.Path, start: str, duration: str) -> None:
    """Tải hoặc trích xuất âm thanh mono 24kHz PCM16 WAV từ YouTube hoặc file cục bộ."""
    input_target = source
    if source.startswith(("http://", "https://")):
        # Lấy URL stream trực tiếp bằng yt-dlp để ffmpeg chỉ tải đúng đoạn cần thiết.
        input_target = subprocess.check_output(
            ["yt-dlp", "--extractor-args", "youtube:player_client=android", "-f", "18", "-g", "--no-playlist", source],
            text=True,
        ).strip().splitlines()[0]

    cmd = ["ffmpeg", "-v", "error", "-y"]
    if start:
        cmd += ["-ss", start]
    if duration:
        cmd += ["-t", duration]
    cmd += ["-i", input_target, "-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(wav_path)]
    run(cmd)


def split_by_silence(wav_path: pathlib.Path, out_dir: pathlib.Path, max_clips: int) -> list[pathlib.Path]:
    """Phát hiện khoảng lặng và cắt thành các đoạn dài 4.0–13.5 giây (nằm trong chuẩn 3–15s của Colab)."""
    proc = subprocess.run(
        ["ffmpeg", "-i", str(wav_path), "-af", "silencedetect=noise=-32dB:d=0.45", "-f", "null", "-"],
        stderr=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        text=True,
        check=True,
    )
    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", proc.stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", proc.stderr)]

    raw_speech = []
    for i in range(min(len(ends), len(starts) - 1)):
        if starts[i + 1] - ends[i] > 0.4:
            raw_speech.append((ends[i], starts[i + 1]))

    chunks = []
    cur_s = cur_e = None
    for s, e in raw_speech:
        if cur_s is None:
            cur_s, cur_e = s, e
        elif (e - cur_s) <= 11.5 and (s - cur_e) <= 1.2:
            cur_e = e
        else:
            if 4.0 <= (cur_e - cur_s) <= 13.5:
                chunks.append((max(0.0, cur_s - 0.15), cur_e + 0.15))
            cur_s, cur_e = s, e
    if cur_s is not None and 4.0 <= (cur_e - cur_s) <= 13.5:
        chunks.append((max(0.0, cur_s - 0.15), cur_e + 0.15))

    chunks = chunks[:max_clips]
    out_dir.mkdir(parents=True, exist_ok=True)
    clips = []
    for idx, (s, e) in enumerate(chunks, 1):
        clip = out_dir / f"seg_{idx:04d}.wav"
        run(["ffmpeg", "-v", "error", "-y", "-ss", f"{s:.3f}", "-t", f"{e - s:.3f}",
             "-i", str(wav_path), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(clip)])
        clips.append(clip)
    return clips


def transcribe_clips(clips: list[pathlib.Path], model_name: str, language: str) -> list[str]:
    """Chép lời từng đoạn bằng faster-whisper và xuất các dòng metadata.csv hợp lệ."""
    from faster_whisper import WhisperModel

    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    rows = []
    seen = set()
    for clip in clips:
        segments, _ = model.transcribe(str(clip), language=language, beam_size=3, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments).replace("|", " ").strip()
        if len(text.split()) >= 4 and text not in seen:
            seen.add(text)
            rows.append(f"{clip.name}|{text}")
        else:
            clip.unlink()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Tạo dataset.zip chuẩn cho VieNeu_Finetune_Colab.ipynb")
    parser.add_argument("--input", required=True, help="URL YouTube hoặc đường dẫn file video/audio")
    parser.add_argument("--out", default="dataset.zip", help="Đường dẫn file .zip đầu ra")
    parser.add_argument("--start", default="", help="Thời điểm bắt đầu cắt (VD: 00:20:00)")
    parser.add_argument("--duration", default="00:25:00", help="Độ dài đoạn lấy (VD: 00:25:00)")
    parser.add_argument("--max-clips", type=int, default=120, help="Số đoạn tối đa (nên từ 60–200)")
    parser.add_argument("--whisper-model", default="small", help="Model faster-whisper (base, small, medium)")
    parser.add_argument("--language", default="vi", help="Ngôn ngữ chép lời (mặc định: vi)")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        full_wav = work / "source.wav"
        raw_dir = work / "raw_audio"

        print("1. Đang tải / trích xuất âm thanh...")
        extract_audio_segment(args.input, full_wav, args.start, args.duration)

        print("2. Đang phát hiện khoảng lặng và cắt đoạn 3–15s...")
        clips = split_by_silence(full_wav, raw_dir, args.max_clips)
        print(f"   Đã cắt {len(clips)} đoạn.")

        print(f"3. Đang chép lời bằng faster-whisper ({args.whisper_model})...")
        rows = transcribe_clips(clips, args.whisper_model, args.language)
        if len(rows) < 20:
            raise RuntimeError(f"Chỉ có {len(rows)} đoạn hợp lệ; Colab yêu cầu tối thiểu 20 đoạn.")

        meta = work / "metadata.csv"
        meta.write_text("\n".join(rows) + "\n", encoding="utf-8")

        out_zip = pathlib.Path(args.out).resolve()
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.write(meta, arcname="metadata.csv")
            for wav in sorted(raw_dir.glob("*.wav")):
                z.write(wav, arcname=f"raw_audio/{wav.name}")
        print(f"4. Hoàn tất: {out_zip} ({len(rows)} đoạn).")


if __name__ == "__main__":
    main()
