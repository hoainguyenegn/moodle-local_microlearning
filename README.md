# Moodle AI Micro-learning & Giọng giảng viên (`local_microlearning`)

Plugin mở rộng cho **Moodle LMS** tích hợp **Google Gemini** và dịch vụ tổng hợp giọng nói tiếng Việt cục bộ **VieNeu-TTS v3 Turbo** (chạy ONNX trên CPU).

## Tính năng chính
- **Nhập nội dung bài giảng (`import_content.php`)**: Hỗ trợ tệp `PPTX`, `PDF` (hỗ trợ Gemini Multimodal OCR cho PDF quét ảnh), `TXT` hoặc dán văn bản; tự động dịch và biên tập slide tiếng Anh sang kịch bản lời giảng tiếng Việt.
- **Thuyết minh bài giảng theo từng slide (`narration.php`)**: Tạo và phát âm thanh cho từng slide với nhiều giọng đọc, điều chỉnh tốc độ, cao độ.
- **Giọng giảng viên riêng (`voices.php`)**:
  - Hỗ trợ **nhân bản giọng nhanh (Zero-shot)** từ tệp thu âm (`.wav`, `.mp3`, `.m4a`, `.flac`, `.ogg`, tự động cắt đoạn mẫu 20s).
  - Hỗ trợ **nạp gói mô hình Fine-tune (`.zip`)** từ Google Colab (tối đa 450 MB) và gộp LoRA trực tiếp vào mô hình ONNX trên CPU.
  - Chọn giọng mặc định theo từng khóa học và nút **Đọc bằng giọng giảng viên** ngay trên trang bài học (`speak.php`, `reader.js`).
- **Cấu hình AI cá nhân (`ai_settings.php`)**: Mỗi giảng viên lưu khóa Gemini API riêng được mã hóa an toàn bằng Sodium.

---

## Cấu trúc thư mục chính

```text
moodle-local_microlearning/
├── import_content.php             # Trang nhập PPTX/PDF/TXT & biên tập kịch bản
├── narration.php                  # Phòng thu thuyết minh slide-by-slide
├── voices.php                     # Quản lý giọng đọc & nạp mô hình fine-tune
├── ai_settings.php                # Cài đặt Gemini API Key cá nhân (mã hóa Sodium)
├── speak.php                      # Endpoint phát âm thanh thời gian thực trên khóa học
├── lib.php / reader.js            # Hook Moodle & widget đọc bài giảng
├── classes/                       # Form, Services (Gemini, Speech Client), Tasks, DB
├── db/                            # Schema XMLDB (install.xml) và upgrade.php
├── engine/                        # Dịch vụ FastAPI + VieNeu-TTS v3 Turbo (ONNX CPU)
│   ├── app/main.py                # REST API /v1/health, /v1/voices, /v1/import-finetune, ...
│   ├── app/pipeline.py            # Pipeline ONNX CPU & gộp LoRA weights
│   ├── app/documents.py           # Trích xuất PPTX/PDF & OCR
│   └── import_finetune.py         # Script hỗ trợ nạp gói fine-tune từ CLI
├── notebooks/
│   └── VieNeu_Finetune_Colab.ipynb # Notebook Google Colab để fine-tune giọng giảng viên
├── scripts/
│   └── prepare_voice_dataset.py   # Script tự động tải/cắt video và chép lời tạo dataset.zip
├── samples/                       # Dữ liệu mẫu để tạo giọng giảng viên custom
│   ├── sample_voice_20s.mp3       # Mẫu âm thanh 20s để test nhanh trên Moodle
│   └── dataset_Thay_NHP.zip       # Bộ dataset 68 đoạn + metadata.csv để chạy Colab
└── dev/                           # Docker Compose triển khai Moodle + MySQL + Speech Engine
```

---

## Hướng dẫn cài đặt và chạy bằng Docker

### 1. Yêu cầu
- Docker Desktop (hoặc Docker Engine + Docker Compose v2).
- Mã nguồn Moodle 5.x (đặt ngang hàng với thư mục repo này).

