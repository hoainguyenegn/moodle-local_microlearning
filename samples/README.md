# Tập tin mẫu tạo giọng giảng viên (Custom Voice Samples)

Thư mục này chứa các file mẫu để kiểm thử hoặc huấn luyện giọng giảng viên riêng trong plugin `local_microlearning`:

1. **`sample_voice_20s.mp3`** (~340 KB, 20 giây)
   - Dùng để **tạo nhanh giọng đọc (Zero-shot Voice Cloning)** ngay trong Moodle.
   - Cách dùng: Vào trang **Giọng giảng viên** (`voices.php`) -> nhập tên giảng viên -> chọn `sample_voice_20s.mp3` -> xác nhận và lưu.

2. **`dataset_Thay_NHP.zip`** (~21 MB, gồm 68 đoạn `.wav` dài 3–15s + `metadata.csv`)
   - Dùng để **Fine-tune mô hình giọng giảng viên chuyên sâu trên Google Colab** (độ chân thật cao hơn Zero-shot).
   - Cách dùng: Mở `notebooks/VieNeu_Finetune_Colab.ipynb` trên Google Colab (GPU L4/T4) -> chạy toàn bộ (`Run all`) -> chọn `dataset_Thay_NHP.zip` khi được hỏi -> tải file `..._export.zip` kết quả về -> tải file `..._export.zip` lên trang `voices.php` của Moodle.
