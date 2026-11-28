<?php
namespace local_microlearning\services;
defined('MOODLE_INTERNAL') || die();

class speech_client {
    public static function request(string $path, ?array $payload = null, ?string $download = null) {
        global $CFG;
        require_once($CFG->libdir . '/filelib.php');
        $url = rtrim((string)get_config('local_microlearning', 'speechurl'), '/');
        $token = (string)get_config('local_microlearning', 'speechtoken');
        if (!$url || strlen($token) < 32) {
            throw new \moodle_exception('speechunavailable', 'local_microlearning');
        }
        // Only administrators configure this trusted internal endpoint; no user-supplied URLs.
        $parts = parse_url($url);
        if (!$parts || !in_array($parts['scheme'] ?? '', ['http', 'https']) || empty($parts['host'])
                || isset($parts['user']) || isset($parts['pass']) || isset($parts['query']) || isset($parts['fragment'])
                || !preg_match('~^/v1/(health|voices|speak|import-finetune|validate-reference|normalize-reference|documents/(?:config|extract|explain|validate-audio)|jobs(?:/[a-f0-9]{32}(?:/(?:audio|delete))?)?)$~D', $path)) {
            throw new \moodle_exception('speechunavailable', 'local_microlearning');
        }
        $curl = new \curl(['securityhelper' => new speech_security($url . $path)]);
        $curl->setHeader(['Authorization: Bearer ' . $token, 'Content-Type: application/json']);
        $options = ['CURLOPT_CONNECTTIMEOUT' => 10, 'CURLOPT_TIMEOUT' => $download ? 120 : (in_array($path, ['/v1/normalize-reference', '/v1/documents/explain', '/v1/documents/extract', '/v1/documents/validate-audio']) ? 90 : 30),
                    'CURLOPT_FOLLOWLOCATION' => false];
        $handle = null;
        if ($download) {
            $handle = fopen($download, 'wb');
            $options['CURLOPT_FILE'] = $handle;
        }
        try {
            $body = $payload === null ? $curl->get($url . $path, [], $options)
                : $curl->post($url . $path, json_encode($payload), $options);
            $info = $curl->get_info();
            if (($info['http_code'] ?? 0) === 422) {
                throw new \moodle_exception('speechinvalid', 'local_microlearning');
            }
            if ($curl->get_errno() || ($info['http_code'] ?? 0) < 200 || ($info['http_code'] ?? 0) >= 300) {
                throw new \moodle_exception('speechunavailable', 'local_microlearning');
            }
            if ($download) {
                return null;
            }
            $decoded = json_decode($body, true);
            if (!is_array($decoded)) {
                throw new \moodle_exception('speechunavailable', 'local_microlearning');
            }
            return $decoded;
        } finally {
            if ($handle) {
                fclose($handle);
            }
        }
    }

    public static function upload_finetune_zip(\stored_file $file, string $voicename, string $desc = ''): array {
        $url = rtrim((string)get_config('local_microlearning', 'speechurl'), '/');
        $token = (string)get_config('local_microlearning', 'speechtoken');
        if (!$url || strlen($token) < 32) {
            throw new \moodle_exception('speechunavailable', 'local_microlearning');
        }
        if (class_exists('\core_php_time_limit')) {
            \core_php_time_limit::raise(300);
        }
        $tmp = make_request_directory() . '/finetune.zip';
        $file->copy_content_to($tmp);
        $fp = fopen($tmp, 'rb');
        $ch = curl_init($url . '/v1/import-finetune');
        curl_setopt_array($ch, [
            CURLOPT_CUSTOMREQUEST => 'POST',
            CURLOPT_UPLOAD => true,
            CURLOPT_INFILE => $fp,
            CURLOPT_INFILESIZE => filesize($tmp),
            CURLOPT_HTTPHEADER => [
                'Authorization: Bearer ' . $token,
                'Content-Type: application/zip',
                'X-Voice-Name-B64: ' . base64_encode($voicename),
                'X-Voice-Desc-B64: ' . base64_encode($desc ?: 'Giọng giảng viên đã huấn luyện'),
            ],
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_CONNECTTIMEOUT => 10,
            CURLOPT_TIMEOUT => 240,
            CURLOPT_FOLLOWLOCATION => false,
        ]);
        try {
            $body = curl_exec($ch);
            $code = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
        } finally {
            curl_close($ch);
            fclose($fp);
            @unlink($tmp);
        }
        if ($code === 422) {
            throw new \moodle_exception('speechinvalid', 'local_microlearning');
        }
        if ($body === false || $code < 200 || $code >= 300) {
            throw new \moodle_exception('speechunavailable', 'local_microlearning');
        }
        $decoded = json_decode($body, true);
        if (!is_array($decoded)) {
            throw new \moodle_exception('speechunavailable', 'local_microlearning');
        }
        return $decoded;
    }
}
