<?php
require_once(__DIR__ . '/../../config.php');
require_once(__DIR__ . '/ui.php');
$courseid = required_param('courseid', PARAM_INT);
$context = \local_microlearning\services\narration_service::authorise($courseid);
$url = new moodle_url('/local/microlearning/voices.php', ['courseid' => $courseid]);
$PAGE->set_url($url);
$PAGE->set_context($context);
$PAGE->requires->css(new moodle_url('/local/microlearning/workspace.css'));
$PAGE->set_title('Giọng giảng viên');
$PAGE->set_heading('Giọng giảng viên');

$allvoices = [];
try {
    foreach (\local_microlearning\services\speech_client::request('/v1/voices') as $v) {
        $allvoices[$v['id']] = trim(preg_replace('/[\x{2600}-\x{2BFF}\x{1F000}-\x{1FAFF}\x{FE0F}]/u', '', $v['label']));
    }
} catch (\Throwable $e) {
    // Engine offline; still show course custom voices below.
}
foreach ($DB->get_records('local_microlearning_voices', ['courseid' => $courseid]) as $v) {
    $allvoices['custom:' . $v->id] = 'Giọng cá nhân: ' . $v->name;
}

if ($_SERVER['REQUEST_METHOD'] === 'POST' && optional_param('setcoursevoice', 0, PARAM_BOOL)) {
    require_sesskey();
    $chosen = required_param('coursevoice', PARAM_TEXT);
    if (isset($allvoices[$chosen])) {
        set_config('course_voice_' . $courseid, $chosen, 'local_microlearning');
        redirect($url, 'Đã cập nhật giọng đọc mặc định cho khóa học này.');
    }
}

$form = new \local_microlearning\form\voice_form($url, ['courseid' => $courseid]);
if ($data = $form->get_data()) {
    if ($form->is_finetune_import()) {
        $ftvoice = $form->finetune_voice_id();
        if ($ftvoice !== '') {
            set_config('course_voice_' . $courseid, $ftvoice, 'local_microlearning');
        }
        redirect($url, 'Đã nạp mô hình giọng Fine-tune và đặt làm giọng đọc của khóa học.');
    }
    $tx = $DB->start_delegated_transaction();
    $id = $DB->insert_record('local_microlearning_voices', (object)[
        'courseid' => $courseid, 'userid' => $USER->id, 'name' => $data->name, 'timecreated' => time()]);
    get_file_storage()->create_file_from_string([
        'contextid' => $context->id, 'component' => 'local_microlearning',
        'filearea' => 'voice', 'itemid' => $id, 'filepath' => '/',
        'filename' => 'reference.wav', 'mimetype' => 'audio/wav', 'userid' => $USER->id,
    ], $form->normalized_audio());
    $tx->allow_commit();
    redirect($url);
}
if ($_SERVER['REQUEST_METHOD'] === 'POST' && optional_param('deletevoice', 0, PARAM_INT)) {
    require_sesskey();
    $id = required_param('deletevoice', PARAM_INT);
    $DB->get_record('local_microlearning_voices', ['id' => $id, 'userid' => $USER->id, 'courseid' => $courseid], '*', MUST_EXIST);
    if ($DB->record_exists_select('local_microlearning_narrjobs',
            'voiceid = :voice AND status IN (:queued, :running)',
            ['voice' => $id, 'queued' => 'queued', 'running' => 'running'])) {
        throw new moodle_exception('voicebusy', 'local_microlearning');
    }
    get_file_storage()->delete_area_files($context->id, 'local_microlearning', 'voice', $id);
    $DB->delete_records('local_microlearning_voices', ['id' => $id]);
    if (get_config('local_microlearning', 'course_voice_' . $courseid) === 'custom:' . $id) {
        unset_config('course_voice_' . $courseid, 'local_microlearning');
    }
    redirect($url);
}

$currentcoursevoice = (string)get_config('local_microlearning', 'course_voice_' . $courseid);
if (!isset($allvoices[$currentcoursevoice])) {
    $currentcoursevoice = (string)array_key_first($allvoices);
}

