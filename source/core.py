"""Platform-independent bedtime policy. No UI, OS actions or network calls."""
from __future__ import annotations

import copy
import hashlib
import hmac
import json
import os
import secrets
import string
import time
from datetime import datetime, timedelta
from pathlib import Path

VERSION = '0.6.2'
DEFAULTS = {
    'version': 1, 'enabled': False, 'start': '23:00', 'end': '07:00', 'cutoff': '12:00',
    'emergency_minutes': 15, 'max_emergencies': 1,
    'autostart': True, 'keyboard_guard': True, 'password': None, 'reminder_minutes': 5,
}

def minutes(value):
    if not isinstance(value, str) or len(value) != 5 or value[2] != ':':
        raise ValueError('时间请使用 HH:MM 格式，例如 23:00。')
    hour, minute = map(int, value.split(':'))
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError('小时应为 00—23，分钟应为 00—59。')
    return hour * 60 + minute

def validate_times(start, end, cutoff):
    # Walk forward from wake-up, including bedtimes after midnight.
    gap = (minutes(start) - minutes(end)) % 1440
    if gap < 2:
        raise ValueError('结束到下次开始至少需间隔 2 分钟，才能设置修改截止时间。')
    if not 0 < (minutes(cutoff) - minutes(end)) % 1440 < gap:
        raise ValueError(f'修改截止时间须晚于结束时间 {end}，并早于下次开始时间 {start}。')


def validate(config, *, legacy=False):
    config.setdefault('reminder_minutes', 5)
    if type(config['reminder_minutes']) is not int or not 1 <= config['reminder_minutes'] <= 120:
        raise ValueError('提前提醒请输入 1—120 之间的整数分钟。')
    for key in ('enabled', 'autostart', 'keyboard_guard'):
        if type(config.get(key)) is not bool:
            raise ValueError('开关配置无效：' + key)
    start, end = minutes(config['start']), minutes(config['end'])
    gap = (start - end) % 1440
    missing = 'cutoff' not in config
    cutoff = minutes(config.setdefault('cutoff', DEFAULTS['cutoff']))
    if missing or (legacy and cutoff == start):
        if not 0 < (cutoff - end) % 1440 < gap:
            # Keep a one-minute legacy gap readable so the user can still disable it.
            previous = (start - 1) % 1440 if gap > 1 else start
            config['cutoff'] = f'{previous // 60:02d}:{previous % 60:02d}'
    if not (legacy and gap == 1 and config['cutoff'] == config['start']):
        validate_times(config['start'], config['end'], config['cutoff'])
    for key, minimum, maximum in [('emergency_minutes', 1, 120), ('max_emergencies', 1, 10)]:
        if type(config[key]) is not int or not minimum <= config[key] <= maximum:
            raise ValueError('应急时长应为 1—120 分钟，次数应为 1—10 次。')
    pwd = config.get('password')
    if pwd:
        if pwd.get('algorithm') != 'pbkdf2_sha256' or pwd.get('iterations') != 240000:
            raise ValueError('口令记录无效。')
        if len(bytes.fromhex(pwd['salt'])) != 24 or len(bytes.fromhex(pwd['hash'])) != 32:
            raise ValueError('口令记录无效。')
    if config['enabled'] and not pwd:
        raise ValueError('启用限制前，请先设置应急口令。')
    # Weekday selection was removed: legacy profiles now run every day.
    config.pop('days', None)
    return config

def strong_password(value):
    categories = sum([any(c.isalpha() for c in value), any(c.isdigit() for c in value), any(not c.isalnum() and not c.isspace() for c in value)])
    return (len(value) >= 16 and categories >= 2) or (len(value) >= 24 and bool(value.strip()))

def generate_password():
    groups = (string.ascii_lowercase, string.ascii_uppercase, string.digits, string.punctuation)
    alphabet = ''.join(groups)
    while True:
        value = ''.join(secrets.choice(alphabet) for _ in range(64))
        # Sample every position independently, rejecting strings missing a group.
        if all(any(char in group for char in value) for group in groups):
            return value

def hash_password(value):
    if not strong_password(value):
        raise ValueError('口令至少 16 位，含字母、数字、符号中的两类；或使用至少 24 位长口令。')
    salt = secrets.token_bytes(24)
    return {'algorithm': 'pbkdf2_sha256', 'iterations': 240000, 'salt': salt.hex(),
            'hash': hashlib.pbkdf2_hmac('sha256', value.encode('utf-8'), salt, 240000).hex()}

def verify_password(value, record):
    if not record:
        return False
    try:
        digest = hashlib.pbkdf2_hmac('sha256', value.encode('utf-8'), bytes.fromhex(record['salt']), record['iterations']).hex()
        return hmac.compare_digest(digest, record['hash'])
    except (KeyError, ValueError, TypeError):
        return False

