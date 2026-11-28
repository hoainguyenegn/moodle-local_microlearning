# Thử giọng tham chiếu trong Moodle

1. Mở `/local/microlearning/voices.php?courseid=2` và đăng nhập.
2. Nhập tên giọng, chọn WAV, M4A, MP3, FLAC hoặc OGG dài 3–30 giây, tối đa 20 MB.
   Thu một người nói rõ, không nhạc nền; chỉ dùng giọng có quyền sử dụng.
3. Xác nhận quyền sử dụng rồi lưu. Trình phát ở đây phát **bản thu gốc**.
4. Bấm **Dùng giọng này**. Trang tạo lời giảng sẽ chọn đúng mẫu vừa lưu.
5. Nhập tên bài và một câu mới, khác nội dung bản thu. Giữ tốc độ bình thường,
   cao độ tự nhiên để đánh giá độ giống giọng. Xác nhận duyệt rồi tạo giọng đọc.
6. Trong Bài giảng gần đây, bấm **Cập nhật** tới khi trạng thái Hoàn thành.
   Nghe hoặc tải WAV. Cron cập nhật kết quả định kỳ nên có thể phải chờ thêm.

Không cần Gemini API key cho luồng này. Lưu mẫu giọng không huấn luyện mô hình mới.
Máy chủ tự chuyển file sang WAV PCM 16-bit mono 24 kHz trước khi lưu.
File dài hơn 30 giây bị từ chối, không tự cắt. Không nhận video MP4.

Đã kiểm tra nhánh tạo giọng bằng mô hình thật với mẫu tổng hợp: sinh câu mới,
trả WAV 48 kHz. Đây là kiểm tra kỹ thuật, không chứng minh độ giống giọng của
giảng viên. Cần nghe thử với bản thu thực tế; không coi kết quả là giống tuyệt đối.
