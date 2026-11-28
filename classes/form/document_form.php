<?php
namespace local_microlearning\form;
defined('MOODLE_INTERNAL') || die();
global $CFG;
require_once($CFG->libdir . '/formslib.php');

class document_form extends \moodleform {
    public function definition() {
        $m = $this->_form;
        $m->addElement('hidden', 'courseid', $this->_customdata['courseid']);
        $m->setType('courseid', PARAM_INT);
        $m->addElement('text', 'inputtitle', 'Tiêu đề bài giảng', ['maxlength' => 200]);
        $m->setType('inputtitle', PARAM_TEXT);
        $m->addElement('select', 'inputmode', 'Hình thức nhập', [
            'file' => 'Tải lên tệp slide (.pptx, .pdf, .txt)',
            'text' => 'Nhập hoặc dán nội dung trực tiếp',
        ]);
        $m->addElement('filepicker', 'document', 'Tệp slide bài giảng', null,
            ['accepted_types' => ['.pptx', '.pdf', '.txt'], 'maxbytes' => 10 * 1024 * 1024]);
        $m->hideIf('document', 'inputmode', 'neq', 'file');
        $m->addElement('textarea', 'inputtext', 'Nội dung bài giảng', ['rows' => 10, 'cols' => 80]);
        $m->setType('inputtext', PARAM_TEXT);
        $m->hideIf('inputtext', 'inputmode', 'neq', 'text');
        $m->addElement('advcheckbox', 'autovi', 'Tự động dịch và soạn lời giảng tiếng Việt',
            'Nếu tài liệu gốc bằng tiếng Anh hoặc chỉ có gạch đầu dòng, dùng Google Gemini tự động dịch và biên tập thành lời giảng tiếng Việt.');
        $m->setDefault('autovi', !empty($this->_customdata['enabled']) ? 1 : 0);
        $m->addElement('advcheckbox', 'useocr', 'Nhận diện ảnh quét / sơ đồ PDF (OCR)',
            'Dùng Google Gemini để OCR các trang PDF dạng ảnh quét, công thức hoặc sơ đồ.');
        $m->hideIf('useocr', 'inputmode', 'neq', 'file');
        $m->addElement('static', 'notice', '',
            'Hỗ trợ tệp PowerPoint (.pptx), PDF (.pdf) hoặc văn bản (.txt UTF-8), tối đa 10 MB và 120 slide.');
        $this->add_action_buttons(false, 'Trích xuất nội dung');
    }

    public function validation($data, $files) {
        $errors = parent::validation($data, $files);
        if (($data['inputmode'] ?? '') === 'text') {
            $text = trim($data['inputtext'] ?? '');
            if ($text === '' || \core_text::strlen($text) > 50000) {
                $errors['inputtext'] = 'Nhập từ 1 đến 50.000 ký tự.';
            }
        } else if (empty($data['document'])) {
            $errors['document'] = 'Vui lòng chọn tệp PowerPoint (.pptx), PDF (.pdf) hoặc văn bản (.txt).';
        }
        return $errors;
    }
}
