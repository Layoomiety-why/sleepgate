import copy
from datetime import datetime, timedelta
import json
import string
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import DEFAULTS, Engine, atomic_json, generate_password, hash_password, minutes, strong_password, validate, verify_password, window_for, next_start

TEST_PASSWORD = 'An-emergency-passphrase!2026'
HASH = hash_password(TEST_PASSWORD)

class PolicyTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[2] / 'test-data'
        base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=base)
        self.directory = Path(self.temp.name)
        self.clock = datetime(2026, 12, 10, 23, 55)
        self.monotonic = 1000
        self.config = copy.deepcopy(DEFAULTS)
        self.config.update(enabled=True, password=copy.deepcopy(HASH))
        atomic_json(self.directory / 'config.json', self.config)
        self.engine = self.reopen()

    def tearDown(self):
        self.temp.cleanup()

    def reopen(self):
        return Engine(self.directory, now=lambda: self.clock, monotonic=lambda: self.monotonic)

    def advance(self, seconds):
        self.clock += timedelta(seconds=seconds)
        self.monotonic += seconds

    def test_fresh_install_disabled_and_password_missing(self):
        other = Engine(self.directory / 'fresh')
        self.assertFalse(other.config['enabled'])
        self.assertFalse(other.status()['blocked'])
        self.assertIsNone(other.config['password'])

    def test_overnight_boundaries(self):
        for value, expected in [('2026-12-10T22:59:59', False), ('2026-12-10T23:00:00', True), ('2026-12-11T00:00:00', True), ('2026-12-11T06:59:59', True), ('2026-12-11T07:00:00', False)]:
            with self.subTest(value=value):
                self.assertEqual(bool(window_for(self.config, datetime.fromisoformat(value))), expected)

    def test_weekday_is_start_day(self):
        self.config['days'] = [3]  # Thursday
        self.assertIsNotNone(window_for(self.config, datetime(2026, 12, 11, 6, 30)))
        self.assertIsNone(window_for(self.config, datetime(2026, 12, 11, 23, 30)))
        self.assertIsNone(window_for(self.config, datetime(2026, 12, 10, 6, 30)))

    def test_same_day_window(self):
        self.config.update(start='12:00', end='14:00')
        self.assertIsNotNone(window_for(self.config, datetime(2026, 12, 10, 13)))
        self.assertIsNone(window_for(self.config, datetime(2026, 12, 10, 23)))

    def test_invalid_schedule_rejected_without_mutation(self):
        for field, value in [('start', '24:00'), ('end', '07:60'), ('start', '3:00'), ('days', []), ('days', [7]), ('end', '23:00'), ('emergency_minutes', 0), ('emergency_minutes', 121), ('max_emergencies', 0), ('password', None), ('enabled', 'yes')]:
            candidate = copy.deepcopy(self.config)
            candidate[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.engine.save(candidate)
        self.assertEqual(self.engine.config, self.config)

    def test_password_is_salted_and_verifiable(self):
        second = hash_password(TEST_PASSWORD)
        self.assertNotEqual(second['salt'], HASH['salt'])
        self.assertTrue(verify_password(TEST_PASSWORD, second))
        self.assertFalse(verify_password('wrong', second))
        self.assertNotIn(TEST_PASSWORD, json.dumps(second))

    def test_unicode_long_passphrase(self):
        value = '今晚早点休息明早继续完成工作并保持充足睡眠和清醒头脑'
        self.assertTrue(verify_password(value, hash_password(value)))

    def test_weak_password_and_generated_password(self):
        self.assertFalse(strong_password('1234567890'))
        self.assertFalse(strong_password('a' * 16))
        for _ in range(10):
            value = generate_password()
            self.assertTrue(strong_password(value))
            self.assertEqual(len(value), 64)
            for group in (string.ascii_lowercase, string.ascii_uppercase, string.digits, string.punctuation):
                self.assertTrue(any(char in group for char in value))
            self.assertFalse(any(char.isspace() for char in value))

    def test_generator_rejects_missing_character_groups(self):
        complete = 'aA0!' * 16
        with patch('core.secrets.choice', side_effect=list('a' * 64 + complete)) as choice:
            self.assertEqual(generate_password(), complete)
            self.assertEqual(choice.call_count, 128)

    def test_emergency_immediate_and_relock(self):
        self.assertTrue(self.engine.status()['blocked'])
        self.assertEqual(self.engine.emergency(TEST_PASSWORD), 900)
        self.assertFalse(self.engine.status()['blocked'])
        self.advance(899)
        self.assertFalse(self.engine.status()['blocked'])
        self.advance(1)
        self.assertTrue(self.engine.status()['blocked'])

    def test_restart_preserves_quota_and_grace(self):
        self.engine.emergency(TEST_PASSWORD)
        self.advance(300)
        reopened = self.reopen()
        status = reopened.status()
        self.assertFalse(status['blocked'])
        self.assertEqual(status['used'], 1)
        self.assertEqual(status['grace_seconds'], 600)
        self.advance(600)
        self.assertTrue(reopened.status()['blocked'])
        with self.assertRaises(ValueError):
            reopened.emergency(TEST_PASSWORD)

    def test_midnight_quota_stays_and_next_night_resets(self):
        self.engine.emergency(TEST_PASSWORD)
        self.advance(3600)
        self.assertEqual(self.engine.status()['used'], 1)
        self.clock = datetime(2026, 12, 11, 23, 30)
        self.assertEqual(self.engine.status()['used'], 0)

    def test_grace_ends_with_night(self):
        self.clock = datetime(2026, 12, 11, 6, 59)
        self.assertEqual(self.engine.emergency(TEST_PASSWORD), 60)
        self.advance(60)
        self.assertFalse(self.engine.status()['protected'])

    def test_wrong_password_does_not_grant_grace(self):
        with self.assertRaises(ValueError):
            self.engine.emergency('wrong')
        self.assertTrue(self.engine.status()['blocked'])
        self.assertEqual(self.engine.status()['used'], 0)

    def test_rate_limit_persists_after_restart(self):
        self.engine.status()
        for _ in range(5):
            self.assertFalse(self.engine.authenticate('wrong'))
        self.assertEqual(self.engine.retry_seconds(), 30)
        reopened = self.reopen()
        self.assertFalse(reopened.authenticate(TEST_PASSWORD))
        self.advance(30)
        self.assertTrue(reopened.authenticate(TEST_PASSWORD))

    def test_monotonic_caps_clock_rollback_grace(self):
        self.engine.emergency(TEST_PASSWORD)
        self.advance(600)
        self.clock -= timedelta(minutes=5)
        self.advance(300)
        self.assertTrue(self.engine.status()['blocked'])

    def test_reenable_does_not_reset_quota(self):
        self.engine.emergency(TEST_PASSWORD)
        self.advance(901)
        off = copy.deepcopy(self.engine.config)
        off['enabled'] = False
        self.engine.save(off)
        self.assertFalse(self.engine.status()['protected'])
        self.engine.save(self.config)
        self.assertEqual(self.engine.status()['used'], 1)

    def test_atomic_replace_failure_preserves_original(self):
        before = (self.directory / 'config.json').read_bytes()
        candidate = copy.deepcopy(self.config)
        candidate['start'] = '22:30'
        with patch('core.os.replace', side_effect=PermissionError('test locked file')):
            with self.assertRaises(PermissionError):
                self.engine.save(candidate)
        self.assertEqual(before, (self.directory / 'config.json').read_bytes())
        self.assertEqual(self.engine.config, self.config)
        self.assertFalse(list(self.directory.glob('*.tmp')))

    def test_corrupt_config_is_reported(self):
        (self.directory / 'config.json').write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.reopen()

    def test_corrupt_state_is_reported(self):
        (self.directory / 'state.json').write_text('[]', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.reopen()

    def test_next_start_obeys_enabled_days_and_start_boundary(self):
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 22, 55)), datetime(2026, 12, 10, 23))
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 23)), datetime(2026, 12, 11, 23))
        self.config['days'] = [4]
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 22, 55)), datetime(2026, 12, 11, 23))
        self.config['enabled'] = False
        self.assertIsNone(next_start(self.config, self.clock))

    def test_next_start_crosses_midnight_and_next_week(self):
        self.config.update(start='00:02', days=[4])
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 23, 57)), datetime(2026, 12, 11, 0, 2))
        self.config.update(start='23:00', days=[3])
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 23, 1)), datetime(2026, 12, 17, 23))

    def test_disable_preserves_plan_password_and_emergency_state(self):
        self.engine.emergency(TEST_PASSWORD)
        before = copy.deepcopy(self.engine.config)
        state_bytes = (self.directory / 'state.json').read_bytes()
        self.engine.disable()
        reopened = self.reopen()
        self.assertFalse(reopened.config['enabled'])
        self.assertFalse(reopened.status()['blocked'])
        before['enabled'] = False
        self.assertEqual(reopened.config, before)
        self.assertEqual((self.directory / 'state.json').read_bytes(), state_bytes)
        reopened.save(self.config)
        self.assertEqual(reopened.status()['used'], 1)
        self.assertGreater(reopened.status()['grace_seconds'], 0)

    def test_disable_write_failure_keeps_saved_configuration(self):
        before = (self.directory / 'config.json').read_bytes()
        with patch('core.os.replace', side_effect=PermissionError('test locked file')):
            with self.assertRaises(PermissionError):
                self.engine.disable()
        self.assertTrue(self.engine.config['enabled'])
        self.assertEqual((self.directory / 'config.json').read_bytes(), before)

if __name__ == '__main__':
    unittest.main(verbosity=2)
