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
            from platform_windows import APP_USER_MODEL_ID, current_app_identity, set_app_identity
            set_app_identity()
            check('independent_taskbar_identity', current_app_identity() == APP_USER_MODEL_ID)
            generated = generate_password()
            check('generated_password_64_characters', len(generated) == 64)
            for name, group in [('lowercase', string.ascii_lowercase), ('uppercase', string.ascii_uppercase),
                                ('digits', string.digits), ('symbols', string.punctuation)]:
                check('generated_password_has_' + name, any(char in group for char in generated))
            check('generated_password_hash_roundtrip', verify_password(generated, hash_password(generated)))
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
            duration = engine.emergency(password)
            check('immediate_emergency', duration == 900 and not engine.status()['blocked'])
            reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
            check('restart_preserves_grace', not reopened.status()['blocked'] and reopened.status()['used'] == 1)
            clock[0] += timedelta(minutes=16)
            ticks[0] += 960
            check('automatic_relock', engine.status()['blocked'])
            try:
                engine.emergency(password)
                check('quota_enforced', False)
            except ValueError:
                check('quota_enforced', True)
            clock[0] = datetime(2026, 12, 11, 0, 5)
            ticks[0] += 3600
            check('midnight_does_not_reset_quota', engine.status()['used'] == 1)
            clock[0] = datetime(2026, 12, 11, 7, 0)
            check('normal_end_unlocks', not engine.status()['blocked'])
            clock[0] = datetime(2026, 12, 11, 23, 5)
            check('new_night_resets_quota', engine.status()['used'] == 0)
            check('no_plaintext_password', password not in (Path(td) / 'config.json').read_text(encoding='utf-8'))
            expected = copy.deepcopy(engine.config)
            state_bytes = (Path(td) / 'state.json').read_bytes()
            engine.disable()
            expected['enabled'] = False
            check('explicit_disable_preserves_saved_plan', engine.config == expected)
            check('explicit_disable_preserves_emergency_state', (Path(td) / 'state.json').read_bytes() == state_bytes)
            reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
            check('reopen_after_explicit_exit_stays_disabled', not reopened.config['enabled'] and not reopened.status()['blocked'])
        except Exception as exc:
            results.append({'name': 'failure', 'passed': False, 'error': str(exc)})
    return {'product': 'SleepGate', 'version': VERSION, 'passed': all(r['passed'] for r in results), 'checks': results}
