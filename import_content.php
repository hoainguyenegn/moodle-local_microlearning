<?php
require_once(__DIR__ . '/../../config.php');
require_once(__DIR__ . '/ui.php');
$courseid = required_param('courseid', PARAM_INT);
$context = \local_microlearning\services\narration_service::authorise($courseid);
$url = new moodle_url('/local/microlearning/import_content.php', ['courseid' => $courseid]);
$PAGE->set_url($url);
$PAGE->set_context($context);
$PAGE->requires->css(new moodle_url('/local/microlearning/workspace.css'));
$PAGE->set_title('Nhập slide bài giảng');
$PAGE->set_heading('Nhập slide bài giảng');

$client = '\\local_microlearning\\services\\speech_client';
$error = '';
$config = \local_microlearning\services\user_ai_settings::configuration();
$upload = new \local_microlearning\form\document_form($url, [
    'courseid' => $courseid,
    'enabled' => !empty($config['enabled']),
]);
if ($data = $upload->get_data()) {
    try {
        if ($data->inputmode === 'text') {
            $name = 'Bài giảng';
            $kind = 'txt';
            $content = trim($data->inputtext);
        } else {
            $name = $upload->get_new_filename('document');
            $kind = strtolower(pathinfo((string)$name, PATHINFO_EXTENSION));
            if (!in_array($kind, ['pptx', 'pdf', 'txt'])) {
                throw new invalid_parameter_exception('Vui lòng chọn tệp PPTX, PDF hoặc TXT.');
            }
            $content = $upload->get_file_content('document');
        }
        $encoded = base64_encode($content);
        $result = $client::request('/v1/documents/extract', [
            'kind' => $kind,
            'content' => $encoded,
            'consent' => false,
        ]);

        $hasempty = false;
        foreach ($result['slides'] as $s) {
            if (trim((string)$s['text']) === '' && trim((string)$s['notes']) === '') {
                $hasempty = true;
                break;
            }
        }
        $wantocr = ($kind === 'pdf') && (!empty($data->useocr) || $hasempty);
        $usedocr = false;
        if ($wantocr && !empty($config['enabled'])) {
            try {
                $result = \local_microlearning\services\gemini_client::ocr_pdf($encoded, count($result['slides']));
                $usedocr = true;
            } catch (\Throwable $ocrerr) {
                $result['warnings'][] = 'Chưa chạy được Gemini OCR (' . $ocrerr->getMessage() . '). Hệ thống giữ lại nội dung văn bản trích xuất cục bộ.';
            }
        } else if ($wantocr && empty($config['enabled']) && !empty($data->useocr)) {
            $result['warnings'][] = 'Bạn đã chọn OCR nhưng chưa thiết lập khóa Gemini trong mục Cấu hình AI. Hệ thống chỉ trích xuất lớp văn bản có sẵn.';
        }

        $sourceslides = $result['slides'];
        if (!empty($data->autovi) && !$usedocr) {
            if (!empty($config['enabled'])) {
                try {
                    $nonempty = [];
                    foreach ($result['slides'] as $idx => $s) {
                        $txt = trim($s['notes'] ?: $s['text']);
                        if ($txt !== '') {
                            $nonempty[$idx] = ['title' => $s['title'], 'text' => $txt, 'notes' => ''];
                        }
                    }
                    if ($nonempty) {
                        $explained = \local_microlearning\services\gemini_client::explain([
                            'slides' => array_values($nonempty),
                            'audience' => 'Sinh viên đại học',
                            'objectives' => '',
                            'consent' => true,
                        ]);
                        $keys = array_keys($nonempty);
                        foreach (array_values($explained['slides']) as $pos => $es) {
                            $origidx = $keys[$pos];
                            $result['slides'][$origidx]['text'] = $es['text'];
                            $result['slides'][$origidx]['notes'] = '';
                        }
                        $result['warnings'] = array_merge(
                            ['Đã tự động dịch và biên tập nội dung slide sang lời giảng tiếng Việt bằng Gemini.'],
                            $explained['warnings'] ?? []
                        );
                    }
                } catch (\Throwable $aierr) {
                    $result['warnings'][] = 'Chưa tự động dịch/biên tập được bằng Gemini (' . $aierr->getMessage() . '). Bạn có thể bấm nút biên tập lại ở khung bên dưới.';
                }
            } else {
                $result['warnings'][] = 'Để tự động dịch slide tiếng Anh sang lời giảng tiếng Việt, vui lòng lưu khóa API trong mục Cấu hình AI.';
            }
        }

        $parts = [];
        foreach ($result['slides'] as $slide) {
            $text = trim($slide['notes'] ?: $slide['text']);
            $parts[] = $text !== '' ? $text : '(Slide chưa có nội dung chữ)';
        }
        $SESSION->microlearning_import = (object)[
            'courseid' => $courseid,
            'timecreated' => time(),
            'title' => \core_text::substr(trim($data->inputtitle) ?: pathinfo($name, PATHINFO_FILENAME), 0, 200),
            'script' => implode("\n---\n", $parts),
            'source' => $sourceslides,
            'warnings' => $result['warnings'],
        ];
        redirect($url);
    } catch (Exception $e) {
        $error = 'Không đọc được nội dung tệp. Vui lòng kiểm tra định dạng PPTX, PDF (không đặt mật khẩu) hoặc TXT UTF-8, tối đa 10 MB và 120 slide.';
    }
}

