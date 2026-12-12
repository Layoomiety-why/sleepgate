"""Checks included in the EXE. They use temporary data, never the live profile."""
import copy
from datetime import datetime, timedelta
import json
import string
from pathlib import Path
import tempfile

from core import DEFAULTS, VERSION, Engine, atomic_json, generate_password, hash_password, verify_password, window_for, next_start

def run_checks(base_directory=None):
    results = []
    if base_directory:
        Path(base_directory).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='sleepgate-check-', dir=base_directory) as td:
        config = copy.deepcopy(DEFAULTS)
        password = 'SleepGate-local-test!2026'
        config.update(enabled=True, password=hash_password(password))
        def check(name, condition):
            if not condition:
                raise AssertionError(name)
            results.append({'name': name, 'passed': True})
        try:
            from importlib.metadata import version
            from tktimepicker import SpinTimePickerModern, constants
            check('timepicker_dependency_version', version('tkTimePicker') == '2.0.2')
            check('timepicker_modern_24_hour_available', SpinTimePickerModern.__name__ == 'SpinTimePickerModern' and constants.HOURS24 == 1)
            license_path = Path(__file__).with_name('TKTIMEPICKER_LICENSE.txt')
            check('timepicker_license_included', license_path.is_file() and 'Copyright (c) 2021 Paul' in license_path.read_text(encoding='utf-8'))
            from platform_windows import APP_USER_MODEL_ID, current_app_identity, set_app_identity, protect_password, unprotect_password
            set_app_identity()
            check('independent_taskbar_identity', current_app_identity() == APP_USER_MODEL_ID)
            generated = generate_password()
            check('generated_password_64_characters', len(generated) == 64)
            for name, group in [('lowercase', string.ascii_lowercase), ('uppercase', string.ascii_uppercase),
                                ('digits', string.digits), ('symbols', string.punctuation)]:
                check('generated_password_has_' + name, any(char in group for char in generated))
            check('generated_password_hash_roundtrip', verify_password(generated, hash_password(generated)))
            protected = protect_password(generated)
            check('encrypted_password_roundtrip', unprotect_password(protected) == generated)
            check('encrypted_password_is_not_plaintext', generated not in protected)
            config['password']['protected'] = protect_password(password)
            check('password_correct', verify_password(password, config['password']))
            check('password_wrong', not verify_password('wrong', config['password']))
            check('upcoming_start_five_minutes', next_start(config, datetime(2026, 12, 10, 22, 55)) == datetime(2026, 12, 10, 23))
            midnight = copy.deepcopy(config)
            midnight['start'] = '00:02'
            check('upcoming_start_across_midnight', next_start(midnight, datetime(2026, 12, 10, 23, 57)) == datetime(2026, 12, 11, 0, 2))
            check('before_start', window_for(config, datetime(2026, 12, 10, 22, 59, 59)) is None)
            check('at_start', window_for(config, datetime(2026, 12, 10, 23, 0)) is not None)
            check('after_midnight', window_for(config, datetime(2026, 12, 11, 0, 1)) is not None)
            check('at_end', window_for(config, datetime(2026, 12, 11, 7, 0)) is None)
            atomic_json(Path(td) / 'config.json', config)
            clock = [datetime(2026, 12, 10, 23, 5)]
            ticks = [100.0]
            engine = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
            check('initial_lock', engine.status()['blocked'])
            check('restart_without_password_stays_locked', Engine(td, now=lambda: clock[0]).status()['blocked'])
            legacy = copy.deepcopy(config)
            legacy['days'] = [3]
            check('legacy_weekdays_do_not_skip_next_night', window_for(legacy, datetime(2026, 12, 11, 23, 5)) is not None)
            end = engine.unlock_current_window(password)
            check('immediate_current_window_release', end == datetime(2026, 12, 11, 7) and engine.status()['released'])
            check('release_keeps_future_schedule_enabled', engine.config['enabled'])
            reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
            check('restart_preserves_release', not reopened.status()['blocked'] and reopened.status()['released'])
            check('restart_preserves_encrypted_password', unprotect_password(reopened.config['password']['protected']) == password)
            clock[0] += timedelta(minutes=16)
            ticks[0] += 960
            check('no_fifteen_minute_relock', not engine.status()['blocked'])
            clock[0] = datetime(2026, 12, 11, 0, 5)
            ticks[0] += 3600
            check('midnight_keeps_release', engine.status()['released'])
            clock[0] = datetime(2026, 12, 11, 7, 0)
            check('normal_end_unlocks', not engine.status()['blocked'])
            clock[0] = datetime(2026, 12, 11, 23, 5)
            check('new_night_automatically_locks', engine.status()['blocked'] and not engine.status()['released'])
            check('no_plaintext_password', password not in (Path(td) / 'config.json').read_text(encoding='utf-8'))
            expected = copy.deepcopy(engine.config)
            state_bytes = (Path(td) / 'state.json').read_bytes()
            check('commitment_survives_restart', reopened.commitment_end() is not None)
            try:
                engine.disable()
                check('locked_disable_rejected', False)
            except ValueError:
                check('locked_disable_rejected', engine.config['enabled'])
            clock[0] = datetime(2026, 12, 12, 9)
            engine.save(dict(engine.config, cutoff='15:45'))
            expected['cutoff'] = '15:45'
            clock[0] = datetime(2026, 12, 12, 15, 44)
            engine = Engine(td, now=lambda: clock[0])
            check('custom_cutoff_reopened', engine.config['cutoff'] == '15:45' and engine.commitment_end() is None)
            clock[0] += timedelta(minutes=1)
            check('custom_cutoff_locks', engine.commitment_end() == datetime(2026, 12, 13, 7))
            clock[0] = datetime(2026, 12, 13, 7)
            engine.disable()
            expected['enabled'] = False
            check('explicit_disable_preserves_saved_plan', engine.config == expected)
            check('explicit_disable_preserves_emergency_state', (Path(td) / 'state.json').read_bytes() == state_bytes)
            reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
            check('reopen_after_explicit_exit_stays_disabled', not reopened.config['enabled'] and not reopened.status()['blocked'])
        except Exception as exc:
            results.append({'name': 'failure', 'passed': False, 'error': str(exc)})
    return {'product': 'SleepGate', 'version': VERSION, 'passed': all(r['passed'] for r in results), 'checks': results}
