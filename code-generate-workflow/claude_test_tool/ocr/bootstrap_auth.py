#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
SKILLS_ROOT = Path(__file__).resolve().parents[2]
AGENT_ROOT = SKILLS_ROOT.parent
DEFAULT_LOCAL_ENV = SKILL_ROOT / 'env' / 'local.env'
DEFAULT_CREDENTIALS = SKILL_ROOT / 'auth' / 'login_credentials.json'
DEFAULT_AUTH_PATH = SKILL_ROOT / 'artifacts' / 'auth' / 'jd_yxka_outbound_seat_state.json'
DEFAULT_TARGET = 'skills/callcenter-runtime/scripts/jd_login_bootstrap.py'


def ensure_flag(argv, flag, value):
    if flag in argv:
        return argv
    return [*argv, flag, str(value)]


def load_local_env(path):
    if not path.exists():
        return
    for raw_line in path.read_text(encoding='utf-8').splitlines():
        line = raw_line.strip()
        if not line or line.startswith('#'):
            continue
        normalized = line[7:].strip() if line.startswith('export ') else line
        if '=' not in normalized:
            continue
        key, value = normalized.split('=', 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if not key or os.getenv(key):
            continue
        os.environ[key] = value


def resolve_target_path(raw_target):
    candidate = Path(raw_target)
    if candidate.is_absolute():
        return candidate
    if raw_target.startswith('skills/'):
        return AGENT_ROOT / raw_target
    return SKILL_ROOT / raw_target


def apply_env_aliases():
    username = os.getenv('JD_YXKA_OUTBOUND_SEAT_USERNAME', '').strip()
    password = os.getenv('JD_YXKA_OUTBOUND_SEAT_PASSWORD', '').strip()

    if username:
        os.environ.setdefault('JD_CALLCENTER_USERNAME', username)
        os.environ.setdefault('OUTBOUND_LOGIN_USERNAME', username)
    if password:
        os.environ.setdefault('JD_CALLCENTER_PASSWORD', password)
        os.environ.setdefault('OUTBOUND_LOGIN_PASSWORD', password)


load_local_env(DEFAULT_LOCAL_ENV)
apply_env_aliases()
os.environ.setdefault('CALLCENTER_INSTANCE_ROOT', str(SKILL_ROOT))

target = os.getenv('CALLCENTER_BOOTSTRAP_TARGET', '').strip() or DEFAULT_TARGET
target_path = resolve_target_path(target)
if not target_path.exists():
    raise SystemExit(f'bootstrap target not found: {target_path}')

argv = sys.argv[1:]
argv = ensure_flag(argv, '--credentials', DEFAULT_CREDENTIALS)
argv = ensure_flag(argv, '--auth-path', DEFAULT_AUTH_PATH)

os.execv(sys.executable, [sys.executable, str(target_path), *argv])
