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
├── samples/                       # Dữ liệu mẫu để tạo giọng giảng viên custom
│   ├── sample_voice_20s.mp3       # Mẫu âm thanh 20s để test nhanh trên Moodle
│   └── dataset_Thay_NHP.zip       # Bộ dataset 68 đoạn + metadata.csv để chạy Colab
└── dev/                           # Docker Compose triển khai Moodle + MySQL + Speech Engine
```

---

## Hướng dẫn cài đặt và chạy bằng Docker

### 1. Yêu cầu
- Docker Desktop (hoặc Docker Engine + Docker Compose v2).
- Mã nguồn Moodle 5.x (ví dụ clone vào thư mục ngang hàng với repo này).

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

Mở `dev/.env` và `engine/.env`, điền cùng một chuỗi `SPEECH_TOKEN` (tối thiểu 32 ký tự ngẫu nhiên, ví dụ tạo bằng `openssl rand -hex 32`), và chỉnh mật khẩu DB/Admin trong `dev/.env` nếu muốn. Nếu mã nguồn Moodle nằm ở đường dẫn khác `../../moodle`, cập nhật `MOODLE_SRC_DIR` trong `dev/.env`.

### 3. Khởi chạy hệ thống lần đầu

```bash
./dev/install.sh
```

Lệnh này sẽ:
1. Build và khởi chạy `db` (MySQL 8.4), `web` (PHP 8.3 + Apache), `speech` (FastAPI + VieNeu-TTS) và `cron`.
2. Cài đặt Moodle tự động và kích hoạt plugin `local_microlearning`.

Những lần sau chỉ cần bật/tắt bằng:

```bash
docker compose -f dev/compose.yaml up -d
```

Truy cập Moodle tại: **http://127.0.0.1:8088** (tài khoản `admin` / mật khẩu `MOODLE_ADMIN_PASSWORD` trong `dev/.env`).

### 4. Cấu hình Gemini API Key (tùy chọn, dùng cho OCR PDF & dịch/biên tập kịch bản)
1. Đăng nhập Moodle -> vào khóa học -> mở mục **Thuyết minh bài giảng AI** -> tab **Cấu hình AI** (`ai_settings.php`).
2. Dán Gemini API Key của bạn và chọn model (mặc định `gemini-2.5-flash`).

---

## Hướng dẫn tạo giọng giảng viên Custom

### Cách 1: Tạo nhanh trực tiếp trên Moodle (Zero-shot Voice Cloning)
1. Vào tab **Giọng giảng viên** (`voices.php`) trong khóa học.
2. Nhập tên giảng viên (ví dụ `Giọng mẫu`).
3. Chọn tệp âm thanh mẫu có sẵn trong repo: `samples/sample_voice_20s.mp3` (hoặc file ghi âm `.wav`/`.mp3`/`.m4a` của bạn từ 3 giây đến 60 phút).
4. Tích xác nhận quyền sử dụng và bấm lưu.

### Cách 2: Fine-tune trên Google Colab để giọng giống thật nhất
1. Mở [notebooks/VieNeu_Finetune_Colab.ipynb](notebooks/VieNeu_Finetune_Colab.ipynb) trên **Google Colab** (chọn Runtime GPU **L4** hoặc **T4**).
2. Sửa `VOICE_NAME` ở Ô 1 (ví dụ `"Thầy NHP"`), rồi chọn **Runtime -> Run all**.
3. Khi Ô 3 hiện nút **Chọn tệp**, tải lên `samples/dataset_Thay_NHP.zip` (hoặc bộ `dataset.zip` của riêng bạn gồm `metadata.csv` và `raw_audio/` với tối thiểu 20 đoạn dài 3–15 giây).
4. Khi Colab chạy xong và xuất ra tệp **`..._export.zip`**, tải tệp đó về máy.
5. Vào trang **Giọng giảng viên** (`voices.php`) trên Moodle -> tải tệp `..._export.zip` lên -> hệ thống sẽ tự nạp LoRA adapter và đăng ký giọng vào khóa học.
