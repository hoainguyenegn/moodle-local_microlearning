<?php
namespace local_microlearning\services;
defined('MOODLE_INTERNAL') || die();

/** Credentials are always scoped to the logged-in user, never a request user ID. */
class user_ai_settings {
    private static function master(): string {
        $key = base64_decode(getenv('MICROLEARNING_KEY_ENCRYPTION') ?: '', true);
        if (!function_exists('sodium_crypto_secretbox') || $key === false || strlen($key) !== 32) {
            throw new \RuntimeException('Máy chủ chưa cấu hình khóa mã hóa API key.');
        }
        return $key;
    }
    public static function ready(): bool {
        try { self::master(); return true; } catch (\Throwable $e) { return false; }
    }
    public static function configuration(): array {
        global $DB, $USER;
        require_login();
        $row = $DB->get_record('local_microlearning_aikeys', ['userid' => $USER->id]);
        $masked = '';
        if ($row && self::ready()) {
            try {
                $creds = self::credentials();
                $k = $creds['key'];
                $masked = substr($k, 0, 4) . '••••••••' . substr($k, -4);
                sodium_memzero($k);
            } catch (\Throwable $e) {
                $masked = '';
            }
        }
        return ['enabled' => (bool)$row && self::ready() && $masked !== '', 'model' => $row->model ?? '',
            'masked' => $masked, 'timemodified' => (int)($row->timemodified ?? 0),
            'revision' => $row ? hash('sha256', $row->secret) : '', 'provider' => 'Google Gemini'];
    }
    public static function save(string $key, string $model): void {
        global $DB, $USER;
        require_login();
        $key = trim($key); $model = trim($model);
        if (!preg_match('/^[A-Za-z0-9._-]{1,100}$/D', $model)) {
            throw new \RuntimeException('Tên model không đúng định dạng.');
        }
        $row = $DB->get_record('local_microlearning_aikeys', ['userid' => $USER->id]);
        if ($key === '' && $row) {
            $existing = self::credentials();
            $key = $existing['key'];
        }
        if (!preg_match('/^[A-Za-z0-9_-]{20,200}$/D', $key)) {
            if ($key !== '') { sodium_memzero($key); }
            throw new \RuntimeException('API key hoặc tên model không đúng định dạng.');
        }
        $nonce = random_bytes(SODIUM_CRYPTO_SECRETBOX_NONCEBYTES);
        $plain = json_encode(['userid' => (int)$USER->id, 'key' => $key]);
        sodium_memzero($key);
        $secret = base64_encode($nonce . sodium_crypto_secretbox($plain, $nonce, self::master()));
        sodium_memzero($plain);
        $data = (object)['userid' => $USER->id, 'secret' => $secret, 'model' => $model, 'timemodified' => time()];
        if ($row) { $data->id = $row->id; $DB->update_record('local_microlearning_aikeys', $data); }
        else { $DB->insert_record('local_microlearning_aikeys', $data); }
        self::clear_draft_cache();
    }
    public static function remove(): void {
        global $DB, $USER;
        require_login();
        $DB->delete_records('local_microlearning_aikeys', ['userid' => $USER->id]);
        self::clear_draft_cache();
    }
    private static function clear_draft_cache(): void {
        global $SESSION;
        unset($SESSION->microlearning_inputcache);
        if (!empty($SESSION->microlearning_import)) {
            unset($SESSION->microlearning_import->aicachekey, $SESSION->microlearning_import->aicacheresult);
        }
    }
    public static function credentials(): array {
        global $DB, $USER;
        require_login();
        $row = $DB->get_record('local_microlearning_aikeys', ['userid' => $USER->id]);
        if (!$row) { throw new \RuntimeException('Hãy lưu API key của bạn trong Cấu hình AI.'); }
        $raw = base64_decode($row->secret, true);
        if ($raw === false || strlen($raw) < 40) { throw new \RuntimeException('Không đọc được cấu hình AI.'); }
        $plain = sodium_crypto_secretbox_open(substr($raw, 24), substr($raw, 0, 24), self::master());
        if ($plain === false) { throw new \RuntimeException('Không giải mã được API key. Hãy lưu lại key.'); }
        $data = json_decode($plain, true); sodium_memzero($plain);
        if (($data['userid'] ?? 0) !== (int)$USER->id) { throw new \RuntimeException('Cấu hình AI không hợp lệ.'); }
        return ['key' => $data['key'], 'model' => $row->model];
    }
}
