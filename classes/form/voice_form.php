<?php
namespace local_microlearning\form;
defined('MOODLE_INTERNAL') || die();
global $CFG;
require_once($CFG->libdir . '/formslib.php');

class voice_form extends \moodleform {
    private $normalized = null;
    private $imported_finetune = null;

    public function is_finetune_import(): bool {
        return $this->imported_finetune !== null;
    }

    public function finetune_voice_id(): string {
        return (string)($this->imported_finetune['id'] ?? '');
    }

    public function normalized_audio(): string {
        if ($this->normalized === null) {
            throw new \coding_exception('Voice must be validated before saving.');
        }
        return $this->normalized;
    }

    public function definition() {
        $m = $this->_form;
        $m->addElement('hidden', 'courseid', $this->_customdata['courseid']);
        $m->setType('courseid', PARAM_INT);
        $m->addElement('text', 'name', 'Tên giảng viên / Tên giọng', ['maxlength' => 200]);
        $m->setType('name', PARAM_TEXT);
        $m->addRule('name', null, 'required');
        $m->addElement('filepicker', 'sample', 'Tệp ghi âm hoặc gói mô hình Fine-tune (.zip)', null, [
            'accepted_types' => ['.wav', '.m4a', '.mp3', '.flac', '.ogg', '.zip'],
            'maxbytes' => 450 * 1024 * 1024,
        ]);
        $m->addRule('sample', null, 'required');
        $m->addElement('static', 'hint', '',
            'Hỗ trợ 2 hình thức: (1) Tải tệp ghi âm giọng giảng viên (.wav, .m4a, .mp3, .flac, .ogg từ 3 giây đến 60 phút, tối đa 100 MB — nếu bản thu dài hệ thống tự động trích xuất đoạn mẫu giọng chuẩn 20 giây); hoặc (2) Tải trực tiếp gói mô hình giọng đã Fine-tune từ Google Colab (.zip, tối đa 450 MB) để đạt độ chân thật cao nhất.');
        $m->addElement('advcheckbox', 'consent', 'Xác nhận quyền sử dụng',
            'Tôi xác nhận đây là giọng của tôi (hoặc đã được sự đồng ý của giảng viên) để tạo giọng đọc bài giảng.');
        $this->add_action_buttons(false, 'Lưu giọng giảng viên');
    }

    public function validation($data, $files) {
        global $USER;
        $errors = parent::validation($data, $files);
        if (empty($data['consent'])) {
            $errors['consent'] = 'Cần xác nhận quyền sử dụng giọng.';
        }
        if (trim($data['name']) === '') {
            $errors['name'] = 'Nhập tên giảng viên hoặc tên giọng.';
        }
        if (!$errors) {
            $draftfiles = empty($data['sample']) ? [] : get_file_storage()->get_area_files(
                \context_user::instance($USER->id)->id, 'user', 'draft', (int)$data['sample'], 'id DESC', false);
            $sample = $draftfiles ? reset($draftfiles) : null;
            if (!$sample) {
                $errors['sample'] = 'Vui lòng chọn tệp ghi âm hoặc gói mô hình (.zip).';
                return $errors;
            }
            $ext = strtolower(pathinfo($sample->get_filename(), PATHINFO_EXTENSION));
            if ($ext === 'zip') {
                if ($sample->get_filesize() > 450 * 1024 * 1024) {
                    $errors['sample'] = 'Gói mô hình Fine-tune (.zip) tối đa 450 MB.';
                    return $errors;
                }
                try {
                    $this->imported_finetune = \local_microlearning\services\speech_client::upload_finetune_zip(
                        $sample,
                        trim($data['name']),
                        'Giọng giảng viên đã huấn luyện'
                    );
                } catch (\moodle_exception $e) {
                    $errors['sample'] = $e->errorcode === 'speechinvalid'
                        ? 'Tệp .zip không đúng định dạng mô hình Fine-tune (cần chứa thư mục adapter/ và reference.wav từ Colab).'
                        : 'Chưa kết nối được dịch vụ giọng nói khi nạp mô hình Fine-tune.';
                }
            } else {
                $raw = $sample->get_filesize() <= 100 * 1024 * 1024 ? $sample->get_content() : false;
                if ($raw === false || $raw === '') {
                    $errors['sample'] = 'Tệp ghi âm tối đa 100 MB.';
                    return $errors;
                }
                try {
                    $reply = \local_microlearning\services\speech_client::request('/v1/normalize-reference', [
                        'content' => base64_encode($raw),
                        'kind' => $ext,
                    ]);
                    $decoded = base64_decode($reply['reference'] ?? '', true);
                    if (!$decoded || substr($decoded, 0, 4) !== 'RIFF' || substr($decoded, 8, 4) !== 'WAVE') {
                        throw new \moodle_exception('speechinvalid', 'local_microlearning');
                    }
                    $this->normalized = $decoded;
                } catch (\moodle_exception $e) {
                    $errors['sample'] = $e->errorcode === 'speechinvalid'
                        ? 'Tệp ghi âm không hợp lệ. Vui lòng chọn tệp WAV/M4A/MP3/FLAC/OGG dài tối thiểu 3 giây, có tiếng nói rõ ràng.'
                        : 'Chưa kết nối được dịch vụ giọng nói. Vui lòng thử lại sau.';
                }
            }
        }
        return $errors;
    }
}
