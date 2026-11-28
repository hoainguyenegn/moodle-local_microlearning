<?php
require_once(__DIR__ . '/../../config.php');

$courseid = optional_param('courseid', SITEID, PARAM_INT);
if ($courseid > SITEID) {
    require_login(get_course($courseid));
} else {
    require_login();
}
require_sesskey();

$rawtext = required_param('text', PARAM_RAW);
$text = trim(preg_replace('/\s+/u', ' ', strip_tags($rawtext)));
$text = trim(preg_replace('/^---\s*$/m', '. ', $text));
if ($text === '' || \core_text::strlen($text) > 5000) {
    http_response_code(422);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['error' => 'Nội dung cần đọc phải từ 1 đến 5.000 ký tự.']);
    exit;
}

$voice = trim(optional_param('voice', '', PARAM_TEXT));
if ($voice === '' && $courseid > SITEID) {
    $voice = (string)get_config('local_microlearning', 'course_voice_' . $courseid);
}

$speed = (float)optional_param('speed', '1.0', PARAM_FLOAT);
if ($speed < 0.8 || $speed > 1.2) {
    $speed = 1.0;
}

$reference = '';
if (strpos($voice, 'custom:') === 0 && $courseid > SITEID) {
    $voiceid = (int)substr($voice, 7);
    $record = $DB->get_record('local_microlearning_voices', ['id' => $voiceid, 'courseid' => $courseid]);
    if ($record) {
        $context = \context_course::instance($courseid);
        $file = get_file_storage()->get_file($context->id, 'local_microlearning', 'voice', $record->id, '/', 'reference.wav');
        if ($file) {
            $reference = base64_encode($file->get_content());
            $voice = 'custom';
        }
    }
    if ($reference === '') {
        $voice = '';
    }
}

\core\session\manager::write_close();
if (class_exists('\core_php_time_limit')) {
    \core_php_time_limit::raise(120);
}

$tmpfile = make_request_directory() . '/speak.wav';
try {
    \local_microlearning\services\speech_client::request('/v1/speak', [
        'text' => $text,
        'voice' => $voice,
        'speed' => $speed,
        'pitch' => 0,
        'reference' => $reference,
    ], $tmpfile);
    if (!is_readable($tmpfile) || filesize($tmpfile) < 44) {
        throw new \RuntimeException('Empty audio');
    }
    header('Content-Type: audio/wav');
    header('Content-Length: ' . filesize($tmpfile));
    header('Cache-Control: private, max-age=3600');
    readfile($tmpfile);
} catch (\Throwable $e) {
    http_response_code(503);
    header('Content-Type: application/json; charset=utf-8');
    echo json_encode(['error' => 'Chưa thể tạo giọng đọc lúc này. Vui lòng kiểm tra dịch vụ giọng nói trên máy chủ.']);
}
