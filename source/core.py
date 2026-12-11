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

VERSION = '0.2.4'
DEFAULTS = {
    'version': 1, 'enabled': False, 'start': '23:00', 'end': '07:00',
    'days': list(range(7)), 'emergency_minutes': 15, 'max_emergencies': 1,
    'autostart': True, 'keyboard_guard': True, 'password': None,
}

def minutes(value):
    if not isinstance(value, str) or len(value) != 5 or value[2] != ':':
        raise ValueError('时间请使用 HH:MM 格式，例如 23:00。')
    hour, minute = map(int, value.split(':'))
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError('小时应为 00—23，分钟应为 00—59。')
    return hour * 60 + minute

def validate(config):
    for key in ('enabled', 'autostart', 'keyboard_guard'):
        if type(config.get(key)) is not bool:
            raise ValueError('开关配置无效：' + key)
    if minutes(config['start']) == minutes(config['end']):
        raise ValueError('开始和结束时间不能相同。')
    if not config['days'] or any(type(d) is not int or d not in range(7) for d in config['days']):
        raise ValueError('请至少选择一天。')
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
    """Return [start,end) anchored to the chosen START weekday, including midnight."""
    if not config['enabled']:
        return None
    start_min, end_min = minutes(config['start']), minutes(config['end'])
    for ago in (0, 1):
        day = now.date() - timedelta(days=ago)
        if day.weekday() not in config['days']:
            continue
        start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=start_min)
        end = datetime.combine(day, datetime.min.time()) + timedelta(minutes=end_min)
        if end_min < start_min:
            end += timedelta(days=1)
        if start <= now < end:
            return start, end
    return None

def next_start(config, now):
    """Return the next selected start strictly after now, including next week."""
    if not config['enabled']:
        return None
    start_min = minutes(config['start'])
    for ahead in range(8):
        day = now.date() + timedelta(days=ahead)
        if day.weekday() in config['days']:
            start = datetime.combine(day, datetime.min.time()) + timedelta(minutes=start_min)
            if start > now:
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
        self.config = validate({**copy.deepcopy(DEFAULTS), **read_json(self.directory / 'config.json', {})})
        self.state = read_json(self.directory / 'state.json', {})
        if not isinstance(self.state, dict):
            raise ValueError('应急记录文件无效，请保留文件并恢复备份。')
        self._grace_deadline = None
        self._auth_deadline = None
        self._loaded_grace = False

    def save(self, config):
        validate(config)
        atomic_json(self.directory / 'config.json', config)
        self.config = copy.deepcopy(config)

    def save_state(self):
        atomic_json(self.directory / 'state.json', self.state)

    def disable(self):
        """Explicit tray exit stops the schedule but retains the plan and quota."""
        if self.config['enabled']:
            candidate = copy.deepcopy(self.config)
            candidate['enabled'] = False
            self.save(candidate)

    def status(self):
        now = self.now()
        window = window_for(self.config, now)
        if not window:
            self._grace_deadline = None
            self._loaded_grace = False
            return {'blocked': False, 'protected': False, 'grace_seconds': 0, 'used': 0, 'end': None, 'window': None}
        start, end = window
        key = start.isoformat()
        if self.state.get('window') != key:
            self.state = {'window': key, 'used': 0, 'grace_until': 0, 'failures': 0, 'retry_after': 0}
            self._grace_deadline = None
            self._loaded_grace = False
            self.save_state()
        remaining = max(0, min(self.state.get('grace_until', 0) - now.timestamp(), (end - now).total_seconds()))
        if not self._loaded_grace:
            self._grace_deadline = self.monotonic() + remaining
            self._loaded_grace = True
        remaining = max(0, min(remaining, self._grace_deadline - self.monotonic()))
        if remaining <= 0 and self.state.get('grace_until', 0):
            self.state['grace_until'] = 0
            self.save_state()
        return {'blocked': remaining <= 0, 'protected': True, 'grace_seconds': int(remaining),
                'used': self.state.get('used', 0), 'end': end, 'window': key}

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

    def emergency(self, value):
        status = self.status()
        if not status['blocked']:
            raise ValueError('当前没有需要解除的限制。')
        if status['used'] >= self.config['max_emergencies']:
            raise ValueError('本次夜间时段的应急次数已用完；如需停用，请使用管理入口验证口令。')
        if not self.authenticate(value):
            raise ValueError('口令不正确或尝试过于频繁。')
        now = self.now()
        duration = min(self.config['emergency_minutes'] * 60, (status['end'] - now).total_seconds())
        self.state.update(used=status['used'] + 1, grace_until=now.timestamp() + duration)
        self._grace_deadline = self.monotonic() + duration
        self._loaded_grace = True
        self.save_state()
        return duration
