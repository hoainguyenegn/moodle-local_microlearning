<?php
namespace local_microlearning;
defined('MOODLE_INTERNAL') || die();
use local_microlearning\services\user_ai_settings;

/** @covers \local_microlearning\services\user_ai_settings */
final class user_ai_settings_test extends \advanced_testcase {
    public function test_keys_are_encrypted_scoped_and_deletable(): void {
        global $DB;
        $this->resetAfterTest();
        $old = getenv('MICROLEARNING_KEY_ENCRYPTION');
        putenv('MICROLEARNING_KEY_ENCRYPTION=' . base64_encode(random_bytes(32)));
        try {
            $one = $this->getDataGenerator()->create_user();
            $two = $this->getDataGenerator()->create_user();
            $this->setUser($one);
            $key = 'test-only-' . str_repeat('a', 30);
            user_ai_settings::save($key, 'test-model');
            $row = $DB->get_record('local_microlearning_aikeys', ['userid' => $one->id], '*', MUST_EXIST);
            $this->assertStringNotContainsString($key, $row->secret);
            $this->assertSame($key, user_ai_settings::credentials()['key']);
            $this->setUser($two);
            $this->assertFalse(user_ai_settings::configuration()['enabled']);
            user_ai_settings::save('test-only-' . str_repeat('b', 30), 'test-model');
            $this->assertNotSame($key, user_ai_settings::credentials()['key']);
            user_ai_settings::remove();
            $this->assertFalse(user_ai_settings::configuration()['enabled']);
            $this->setUser($one);
            $this->assertSame($key, user_ai_settings::credentials()['key']);
        } finally { putenv($old === false ? 'MICROLEARNING_KEY_ENCRYPTION' : 'MICROLEARNING_KEY_ENCRYPTION=' . $old); }
    }
}