### 2. Chuẩn bị mã nguồn và biến môi trường

```bash
# Đặt 2 repo cạnh nhau trong cùng một thư mục cha
git clone https://github.com/moodle/moodle.git
git clone https://github.com/hoainguyenegn/moodle-local_microlearning.git
cd moodle-local_microlearning
```

Tạo hai tệp `.env` từ file mẫu:

```bash
cp dev/.env.example dev/.env
cp engine/.env.example engine/.env
```

Mở `dev/.env` và `engine/.env`, điền cùng một chuỗi `SPEECH_TOKEN` (tối thiểu 32 ký tự ngẫu nhiên, tạo bằng `openssl rand -hex 32`), và chỉnh mật khẩu DB/Admin trong `dev/.env` nếu muốn. Nếu mã nguồn Moodle nằm ở đường dẫn khác `../../moodle`, cập nhật `MOODLE_SRC_DIR` trong `dev/.env`.

### 3. Khởi chạy hệ thống lần đầu

```bash
./dev/install.sh
```

Lệnh này sẽ tự động build & chạy 4 container (`db`, `web`, `speech`, `cron`), cài đặt Moodle và kích hoạt plugin `local_microlearning`. Những lần sau chỉ cần bật lại bằng:

```bash
docker compose -f dev/compose.yaml up -d
```

Truy cập Moodle tại: **http://127.0.0.1:8088** (tài khoản `admin` / mật khẩu `MOODLE_ADMIN_PASSWORD` trong `dev/.env`).

### 4. Cấu hình Gemini API Key (tùy chọn, cho OCR PDF & biên tập kịch bản)
1. Đăng nhập Moodle -> vào khóa học -> mở **Thuyết minh bài giảng AI** -> tab **Cấu hình AI** (`ai_settings.php`).
2. Dán Gemini API Key của bạn và chọn model (mặc định `gemini-2.5-flash`).

---

## Hướng dẫn tạo giọng giảng viên Custom (chi tiết)

Có 2 cách tạo giọng giảng viên riêng trong plugin:

### Cách 1: Tạo nhanh trực tiếp trên Moodle (Zero-shot Voice Cloning)
Phù hợp để test nhanh chỉ với **1 đoạn thu âm ngắn 3–20 giây** (không cần GPU hay Colab):
1. Vào tab **Giọng giảng viên** (`voices.php`) trong khóa học.
2. Nhập tên giảng viên (ví dụ `Giọng mẫu`).
3. Chọn tệp âm thanh mẫu có sẵn `samples/sample_voice_20s.mp3` (hoặc bất kỳ file `.wav`/`.mp3`/`.m4a`/`.flac`/`.ogg` từ 3 giây đến 60 phút — hệ thống tự cắt 20s chuẩn).
4. Tích xác nhận quyền sử dụng và bấm lưu.

---

### Cách 2: Fine-tune chuyên sâu trên Google Colab (giọng giống thật nhất)

#### Bước 1: Lấy video bài giảng và cắt thành bộ `dataset.zip`
Notebook Colab yêu cầu đầu vào là file `dataset.zip` có cấu trúc:
```text
dataset.zip
├── metadata.csv       # Mỗi dòng: ten_file.wav|lời nói chính xác
└── raw_audio/         # Tối thiểu 20 đoạn (khuyên dùng 80–200 đoạn), mỗi đoạn dài 3–15 giây
    ├── seg_0001.wav   # Mono, 24kHz hoặc 48kHz, PCM16
    └── ...
```

Bạn có thể dùng ngay bộ có sẵn `samples/dataset_Thay_NHP.zip`, hoặc tự tạo từ **bất kỳ video YouTube / file bài giảng nào** theo 3 bước (hoặc chạy 1 lệnh script có sẵn):

1. **Cài công cụ hỗ trợ (chỉ làm 1 lần):**
   ```bash
   python3 -m venv .venv-dataset
   .venv-dataset/bin/pip install yt-dlp faster-whisper
   ```
   *(Cần có `ffmpeg` trên máy; trên macOS có thể cài bằng `brew install ffmpeg` hoặc dùng `ffmpeg` bên trong container `speech`).*

