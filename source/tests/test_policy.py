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
from core import DEFAULTS, Engine, atomic_json, generate_password, minutes, validate, window_for, next_start, reminder_start


class PolicyTests(unittest.TestCase):
    def setUp(self):
        base = Path(__file__).resolve().parents[2] / 'test-data'
        base.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=base)
        self.directory = Path(self.temp.name)
        self.clock = datetime(2026, 12, 10, 23, 55)
        self.monotonic = 1000
        self.config = copy.deepcopy(DEFAULTS)
        self.config.update(enabled=True)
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
        self.assertNotIn('password', other.config)

    def test_legacy_reminder_defaults_without_rewriting_config(self):
        self.config.pop('reminder_minutes')
        atomic_json(self.directory / 'config.json', self.config)
        before = (self.directory / 'config.json').read_bytes()
        self.assertEqual(self.reopen().config['reminder_minutes'], 5)
        self.assertEqual((self.directory / 'config.json').read_bytes(), before)

    def test_reminder_persists_presets_and_custom_limits(self):
        self.clock = datetime(2026, 12, 11, 9)
        for value in (1, 5, 10, 15, 30, 47, 120):
            with self.subTest(minutes=value):
                candidate = copy.deepcopy(self.engine.config)
                candidate['reminder_minutes'] = value
                self.engine.save(candidate)
                self.assertEqual(self.reopen().config['reminder_minutes'], value)

    def test_invalid_reminder_rejected_without_writes(self):
        before = (self.directory / 'config.json').read_bytes()
        original = copy.deepcopy(self.engine.config)
        for value in (0, -1, 121, True, False, 5.0, '10', '', None):
            with self.subTest(value=value):
                candidate = copy.deepcopy(original)
                candidate['reminder_minutes'] = value
                with self.assertRaisesRegex(ValueError, '提前提醒'):
                    self.engine.save(candidate)
                self.assertEqual(self.engine.config, original)
                self.assertEqual((self.directory / 'config.json').read_bytes(), before)

    def test_reminder_thresholds_and_start_boundary(self):
        start = datetime(2026, 12, 10, 23)
        for value in (1, 5, 10, 15, 30, 47, 120):
            with self.subTest(minutes=value):
                self.config['reminder_minutes'] = value
                threshold = start - timedelta(minutes=value)
                self.assertIsNone(reminder_start(self.config, threshold - timedelta(seconds=1)))
                self.assertEqual(reminder_start(self.config, threshold), start)
                self.assertEqual(reminder_start(self.config, start - timedelta(seconds=1)), start)
                self.assertIsNone(reminder_start(self.config, start))
                self.assertIsNone(reminder_start(self.config, start + timedelta(seconds=1)))

    def test_reminder_crosses_midnight_and_disabled_never_warns(self):
        self.config.update(start='00:15', reminder_minutes=30)
        self.assertEqual(reminder_start(self.config, datetime(2026, 12, 10, 23, 45)), datetime(2026, 12, 11, 0, 15))
        self.config['enabled'] = False
        self.assertIsNone(reminder_start(self.config, datetime(2026, 12, 10, 23, 55)))

    def test_locked_change_preserves_release(self):
        self.engine.unlock_current_window(self.engine.challenge())
        before = (self.directory / 'state.json').read_bytes()
        candidate = copy.deepcopy(self.engine.config)
        candidate['reminder_minutes'] = 120
        with self.assertRaises(ValueError):
            self.engine.save(candidate)
        self.assertTrue(self.reopen().status()['released'])
        self.assertEqual((self.directory / 'state.json').read_bytes(), before)

    def test_overnight_boundaries(self):
        for value, expected in [('2026-12-10T22:59:59', False), ('2026-12-10T23:00:00', True), ('2026-12-11T00:00:00', True), ('2026-12-11T06:59:59', True), ('2026-12-11T07:00:00', False)]:
            with self.subTest(value=value):
                self.assertEqual(bool(window_for(self.config, datetime.fromisoformat(value))), expected)

    def test_daily_schedule_ignores_legacy_weekday_selection(self):
        self.config['days'] = [3]  # Thursday
        for day in range(7):
            night = datetime(2026, 12, 7 + day, 23, 30)
            with self.subTest(day=day):
                self.assertIsNotNone(window_for(self.config, night))
                self.assertIsNotNone(window_for(self.config, night + timedelta(hours=7)))
                self.assertIsNone(window_for(self.config, night + timedelta(hours=8)))

    def test_legacy_profile_loads_daily_without_rewriting_private_files(self):
        for legacy_days in ([3], [], [7]):
            with self.subTest(days=legacy_days):
                self.config['days'] = legacy_days
                atomic_json(self.directory / 'config.json', self.config)
                original = (self.directory / 'config.json').read_bytes()
                reopened = self.reopen()
                self.assertNotIn('days', reopened.config)
                self.assertEqual(original, (self.directory / 'config.json').read_bytes())
                self.clock = datetime(2026, 12, 12, 23, 30)
                self.assertTrue(reopened.status()['blocked'])
                reopened.save(reopened.config)
                self.assertNotIn('days', json.loads((self.directory / 'config.json').read_text(encoding='utf-8')))

    def test_restart_without_release_stays_blocked_across_midnight(self):
        self.assertTrue(self.engine.status()['blocked'])
        self.advance(3600)
        reopened = self.reopen()
        self.assertTrue(reopened.config['enabled'])
        self.assertTrue(reopened.status()['blocked'])
        self.assertFalse(reopened.status()['released'])

    def test_restart_after_missing_a_whole_night_locks_next_night(self):
        self.engine.unlock_current_window(self.engine.challenge())
        self.clock = datetime(2026, 12, 13, 0, 30)
        self.assertTrue(self.reopen().status()['blocked'])

    def test_same_day_window(self):
        self.config.update(start='12:00', end='14:00')
        self.assertIsNotNone(window_for(self.config, datetime(2026, 12, 10, 13)))
        self.assertIsNone(window_for(self.config, datetime(2026, 12, 10, 23)))

    def test_invalid_schedule_rejected_without_mutation(self):
        for field, value in [('start', '24:00'), ('end', '07:60'), ('start', '3:00'), ('end', '23:00'), ('emergency_minutes', 0), ('emergency_minutes', 121), ('max_emergencies', 0), ('enabled', 'yes')]:
            candidate = copy.deepcopy(self.config)
            candidate[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.engine.save(candidate)
        self.assertEqual(self.engine.config, self.config)

    def test_legacy_password_ignored_and_challenge_never_saved(self):
        legacy = dict(self.config, password={'protected': 'obsolete'})
        atomic_json(self.directory / 'config.json', legacy)
        engine = self.reopen()
        self.assertNotIn('password', engine.config)
        first = engine.challenge()
        self.advance(600)
        self.assertEqual(first, engine.challenge())
        second = engine.challenge(refresh=True)
        self.assertNotEqual(first, second)
        with self.assertRaises(ValueError):
            engine.unlock_current_window(first)
        self.assertNotEqual(second, self.reopen().challenge())
        engine.unlock_current_window(second)
        for file in self.directory.glob('*.json'):
            self.assertNotIn(second, str(json.loads(file.read_text(encoding='utf8'))))

    def test_generated_password(self):
        for _ in range(10):
            value = generate_password()
            self.assertEqual(len(value), 64)
            for group in (string.ascii_lowercase, string.ascii_uppercase, string.digits, string.punctuation):
                self.assertTrue(any(char in group for char in value))
            self.assertFalse(any(char.isspace() for char in value))

    def test_generator_rejects_missing_character_groups(self):
        complete = 'aA0!' * 16
        with patch('core.secrets.choice', side_effect=list('a' * 64 + complete)) as choice:
            self.assertEqual(generate_password(), complete)
            self.assertEqual(choice.call_count, 128)

    def test_release_lasts_for_current_window_and_next_window_locks(self):
        self.assertTrue(self.engine.status()['blocked'])
        self.assertEqual(self.engine.unlock_current_window(self.engine.challenge()), datetime(2026, 12, 11, 7))
        self.assertFalse(self.engine.status()['blocked'])
        self.advance(901)
        self.assertFalse(self.engine.status()['blocked'])
        self.assertTrue(self.engine.config['enabled'])
        self.clock = datetime(2026, 12, 11, 23)
        self.assertTrue(self.engine.status()['blocked'])

    def test_restart_preserves_current_window_release(self):
        self.engine.unlock_current_window(self.engine.challenge())
        self.advance(300)
        reopened = self.reopen()
        status = reopened.status()
        self.assertFalse(status['blocked'])
        self.assertTrue(status['released'])
        self.advance(3600)
        self.assertFalse(reopened.status()['blocked'])
        self.assertTrue(reopened.config['enabled'])

    def test_midnight_release_stays_and_next_night_resets(self):
        self.engine.unlock_current_window(self.engine.challenge())
        self.advance(3600)
        self.assertTrue(self.engine.status()['released'])
        self.clock = datetime(2026, 12, 11, 23, 30)
        self.assertTrue(self.engine.status()['blocked'])
        self.assertFalse(self.engine.status()['released'])

    def test_release_ends_with_night(self):
        self.clock = datetime(2026, 12, 11, 6, 59)
        self.assertEqual(self.engine.unlock_current_window(self.engine.challenge()), datetime(2026, 12, 11, 7))
        self.advance(60)
        self.assertFalse(self.engine.status()['protected'])

    def test_wrong_password_does_not_grant_release(self):
        with self.assertRaises(ValueError):
            self.engine.unlock_current_window('wrong')
        self.assertTrue(self.engine.status()['blocked'])
        self.assertFalse(self.engine.status()['released'])

    def test_rate_limit_persists_after_restart(self):
        self.engine.challenge()
        for _ in range(5):
            self.assertFalse(self.engine.authenticate('wrong'))
        self.assertEqual(self.engine.retry_seconds(), 30)
        reopened = self.reopen()
        self.assertFalse(reopened.authenticate(reopened.challenge(refresh=True)))
        self.advance(30)
        self.assertTrue(reopened.authenticate(reopened.challenge()))

    def test_release_has_no_monotonic_fifteen_minute_limit(self):
        self.engine.unlock_current_window(self.engine.challenge())
        self.monotonic += 86400
        self.assertTrue(self.engine.status()['released'])
        self.assertFalse(self.engine.status()['blocked'])

    def test_released_window_still_rejects_disable(self):
        self.engine.unlock_current_window(self.engine.challenge())
        with self.assertRaises(ValueError):
            self.engine.disable()
        self.assertTrue(self.engine.status()['released'])

    def test_atomic_replace_failure_preserves_original(self):
        self.clock = datetime(2026, 12, 11, 9)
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

    def test_next_start_is_daily_and_obeys_start_boundary(self):
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 22, 55)), datetime(2026, 12, 10, 23))
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 23)), datetime(2026, 12, 11, 23))
        self.config['days'] = [4]
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 22, 55)), datetime(2026, 12, 10, 23))
        self.config['enabled'] = False
        self.assertIsNone(next_start(self.config, self.clock))

    def test_next_start_crosses_midnight_without_skipping_days(self):
        self.config.update(start='00:02', days=[4])
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 23, 57)), datetime(2026, 12, 11, 0, 2))
        self.config.update(start='23:00', days=[3])
        self.assertEqual(next_start(self.config, datetime(2026, 12, 10, 23, 1)), datetime(2026, 12, 11, 23))

    def test_disable_preserves_plan_and_emergency_state(self):
        self.engine.unlock_current_window(self.engine.challenge())
        before = copy.deepcopy(self.engine.config)
        state_bytes = (self.directory / 'state.json').read_bytes()
        self.clock = datetime(2026, 12, 11, 9)
        self.engine.disable()
        reopened = self.reopen()
        self.assertFalse(reopened.config['enabled'])
        self.assertFalse(reopened.status()['blocked'])
        before['enabled'] = False
        self.assertEqual(reopened.config, before)
        self.assertEqual((self.directory / 'state.json').read_bytes(), state_bytes)
        reopened.save(self.config)
        self.assertFalse(reopened.status()['blocked'])

    def test_disable_write_failure_keeps_saved_configuration(self):
        self.clock = datetime(2026, 12, 11, 9)
        before = (self.directory / 'config.json').read_bytes()
        with patch('core.os.replace', side_effect=PermissionError('test locked file')):
            with self.assertRaises(PermissionError):
                self.engine.disable()
        self.assertTrue(self.engine.config['enabled'])
        self.assertEqual((self.directory / 'config.json').read_bytes(), before)

    def test_active_legacy_grace_becomes_current_window_release(self):
        self.engine.status()
        self.engine.state.update(grace_until=self.clock.timestamp() + 60, used=1)
        self.engine.save_state()
        reopened = self.reopen()
        self.assertTrue(reopened.status()['released'])
        self.advance(901)
        self.assertTrue(reopened.status()['released'])

    def test_expired_legacy_grace_does_not_release_and_quota_is_unused(self):
        self.engine.status()
        self.engine.state.update(grace_until=self.clock.timestamp() - 1, used=999)
        self.engine.save_state()
        self.assertTrue(self.engine.status()['blocked'])
        self.engine.unlock_current_window(self.engine.challenge())
        self.assertTrue(self.engine.status()['released'])

    def test_failed_release_write_stays_blocked(self):
        self.engine.status()
        def write(path, data):
            if data.get('released_window'):
                raise PermissionError('test release write failure')
            atomic_json(path, data)
        with patch('core.atomic_json', side_effect=write), self.assertRaises(PermissionError):
            self.engine.unlock_current_window(self.engine.challenge())
        self.assertTrue(self.engine.status()['blocked'])
        self.assertTrue(self.reopen().status()['blocked'])

    def test_release_does_not_extend_to_changed_window_end(self):
        self.engine.unlock_current_window(self.engine.challenge())
        candidate = copy.deepcopy(self.engine.config)
        candidate['end'] = '08:00'
        with self.assertRaises(ValueError):
            self.engine.save(candidate)
        self.assertTrue(self.engine.status()['released'])

    def test_cutoff_legacy_default_and_daytime_fallback_without_rewrite(self):
        del self.config['cutoff']
        for start, end, expected in [('23:00', '07:00', '12:00'), ('10:00', '13:00', '09:59')]:
            path = self.directory / 'config.json'
            atomic_json(path, dict(self.config, start=start, end=end))
            original = path.read_bytes()
            self.assertEqual(self.reopen().config['cutoff'], expected)
            self.assertEqual(path.read_bytes(), original)

    def test_cutoff_can_move_earlier_and_lock_immediately(self):
        self.clock = datetime(2026, 12, 10, 11)
        self.engine.save(dict(self.config, cutoff='10:30'))
        self.assertEqual(self.reopen().commitment_end(), datetime(2026, 12, 11, 7))
        with self.assertRaisesRegex(ValueError, '计划已锁定'):
            self.engine.save(dict(self.config, cutoff='18:00'))

    def test_cutoff_must_leave_time_to_edit(self):
        self.clock = datetime(2026, 12, 10, 10)
        for cutoff in ('07:00', '03:00', '23:00', '23:01', '24:00', None):
            with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                self.engine.save(dict(self.config, cutoff=cutoff))
        self.assertEqual(self.reopen().config, self.config)

    def test_legacy_equal_cutoff_around_midnight(self):
        path = self.directory / 'config.json'
        atomic_json(path, dict(self.config, start='00:00', cutoff='00:00'))
        original = path.read_bytes()
        engine = self.reopen()
        self.assertEqual(engine.config['cutoff'], '23:59')
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(ValueError):
            engine.save(dict(engine.config, cutoff='00:00'))

    def test_short_legacy_gap_can_be_disabled_but_not_reenabled(self):
        atomic_json(self.directory / 'config.json', dict(self.config, start='07:01', cutoff='07:01'))
        engine = self.reopen()
        engine.now = lambda: datetime(2026, 12, 10, 7)
        engine.disable()
        self.assertFalse(engine.config['enabled'])
        with self.assertRaises(ValueError):
            engine.save(dict(engine.config, enabled=True))

    def test_cutoff_after_midnight(self):
        self.clock = datetime(2026, 12, 10, 9)
        self.engine.save(dict(self.config, start='01:30', cutoff='00:15'))
        self.clock = datetime(2026, 12, 11, 0, 14, 59)
        self.assertIsNone(self.engine.commitment_end())
        self.advance(1)
        self.assertEqual(self.reopen().commitment_end(), datetime(2026, 12, 11, 7))
        self.clock = datetime(2026, 12, 11, 7)
        self.assertIsNone(self.engine.commitment_end())

    def test_commitment_boundaries_and_restart(self):
        for stamp, locked in [('2026-12-10T11:59:59', False), ('2026-12-10T12:00:00', True), ('2026-12-11T00:00:00', True), ('2026-12-11T06:59:59', True), ('2026-12-11T07:00:00', False)]:
            self.clock = datetime.fromisoformat(stamp)
            self.assertEqual(self.reopen().commitment_end() is not None, locked)

    def test_all_mutations_rejected_and_disk_unchanged(self):
        before = (self.directory / 'config.json').read_bytes()
        for field, value in [('enabled', False), ('cutoff', '22:15'), ('start', '23:30'), ('end', '06:00'), ('autostart', False)]:
            candidate = copy.deepcopy(self.engine.config)
            candidate[field] = value
            with self.assertRaises(ValueError):
                self.engine.save(candidate)
            self.assertEqual((self.directory / 'config.json').read_bytes(), before)

    def test_after_midnight_start_commits_previous_noon(self):
        self.engine.config.update(start='01:00', end='08:00')
        self.clock = datetime(2026, 12, 10, 12)
        self.assertEqual(self.engine.commitment_end(), datetime(2026, 12, 11, 8))
        self.clock = datetime(2026, 12, 11, 8)
        self.assertIsNone(self.engine.commitment_end())

if __name__ == '__main__':
    unittest.main(verbosity=2)