$draft = $SESSION->microlearning_import ?? null;
if ($draft && ($draft->courseid != $courseid || $draft->timecreated < time() - 7200)) {
    $draft = null;
}
$review = null;
if ($draft) {
    $review = new \local_microlearning\form\script_review_form($url, [
        'courseid' => $courseid,
        'enabled' => !empty($config['enabled']),
    ]);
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
                    $slides[] = ['title' => 'Slide ' . ($i + 1), 'text' => trim($text), 'notes' => ''];
                }
                $request = [
                    'slides' => $slides,
                    'audience' => $data->audience,
                    'objectives' => $data->objectives,
                    'consent' => true,
                ];
                $cachekey = hash('sha256', json_encode([$request, $config['revision'] ?? '']));
                if (($draft->aicachekey ?? '') === $cachekey) {
                    $result = $draft->aicacheresult;
                } else {
                    $result = \local_microlearning\services\gemini_client::explain($request);
                    $draft->aicachekey = $cachekey;
                    $draft->aicacheresult = $result;
                }
                $draft->script = implode("\n---\n", array_column($result['slides'], 'text'));
                $draft->warnings = array_merge(
                    ['Kịch bản đã được Gemini dịch và biên tập thành lời giảng tiếng Việt. Vui lòng kiểm tra lại trước khi chuyển sang tạo giọng đọc.'],
                    $result['warnings']
                );
                $SESSION->microlearning_import = $draft;
                redirect($url);
            } catch (Exception $e) {
                $error = 'Chưa biên tập được kịch bản bằng Gemini. Nội dung bạn đang sửa vẫn được giữ nguyên; vui lòng kiểm tra lại khóa API hoặc hạn mức trong mục Cấu hình AI.';
            }
        } else {
            $SESSION->microlearning_import = $draft;
            redirect(new moodle_url('/local/microlearning/narration.php', ['courseid' => $courseid, 'imported' => 1]));
        }
    }
}

echo $OUTPUT->header();
local_microlearning_workspace_start($courseid, 'import_content');

if ($error) {
    echo $OUTPUT->notification($error, 'warning');
}
if (empty($config['enabled'])) {
    echo html_writer::tag('p', 'Trích xuất văn bản từ PPTX/PDF và tạo giọng đọc hoạt động độc lập trên máy chủ. Nếu muốn dùng Gemini để tự động dịch slide tiếng Anh sang lời giảng tiếng Việt hoặc OCR PDF ảnh quét, bạn hãy ' .
        html_writer::link(new moodle_url('/local/microlearning/ai_settings.php', ['courseid' => $courseid]), 'thiết lập khóa Gemini cá nhân') . '.');
}
local_microlearning_panel_start('Tải lên slide hoặc nhập văn bản bài giảng');
$upload->display();
echo html_writer::end_tag('section');

if ($review) {
    foreach ($draft->warnings as $warning) {
        echo $OUTPUT->notification(s($warning), 'warning');
    }
    local_microlearning_panel_start('Kiểm tra và biên tập kịch bản từng slide');
    $review->display();
    echo html_writer::start_tag('details', ['class' => 'ml-source']);
    echo html_writer::tag('summary', 'Xem nội dung trích xuất gốc từ slide');
    foreach ($draft->source as $slide) {
        echo html_writer::tag('h3', s($slide['title']));
        echo html_writer::tag('pre', s($slide['text']));
        if ($slide['notes']) {
            echo html_writer::tag('p', 'Ghi chú diễn giả:');
            echo html_writer::tag('pre', s($slide['notes']));
        }
    }
    echo html_writer::end_tag('details');
    echo html_writer::end_tag('section');
}
echo html_writer::end_div();
echo $OUTPUT->footer();