echo $OUTPUT->header();
local_microlearning_workspace_start($courseid, 'voices');

if ($allvoices) {
    local_microlearning_panel_start('Giọng giảng viên mặc định của khóa học');
    echo html_writer::tag('p', 'Chọn giọng sẽ sử dụng khi giảng viên hoặc sinh viên bấm nút "Đọc bằng giọng giảng viên" trên trang bài học của khóa học này:');
    echo html_writer::start_tag('form', ['method' => 'post', 'action' => $url->out(false), 'class' => 'mb-2']);
    echo html_writer::empty_tag('input', ['type' => 'hidden', 'name' => 'sesskey', 'value' => sesskey()]);
    echo html_writer::empty_tag('input', ['type' => 'hidden', 'name' => 'setcoursevoice', 'value' => '1']);
    echo html_writer::select($allvoices, 'coursevoice', $currentcoursevoice, false, ['class' => 'custom-select mr-2']);
    echo html_writer::tag('button', 'Đặt làm giọng đọc khóa học', ['type' => 'submit', 'class' => 'btn btn-primary ml-2']);
    echo html_writer::end_tag('form');
    echo html_writer::end_tag('section');
}

local_microlearning_panel_start('Tải lên mẫu giọng giảng viên mới');
$form->display();
echo html_writer::end_tag('section');
echo html_writer::tag('h2', 'Danh sách mẫu giọng giảng viên đã lưu', ['class' => 'ml-panel-title']);
if (!$DB->record_exists('local_microlearning_voices', ['courseid' => $courseid, 'userid' => $USER->id])) {
    echo html_writer::tag('p', 'Chưa có mẫu giọng cá nhân nào được lưu.', ['class' => 'ml-empty']);
}
foreach ($DB->get_records('local_microlearning_voices', ['courseid' => $courseid, 'userid' => $USER->id]) as $voice) {
    $vkey = 'custom:' . $voice->id;
    $isdefault = ($currentcoursevoice === $vkey);
    echo html_writer::start_tag('article', ['class' => 'ml-record']);
    echo html_writer::tag('h3', s($voice->name) . ($isdefault ? ' (Đang đặt làm giọng khóa học)' : ''));
    $src = moodle_url::make_pluginfile_url($context->id, 'local_microlearning', 'voice', $voice->id, '/', 'reference.wav');
    echo html_writer::tag('audio', '', ['controls' => 'controls', 'src' => $src->out(false)]);
    echo html_writer::start_div('mt-2 mb-2');
    echo html_writer::link(new moodle_url('/local/microlearning/narration.php',
        ['courseid' => $courseid, 'voiceid' => $voice->id]), 'Trình bày slide với giọng này', ['class' => 'btn btn-primary mr-2']);
    if (!$isdefault) {
        echo html_writer::start_tag('form', ['method' => 'post', 'action' => $url->out(false), 'style' => 'display:inline']);
        foreach (['sesskey' => sesskey(), 'setcoursevoice' => '1', 'coursevoice' => $vkey] as $name => $value) {
            echo html_writer::empty_tag('input', ['type' => 'hidden', 'name' => $name, 'value' => $value]);
        }
        echo html_writer::tag('button', 'Đặt làm giọng đọc khóa học', ['type' => 'submit', 'class' => 'btn btn-outline-primary ml-1']);
        echo html_writer::end_tag('form');
    }
    echo html_writer::end_div();
    echo html_writer::start_tag('form', ['method' => 'post', 'action' => $url->out(false)]);
    foreach (['sesskey' => sesskey(), 'deletevoice' => $voice->id] as $name => $value) {
        echo html_writer::empty_tag('input', ['type' => 'hidden', 'name' => $name, 'value' => $value]);
    }
    echo html_writer::tag('button', 'Xóa mẫu này', ['type' => 'submit', 'class' => 'btn btn-outline-danger']);
    echo html_writer::end_tag('form');
    echo html_writer::end_tag('article');
}
echo html_writer::end_div();
echo $OUTPUT->footer();
