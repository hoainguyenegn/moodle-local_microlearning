<?php
namespace local_microlearning\form;
defined('MOODLE_INTERNAL') || die();
global $CFG;
require_once($CFG->libdir . '/formslib.php');

class script_review_form extends \moodleform {
    public function definition() {
        $m = $this->_form;
        $m->addElement('hidden', 'courseid', $this->_customdata['courseid']);
        $m->setType('courseid', PARAM_INT);
        $m->addElement('text', 'title', 'Tiêu đề bài giảng', ['maxlength' => 200]);
        $m->setType('title', PARAM_TEXT);
        $m->addRule('title', null, 'required');
        $m->addElement('textarea', 'script', 'Kịch bản theo từng slide', ['rows' => 16, 'cols' => 85]);
        $m->setType('script', PARAM_TEXT);
        $m->addRule('script', null, 'required');
        $m->addElement('static', 'separator', '',
            'Mỗi slide ngăn cách nhau bằng một dòng chỉ có dấu --- (tối đa 120 slide).');
        if (!empty($this->_customdata['enabled'])) {
            $m->addElement('text', 'audience', 'Đối tượng người học', ['maxlength' => 500]);
            $m->setType('audience', PARAM_TEXT);
            $m->setDefault('audience', 'Sinh viên đại học');
            $m->addElement('textarea', 'objectives', 'Mục tiêu bài học', ['rows' => 3]);
            $m->setType('objectives', PARAM_TEXT);
            $m->addElement('static', 'externalnotice', '',
                'Gemini giúp dịch slide tiếng Anh và biên tập các gạch đầu dòng ngắn gọn thành lời giảng tiếng Việt hoàn chỉnh, tự nhiên.');
            $m->addElement('advcheckbox', 'consent', 'Xác nhận sử dụng AI',
                'Tôi đồng ý gửi nội dung kịch bản này tới Google Gemini để dịch và biên tập lại lời giảng.');
            $m->addElement('submit', 'explain', 'Nhờ Gemini dịch / biên tập lời giảng tiếng Việt');
        } else {
            $m->addElement('static', 'disabled', '',
                'Nếu muốn nhờ Gemini dịch slide tiếng Anh và biên tập thành lời giảng tiếng Việt hoàn chỉnh, vui lòng thiết lập khóa API trong mục Cấu hình AI.');
        }
        $m->addElement('submit', 'submitbutton', 'Chuyển sang tạo giọng đọc');
    }

    public function validation($data, $files) {
        $errors = parent::validation($data, $files);
        $parts = preg_split('/^---\s*$/m', trim($data['script']));
        if (\core_text::strlen($data['script']) > 50000 || count($parts) > 120) {
            $errors['script'] = 'Tối đa 120 slide / 50.000 ký tự.';
        }
        foreach ($parts as $part) {
            if (!trim($part) || \core_text::strlen($part) > 10000) {
                $errors['script'] = 'Mỗi slide cần có từ 1 đến 10.000 ký tự.';
            }
        }
        if (\core_text::strlen($data['objectives'] ?? '') > 2000) {
            $errors['objectives'] = 'Mục tiêu bài học tối đa 2.000 ký tự.';
        }
        if (!empty($data['explain']) && (empty($data['consent']) || empty($this->_customdata['enabled']))) {
            $errors['consent'] = 'Vui lòng tích xác nhận đồng ý gửi nội dung tới Gemini trước khi biên tập.';
        }
        return $errors;
    }
}
