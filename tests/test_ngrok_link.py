"""The public ngrok link must refuse strangers, or not stay up at all."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / 'deploy'
DOMAIN = 'example-name.ngrok-free.dev'
GATE = 'Abcdefghij_klmnopq-123456'


def _stub(folder, name, body):
    path = folder / name
    path.write_text('#!/bin/sh\n' + body)
    path.chmod(0o700)


def _render(tmp_path, password=GATE, domain=DOMAIN):
    out = tmp_path / 'out'
    bin_dir = tmp_path / 'bin'
    out.mkdir()
    bin_dir.mkdir()
    _stub(bin_dir, 'ngrok', f'printf "%s\\n" "$*" >> "{out}/calls"\nprintf "%s" "${{NGROK_GATE_PASSWORD:-gone}}" > "{out}/seen"\n')
    script = tmp_path / 'run.sh'
    script.write_text((DEPLOY / 'ngrok/run.sh').read_text().replace('/config/', f'{DEPLOY}/ngrok/').replace('/tmp/', f'{out}/'))
    env = {'PATH': f'{bin_dir}:{os.environ["PATH"]}', 'NGROK_AUTHTOKEN': 'token',
           'NGROK_GATE_PASSWORD': password, 'NGROK_DOMAIN': domain}
    return out, subprocess.run(['sh', str(script)], env=env, capture_output=True, text=True)


def test_gate_password_is_checked_before_the_app_and_never_reaches_it(tmp_path):
    out, result = _render(tmp_path)
    assert result.returncode == 0, result.stderr
    rules = yaml.safe_load((out / 'policy.yml').read_text())['on_http_request']
    types = [[action['type'] for action in rule['actions']] for rule in rules]
    assert types == [['rate-limit'], ['basic-auth', 'remove-headers'], ['deny'], ['rate-limit']]
    assert 'expressions' not in rules[1]
    assert rules[1]['actions'][0]['config']['credentials'] == [f'friend:{GATE}']
    assert rules[1]['actions'][1]['config']['headers'] == ['authorization']
    config = yaml.safe_load((out / 'ngrok.yml').read_text())
    assert config['endpoints'][0]['url'] == f'https://{DOMAIN}'
    assert config['endpoints'][0]['upstream']['url'] == 'http://coach:8787'
    assert config['agent']['inspect_db_size'] == -1
    assert config['agent']['web_addr'] is False and config['agent']['remote_management'] is False
    assert (out / 'seen').read_text() == 'gone'
    assert GATE not in result.stdout + result.stderr + (out / 'calls').read_text()


@pytest.mark.parametrize('password', ['', 'short', 'x' * 101, 'long-enough-but"quoted-password', '${req.url}-aaaaaaaaaaaaaaaaaaaa'])
def test_unsafe_gate_passwords_never_start_ngrok(tmp_path, password):
    out, result = _render(tmp_path, password=password)
    assert result.returncode != 0
    assert not (out / 'calls').exists()


def test_container_is_separate_locked_down_and_has_no_open_ports():
    compose = yaml.safe_load((DEPLOY / 'nas-ngrok.compose.yml').read_text())
    service = compose['services']['ngrok']
    coach = yaml.safe_load((DEPLOY / 'nas-coach.compose.yml').read_text())
    assert compose['name'] != coach['name'] and list(compose['services']) == ['ngrok']
    assert 'ports' not in service and service['read_only'] is True and service['cap_drop'] == ['ALL']
    tracked = subprocess.run(['git', 'grep', '-nE', r'[a-z]+-[a-z]+-[a-z]+\.ngrok-free\.(dev|app)'], cwd=ROOT, capture_output=True, text=True)
    assert tracked.stdout == ''


def _start(tmp_path, stranger, friend, domain=DOMAIN):
    base = tmp_path / 'nas'
    shutil.copytree(DEPLOY / 'ngrok', base / 'ngrok')
    for name in ('nas-ngrok.compose.yml', 'start-ngrok.sh', 'stop-ngrok.sh'):
        shutil.copy2(DEPLOY / name, base / name)
    (base / '.env.app.references').write_text('APP_PASSWORD="op://Vault/Item/APP_PASSWORD"\n')
    (base / '.secrets').mkdir()
    (base / '.secrets/onepassword-token').write_text('service-token')
    (base / 'bin').mkdir()
    _stub(base / 'bin', 'op', f'while [ "$1" != -- ]; do shift; done; shift\nNGROK_AUTHTOKEN=token NGROK_GATE_PASSWORD={GATE} exec "$@"\n')
    stubs = tmp_path / 'stubs'
    stubs.mkdir()
    calls = tmp_path / 'calls'
    _stub(stubs, 'docker', f'echo "docker $*" >> "{calls}"\n[ -z "${{OP_SERVICE_ACCOUNT_TOKEN:-}}" ] || echo LEAK >> "{calls}"\n')
    _stub(stubs, 'sleep', 'exit 0\n')
    _stub(stubs, 'curl', f'echo "curl $*" >> "{calls}"\ncase " $* " in *" -K - "*) grep -q "friend:{GATE}" && printf {friend} ;; *) printf {stranger} ;; esac\n')
    env = {'PATH': f'{stubs}:{os.environ["PATH"]}'}
    result = subprocess.run(['sh', str(base / 'start-ngrok.sh'), domain], env=env, capture_output=True, text=True)
    return base, result, calls.read_text() if calls.exists() else ''


def test_link_stays_up_only_when_strangers_are_refused_and_the_gate_works(tmp_path):
    base, result, calls = _start(tmp_path, 401, 200)
    assert result.returncode == 0, result.stderr
    assert f'LIVE: https://{DOMAIN}' in result.stdout
    assert ' down' not in calls and 'LEAK' not in calls
    assert GATE not in calls + result.stdout + result.stderr
    references = base / '.env.ngrok.references'
    assert references.read_text().splitlines() == [
        'NGROK_AUTHTOKEN="op://Vault/Item/NGROK_AUTHTOKEN"', 'NGROK_GATE_PASSWORD="op://Vault/Item/NGROK_GATE_PASSWORD"']
    assert references.stat().st_mode & 0o077 == 0


@pytest.mark.parametrize('stranger,friend', [(200, 200), (404, 200), (401, 401), (401, 502)])
def test_link_is_taken_down_when_a_check_fails(tmp_path, stranger, friend):
    _, result, calls = _start(tmp_path, stranger, friend)
    assert result.returncode != 0
    assert 'LIVE' not in result.stdout
    assert calls.strip().endswith('down')


@pytest.mark.parametrize('domain', ['https://a.ngrok-free.dev', 'a.dev/path', 'a b', '-x'])
def test_bad_domain_changes_nothing(tmp_path, domain):
    base, result, calls = _start(tmp_path, 401, 200, domain)
    assert result.returncode != 0 and calls == ''
    assert not (base / '.env.ngrok.references').exists()