def window_for(config, now):
    """Return the daily [start,end) window, including its overnight portion."""
    if not config['enabled']:
        return None
    start_min, end_min = minutes(config['start']), minutes(config['end'])
    for ago in (0, 1):
        day = now.date() - timedelta(days=ago)
        start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=start_min)
        end = datetime.combine(day, datetime.min.time()) + timedelta(minutes=end_min)
        if end_min < start_min:
            end += timedelta(days=1)
        if start <= now < end:
            return start, end
    return None

def next_start(config, now):
    """Return the next daily start strictly after now."""
    if not config['enabled']:
        return None
    start_min = minutes(config['start'])
    for ahead in (0, 1):
        day = now.date() + timedelta(days=ahead)
        start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=start_min)
        if start > now:
            return start
    return None


def reminder_start(config, now):
    """Return the upcoming start only while its configured reminder is due."""
    start = next_start(config, now)
    if start is not None and 0 < (start - now).total_seconds() <= config.get('reminder_minutes', 5) * 60:
        return start
    return None


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + secrets.token_hex(6) + '.tmp')
    try:
        with temporary.open('w', encoding='utf-8', newline='\n') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)

def read_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return copy.deepcopy(default)

class Engine:
    def __init__(self, directory, now=None, monotonic=None):
        self.directory = Path(directory)
        self.now = now or datetime.now
        self.monotonic = monotonic or time.monotonic
        saved = read_json(self.directory / 'config.json', {})
        config = {**copy.deepcopy(DEFAULTS), **saved}
        if 'cutoff' not in saved:
            config.pop('cutoff')  # Apply the legacy default in validate.
        self.config = validate(config, legacy=True)
        self.state = read_json(self.directory / 'state.json', {})
        if not isinstance(self.state, dict):
            raise ValueError('应急记录文件无效，请保留文件并恢复备份。')
        self._auth_deadline = None

    def save(self, config):
        disabling = self.config['enabled'] and config == dict(self.config, enabled=False)
        validate(config, legacy=disabling)
        if config != self.config:
            self.require_editable()
        atomic_json(self.directory / 'config.json', config)
        self.config = copy.deepcopy(config)

    def commitment_end(self):
        """Return the end of the saved [cutoff, end) interval, including midnight."""
        interval = window_for(dict(self.config, start=self.config['cutoff']), self.now())
        return interval[1] if interval else None

    def require_editable(self):
        end = self.commitment_end()
        if end is not None:
            raise ValueError(f'计划已锁定，至 {end:%m月%d日 %H:%M} 才可修改、停用或退出。')

    def save_state(self):
        atomic_json(self.directory / 'state.json', self.state)

    def disable(self):
        """Explicit tray exit stops the schedule but retains the saved settings."""
        if self.config['enabled']:
            candidate = copy.deepcopy(self.config)
            candidate['enabled'] = False
            self.save(candidate)

    def status(self):
        now = self.now()
        window = window_for(self.config, now)
        if not window:
            return {'blocked': False, 'protected': False, 'released': False, 'end': None, 'window': None}
        start, end = window
        key = start.isoformat()
        if self.state.get('window') != key:
            self.state = {'window': key, 'used': 0, 'grace_until': 0, 'failures': 0, 'retry_after': 0}
            self.save_state()
        release_key = key + '/' + end.isoformat()
        # An existing, still-valid timed release was already authenticated.
        # Upgrade it to the new full-window release, without reviving expired ones.
        if self.state.get('grace_until', 0) > now.timestamp():
            candidate = copy.deepcopy(self.state)
            candidate.update(released_window=release_key, grace_until=0)
            atomic_json(self.directory / 'state.json', candidate)
            self.state = candidate
        released = self.state.get('released_window') == release_key
        return {'blocked': not released, 'protected': True, 'released': released, 'end': end, 'window': key}

    def retry_seconds(self):
        wall = max(0, self.state.get('retry_after', 0) - self.now().timestamp())
        monotonic = max(0, (self._auth_deadline or 0) - self.monotonic())
        return max(wall, monotonic)

    def authenticate(self, value):
        if self.retry_seconds() > 0:
            return False
        if verify_password(value, self.config.get('password')):
            self.state['failures'] = 0
            self.state['retry_after'] = 0
            self._auth_deadline = None
            self.save_state()
            return True
        failures = self.state.get('failures', 0) + 1
        delay = min(300, 30 * 2 ** min(4, failures - 5)) if failures >= 5 else 0
        self.state.update(failures=failures, retry_after=self.now().timestamp() + delay if delay else 0)
        self._auth_deadline = self.monotonic() + delay
        self.save_state()
        return False

    def unlock_current_window(self, value):
        status = self.status()
        if not status['blocked']:
            raise ValueError('当前没有需要解除的限制。')
        if not self.authenticate(value):
            raise ValueError('口令不正确或尝试过于频繁。')
        candidate = copy.deepcopy(self.state)
        candidate.update(released_window=status['window'] + '/' + status['end'].isoformat(), grace_until=0)
        atomic_json(self.directory / 'state.json', candidate)
        self.state = candidate
        return status['end']
