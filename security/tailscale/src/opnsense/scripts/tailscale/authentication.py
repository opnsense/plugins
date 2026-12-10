#!/usr/local/bin/python3

import http.client
import json
import socket
import sys
import syslog
import time
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from apply import ActionError, configuration, operation

SOCKET = Path('/var/run/tailscale/tailscaled.sock')
DEFAULT_CONTROL = 'https://controlplane.tailscale.com'


def identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_ctime_ns


class LocalAPI(http.client.HTTPConnection):
    def __init__(self, path, generation, timeout):
        super().__init__('local-tailscaled.sock', timeout=timeout)
        self.path = path
        self.generation = generation

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.path))
        if identity(self.path) != self.generation:
            raise ActionError('restarted')


def request(path, generation, method, endpoint, body=None):
    client = LocalAPI(path, generation, 1 if method == 'GET' else 5)
    try:
        client.request(method, '/localapi/v0/' + endpoint,
                       body=None if body is None else json.dumps(body),
                       headers={'Content-Type': 'application/json'})
        response = client.getresponse()
        if response.status == 204:
            return {}
        if response.status != 200:
            # Response bodies can contain keys or pending login URLs.
            raise ActionError('login_rejected' if method != 'GET' else 'login_unavailable')
        decoded = json.load(response)
        if not isinstance(decoded, dict):
            raise ActionError('login_unavailable')
        return decoded
    finally:
        client.close()


def status(path, generation):
    return request(path, generation, 'GET', 'status?peers=false')


def login_result(snapshot, interactive=True):
    state = snapshot.get('BackendState')
    if state == 'Running':
        return {'result': 'running'}
    if state == 'NeedsMachineAuth':
        return {'result': 'needs_approval'}
    if state == 'Stopped':
        raise ActionError('stopped')
    if state == 'NeedsLogin' and interactive:
        value = snapshot.get('AuthURL')
        if isinstance(value, str) and value and not any(char.isspace() for char in value):
            parts = urlsplit(value)
            if parts.scheme == 'https' and parts.hostname and not parts.username and not parts.password:
                return {'result': 'needs_browser', 'auth_url': value}
            raise ActionError('insecure_login_url')
    return {'result': 'pending'}


def control_url(value):
    value = value.strip().rstrip('/')
    return DEFAULT_CONTROL if value in ('', 'https://login.tailscale.com') else value


def enroll(path, control, key, wait_seconds):
    generation = identity(path)
    snapshot = status(path, generation)
    if snapshot.get('BackendState') != 'NeedsLogin':
        return login_result(snapshot)
    prefs = request(path, generation, 'GET', 'prefs')
    change_control = control != control_url(prefs.get('ControlURL', ''))
    saved = prefs.get('Config') or {}
    has_identity = (snapshot.get('HaveNodeKey') or saved.get('NodeID') or
                    (saved.get('UserProfile') or {}).get('LoginName'))
    if change_control and (has_identity or prefs.get('WantRunning')):
        raise ActionError('different_control')
    snapshot = status(path, generation)
    if snapshot.get('BackendState') != 'NeedsLogin':
        return login_result(snapshot)

    # Do not send UpdatePrefs: enrollment must not replace unrelated preferences.
    try:
        if change_control:
            request(path, generation, 'PATCH', 'prefs', {'ControlURL': control, 'ControlURLSet': True})
        # A previous attempt may have saved the new URL without rebuilding
        # the control client. Refresh it on fresh custom-server retries too.
        if key or change_control or (not has_identity and control != DEFAULT_CONTROL):
            request(path, generation, 'POST', 'start', {'AuthKey': key})
        want_running = prefs.get('WantRunning')
        if key and not want_running:
            request(path, generation, 'PATCH', 'prefs', {'WantRunning': True, 'WantRunningSet': True})
        if not key or want_running or has_identity:
            request(path, generation, 'POST', 'login-interactive')
    except (OSError, http.client.HTTPException):
        # A write with no reply may already have taken effect. Don't replay it.
        try:
            result = login_result(status(path, generation), interactive=not key)
            if result['result'] != 'pending':
                return result
        except (OSError, http.client.HTTPException, ValueError):
            pass
        raise ActionError('login_unknown') from None

    deadline = time.monotonic() + wait_seconds
    while True:
        result = login_result(status(path, generation), interactive=not key)
        if result['result'] != 'pending' or time.monotonic() >= deadline:
            return result
        time.sleep(0.25)


def login():
    config = configuration()
    if config.findtext('settings/enabled') != '1':
        raise ActionError('enable_first')
    value = config.findtext('settings/loginTimeout', '').strip()
    wait_seconds = min(int(value), 30) if value.isascii() and value.isdecimal() and len(value) < 9 else 10
    return enroll(SOCKET, control_url(config.findtext('authentication/loginServer', '')),
                  config.findtext('authentication/preAuthKey', '').strip(), wait_seconds or 10)


def main(action):
    syslog.openlog('opnsense-tailscale')
    try:
        if action == 'login':
            with operation():
                result = login()
        else:
            result = login_result(status(SOCKET, identity(SOCKET)))
    except ActionError as error:
        result = {'reason': str(error)}
    except (OSError, http.client.HTTPException, ValueError, ElementTree.ParseError) as error:
        syslog.syslog(syslog.LOG_ERR, f'Unable to check Tailscale authentication: {type(error).__name__}')
        result = {'reason': 'login_unavailable'}
    print(json.dumps(result))


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in ('login', 'auth-status'):
        sys.exit(2)
    main(sys.argv[1])
