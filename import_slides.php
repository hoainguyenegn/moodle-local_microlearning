<?php
require_once(__DIR__ . '/../../config.php');
require_once(__DIR__ . '/ui.php');
$courseid = required_param('courseid', PARAM_INT);
$context = \local_microlearning\services\narration_service::authorise($courseid);
$url = new moodle_url('/local/microlearning/import_slides.php', ['courseid' => $courseid]);
$PAGE->set_url($url);
$PAGE->set_context($context);
$PAGE->requires->css(new moodle_url('/local/microlearning/workspace.css'));
$PAGE->set_title('Nhập ghi âm hoặc văn bản');
$PAGE->set_heading('Nhập ghi âm hoặc văn bản');
$client = '\\local_microlearning\\services\\speech_client';
$error = '';
$config = \local_microlearning\services\user_ai_settings::configuration();
$upload = new \local_microlearning\form\document_form($url, ['courseid' => $courseid]);
if ($data = $upload->get_data()) {
    try {
        if ($data->inputmode === 'text') {
            $name = 'Văn bản';
            $kind = 'txt';
            $content = trim($data->inputtext);
        } else {
            $name = $upload->get_new_filename('document');
            $kind = strtolower(pathinfo((string)$name, PATHINFO_EXTENSION));
            if (!in_array($kind, ['txt', 'mp3', 'wav', 'm4a'])) {
                throw new invalid_parameter_exception('Chọn TXT, MP3, WAV hoặc M4A.');
            }
            $content = $upload->get_file_content('document');
        }
        $isaudio = in_array($kind, ['mp3', 'wav', 'm4a']);
        if ($isaudio && (empty($data->audioconsent) || empty($config['enabled']))) {
            throw new invalid_parameter_exception('Cần bật Gemini và đồng ý gửi ghi âm.');
        }
        $request = ['kind' => $kind, 'content' => base64_encode($content),
            'consent' => $isaudio && !empty($data->audioconsent)];
        $inputkey = hash('sha256', json_encode([$request, $config['revision'] ?? '']));
        $cached = $SESSION->microlearning_inputcache ?? null;
        if ($cached && $cached->key === $inputkey && $cached->created > time() - 7200) {
            $result = $cached->result;
        } else {
            $result = $isaudio
                ? \local_microlearning\services\gemini_client::transcribe($request['content'], $kind, $request['consent'])
                : $client::request('/v1/documents/extract', $request);
            $SESSION->microlearning_inputcache = (object)[
                'key' => $inputkey, 'created' => time(), 'result' => $result];
        }
        $parts = [];
        foreach ($result['slides'] as $slide) {
            // Prefer authored speaker notes; preserve source text below for teacher inspection.
            $parts[] = trim($slide['notes'] ?: $slide['text']);
        }
        $SESSION->microlearning_import = (object)[
            'courseid' => $courseid, 'timecreated' => time(),
            'title' => \core_text::substr(trim($data->inputtitle) ?: pathinfo($name, PATHINFO_FILENAME), 0, 200),
            'script' => implode("\n---\n", $parts), 'source' => $result['slides'], 'warnings' => $result['warnings'],
        ];
        redirect($url);
    } catch (Exception $e) {
        $error = 'Không đọc được nội dung. Kiểm tra lại định dạng/dung lượng file';
    }
}
$draft = $SESSION->microlearning_import ?? null;
if ($draft && ($draft->courseid != $courseid || $draft->timecreated < time() - 7200)) {
    $draft = null;
}
$review = null;
if ($draft) {
    $review = new \local_microlearning\form\script_review_form($url,
        ['courseid' => $courseid, 'enabled' => !empty($config['enabled'])]);
    $review->set_data(['title' => $draft->title, 'script' => $draft->script]);
    if ($data = $review->get_data()) {
        $draft->title = $data->title;
        $draft->script = $data->script;
        $draft->timecreated = time();
        if (!empty($data->explain)) {
            try {
                if (empty($data->consent) || empty($config['enabled'])) {
                    throw new invalid_parameter_exception('AI not authorised');
                }
                $slides = [];
                foreach (preg_split('/^---\s*$/m', trim($data->script)) as $i => $text) {
                    $slides[] = ['title' => 'Phần ' . ($i + 1), 'text' => trim($text), 'notes' => ''];
                }
                $request = ['slides' => $slides, 'audience' => $data->audience,
                    'objectives' => $data->objectives, 'consent' => true];
                $cachekey = hash('sha256', json_encode([$request, $config['revision'] ?? '']));
                if (($draft->aicachekey ?? '') === $cachekey) {
                    $result = $draft->aicacheresult;
                } else {
                    $result = \local_microlearning\services\gemini_client::explain($request);
                    $draft->aicachekey = $cachekey;
                    $draft->aicacheresult = $result;
                }
                $draft->script = implode("\n---\n", array_column($result['slides'], 'text'));
                $draft->warnings = array_merge(['Kịch bản AI: cần kiểm tra tính đúng đắn trước khi đọc.'], $result['warnings']);
                $SESSION->microlearning_import = $draft;
                redirect($url);
            } catch (Exception $e) {
                $error = 'Chưa lấy được kịch bản AI. Nội dung đang sửa vẫn được giữ. Kiểm tra khóa, mô hình, hạn mức hoặc mạng; hệ thống không tự gửi lại để tránh tính phí hai lần.';
            }
        } else {
            $SESSION->microlearning_import = $draft;
            redirect(new moodle_url('/local/microlearning/narration.php', ['courseid' => $courseid, 'imported' => 1]));
        }
    }
}
echo $OUTPUT->header();
local_microlearning_workspace_start($courseid, 'import_slides');

if ($error) {
    echo $OUTPUT->notification($error, 'warning');
}
if (empty($config['enabled'])) {
    echo html_writer::tag('p', 'Văn bản tạo giọng không cần API key. Để chép ghi âm hoặc soạn lời bằng Gemini, ' .
        html_writer::link(new moodle_url('/local/microlearning/ai_settings.php', ['courseid' => $courseid]), 'cấu hình API key của bạn') . '.');
}
local_microlearning_panel_start('Ghi âm hoặc văn bản');
$upload->display();
echo html_writer::end_tag('section');
if ($review) {
    foreach ($draft->warnings as $warning) {
        echo $OUTPUT->notification(s($warning), 'warning');
    }
    local_microlearning_panel_start('Duyệt kịch bản');
    $review->display();
    echo html_writer::start_tag('details', ['class' => 'ml-source']);
    echo html_writer::tag('summary', 'Nội dung gốc');
    foreach ($draft->source as $slide) {
        echo html_writer::tag('h3', s($slide['title']));
        echo html_writer::tag('pre', s($slide['text']));
        if ($slide['notes']) {
            echo html_writer::tag('p', 'Ghi chú giảng viên:');
            echo html_writer::tag('pre', s($slide['notes']));
        }
    }
    echo html_writer::end_tag('details');
    echo html_writer::end_tag('section');
}
echo html_writer::end_div();
echo $OUTPUT->footer();