2. **Chạy script tự động tải, cắt theo khoảng lặng và chép lời:**
   ```bash
   .venv-dataset/bin/python scripts/prepare_voice_dataset.py \
     --input "https://www.youtube.com/watch?v=VIDEO_ID" \
     --start 00:20:00 \
     --duration 00:25:00 \
     --max-clips 120 \
     --out samples/dataset_custom.zip
   ```
   - **Cách script hoạt động:**
     1. *Lấy luồng âm thanh (`yt-dlp` + `ffmpeg`):* Dùng `yt-dlp -g` lấy link stream trực tiếp và truyền `-ss` / `-t` vào `ffmpeg` để chỉ tải đúng đoạn giảng viên nói (tránh tải cả video 2–3 tiếng) rồi chuyển sang WAV mono 24kHz.
     2. *Cắt đoạn theo khoảng lặng (`ffmpeg silencedetect`):* Tìm các khoảng nghỉ `>= 0.45s` dưới `-32dB`, gom các câu thành từng đoạn sạch dài **4.0–13.5 giây** (nằm trong chuẩn 3–15s của Colab).
     3. *Chép lời tự động (`faster-whisper`):* Dùng mô hình `small` tiếng Việt để tạo file `metadata.csv` theo đúng định dạng `ten_file.wav|nội dung`, tự lọc bỏ đoạn quá ngắn hoặc trùng lặp.
   - *(Mẹo tăng độ giống)*: Nếu video có nhiều từ tiếng Anh chuyên ngành (VD: `class`, `method`, `database`), bạn có thể giải nén `dataset_custom.zip`, rà lại `metadata.csv` cho chuẩn chính tả rồi nén lại.

#### Bước 2: Chạy Fine-tune trên Google Colab
1. Mở [notebooks/VieNeu_Finetune_Colab.ipynb](notebooks/VieNeu_Finetune_Colab.ipynb) trên **Google Colab**, chọn **Runtime -> Change runtime type -> GPU L4 (hoặc T4)**.
2. Ở **Ô 1 (`# 1. CẤU HÌNH`)**, sửa:
   - `VOICE_NAME = "Thầy NHP"` (hoặc tên giảng viên bạn muốn)
   - `GENDER = "male"` (hoặc `"female"`)
   - Notebook đã đặt sẵn `EPOCHS = 15`, `BATCH_SIZE = 2`, `GRAD_ACCUM = 4`, `LORA_R = 32`, `LORA_ALPHA = 64`, `LEARNING_RATE = "3e-4"` (~100–200 bước cập nhật với 60–120 đoạn, giúp học rõ âm sắc giọng hơn). Nếu gặp lỗi thiếu VRAM (OOM) trên T4, hạ `BATCH_SIZE = 1`, `GRAD_ACCUM = 8`.
3. Chọn **Runtime -> Run all**.
4. Khi **Ô 3** hiện nút **Chọn tệp**, tải lên `samples/dataset_Thay_NHP.zip` (hoặc `dataset_custom.zip` bạn vừa tạo).
5. Chờ Colab chạy xong tất cả các ô và tải về tệp **`teacher_..._export.zip`** (chứa `adapter/`, `merged/voices_v3_turbo.json`, `reference.wav`, `loi_giang.mp3`).

#### Bước 3: Nạp giọng Fine-tune vào Moodle
1. Vào trang **Giọng giảng viên** (`voices.php`) trong khóa học trên Moodle.
2. Nhập **Tên giảng viên** -> chọn tệp **`teacher_..._export.zip`** vừa tải từ Colab (lưu ý: chọn file `..._export.zip`, **không** chọn file `dataset_...zip`).
3. Tích xác nhận quyền sử dụng và bấm lưu. Hệ thống tự động gộp LoRA vào mô hình ONNX trên server và đặt làm giọng mặc định của khóa học.
4. Vào trang **Thuyết minh (`narration.php`)** hoặc bấm **Đọc bằng giọng giảng viên** ngoài trang khóa học để nghe thử.
