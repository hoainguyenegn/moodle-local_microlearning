<?php
require_once(__DIR__ . '/../../config.php');
require_once(__DIR__ . '/ui.php');
$courseid = required_param('courseid', PARAM_INT);
$context = \local_microlearning\services\narration_service::authorise($courseid);
$url = new moodle_url('/local/microlearning/ai_settings.php', ['courseid' => $courseid]);
$PAGE->set_url($url); $PAGE->set_context($context);
$PAGE->requires->css(new moodle_url('/local/microlearning/workspace.css'));
$PAGE->set_title('Cấu hình AI cá nhân'); $PAGE->set_heading('Cấu hình AI cá nhân');
$store = '\\local_microlearning\\services\\user_ai_settings';
$message = ''; $error = '';
header('Cache-Control: no-store, private');
$host = parse_url($CFG->wwwroot, PHP_URL_HOST);
$secure = parse_url($CFG->wwwroot, PHP_URL_SCHEME) === 'https' || in_array($host, ['localhost', '127.0.0.1', '::1']);
// Never repopulate or echo the posted key, including validation failures.
if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    require_sesskey();
    $action = required_param('action', PARAM_ALPHA);
    try {
        if (!$secure) { throw new \RuntimeException('HTTPS required.'); }
        if ($action === 'save') {
            $key = optional_param('apikey', '', PARAM_RAW_TRIMMED);
            $model = required_param('model', PARAM_RAW_TRIMMED);
            $hasnewkey = $key !== '';
            $store::save($key, $model);
            if ($hasnewkey) { sodium_memzero($key); }
            redirect($url, $hasnewkey
                ? 'Đã lưu và mã hóa khóa API cho tài khoản của bạn.'
                : 'Đã cập nhật mô hình Gemini (giữ nguyên khóa API hiện tại).');
        } else if ($action === 'delete') {
            $store::remove(); redirect($url, 'Đã xóa API key của bạn.');
        } else if ($action === 'test') {
            \local_microlearning\services\gemini_client::test();
            $message = 'Kết nối Gemini thành công.';
        }
    } catch (\Throwable $e) {
        // Deliberately avoid raw provider/DB exception output.
        $error = 'Không hoàn tất được thao tác. Kiểm tra API key, model, hạn mức và cấu hình mã hóa máy chủ.';
    }
    unset($_POST['apikey'], $_REQUEST['apikey']);
}
$config = $store::configuration();
echo $OUTPUT->header(); local_microlearning_workspace_start($courseid, 'ai_settings');
if ($message) { echo $OUTPUT->notification($message, 'success'); }
if ($error) { echo $OUTPUT->notification($error, 'error'); }
local_microlearning_panel_start('Kết nối Google Gemini cá nhân');
if ($config['enabled']) {
    $timeinfo = !empty($config['timemodified']) ? ' — cập nhật lúc ' . userdate($config['timemodified'], '%d/%m/%Y %H:%M') : '';
    echo html_writer::tag('p', 'Trạng thái: Đã thiết lập khóa API cá nhân (Mã khóa: ' .
        html_writer::tag('code', s($config['masked'])) . s($timeinfo) . ').');
} else {
    echo html_writer::tag('p', 'Trạng thái: Chưa thiết lập khóa API cá nhân.');
}
echo html_writer::tag('p', 'Khóa API này dùng để nhận diện chữ/hình ảnh (OCR) trên các trang slide PDF dạng ảnh quét và nhờ Gemini biên tập các gạch đầu dòng trên slide PDF/PPTX thành lời giảng hoàn chỉnh. Chức năng tổng hợp giọng đọc tiếng Việt chạy trên máy chủ nội bộ nên không cần khóa này.');
if (!$secure) {
    echo $OUTPUT->notification('Cần kết nối HTTPS để nhập khóa API khi truy cập qua mạng.', 'warning');
} else if (!$store::ready()) {
    echo $OUTPUT->notification('Quản trị viên cần thiết lập khóa mã hóa trên máy chủ trước khi lưu API key.', 'warning');
} else {
    echo html_writer::start_tag('form', ['method' => 'post', 'action' => $url->out(false), 'autocomplete' => 'off']);
    echo html_writer::empty_tag('input', ['type' => 'hidden', 'name' => 'sesskey', 'value' => sesskey()]);
    $keylabel = $config['enabled']
        ? 'Khóa API Gemini mới (để trống nếu muốn giữ nguyên khóa ' . s($config['masked']) . ')'
        : 'Khóa API Gemini (API Key)';
    $keyplaceholder = $config['enabled']
        ? 'Đang dùng khóa ' . $config['masked'] . ' — chỉ nhập khi muốn thay khóa khác'
        : 'Nhập khóa API Gemini của bạn';
    echo html_writer::tag('label', $keylabel, ['for' => 'apikey']);
    echo html_writer::empty_tag('input', ['type' => 'password', 'name' => 'apikey', 'id' => 'apikey',
        'class' => 'form-control mb-3', 'autocomplete' => 'new-password', 'maxlength' => 200,
        'placeholder' => $keyplaceholder]);
    echo html_writer::tag('label', 'Mô hình Gemini (Model)', ['for' => 'model']);
    echo html_writer::empty_tag('input', ['type' => 'text', 'name' => 'model', 'id' => 'model',
        'class' => 'form-control mb-3', 'maxlength' => 100, 'value' => $config['model'] ?: 'gemini-2.5-flash']);
    echo html_writer::tag('button', $config['enabled'] ? 'Lưu thay đổi' : 'Lưu cấu hình',
        ['type' => 'submit', 'name' => 'action', 'value' => 'save', 'class' => 'btn btn-primary']);
    if ($config['enabled']) {
        echo html_writer::tag('button', 'Kiểm tra kết nối', ['type' => 'submit', 'name' => 'action', 'value' => 'test', 'class' => 'btn btn-secondary ml-2']);
        echo html_writer::tag('button', 'Xóa khóa đã lưu', ['type' => 'submit', 'name' => 'action', 'value' => 'delete',
            'class' => 'btn btn-outline-danger ml-2',
            'onclick' => "return confirm('Bạn có chắc chắn muốn xóa khóa API Gemini đã lưu khỏi tài khoản không?');"]);
    }
    echo html_writer::end_tag('form');
}
echo html_writer::end_tag('section'); echo html_writer::end_div(); echo $OUTPUT->footer();
