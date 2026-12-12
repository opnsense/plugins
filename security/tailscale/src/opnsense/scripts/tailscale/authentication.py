#!/usr/local/bin/python3

"""
Copyright (C) 2026 Aaron Blair
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright
   notice, this list of conditions and the following disclaimer in the
   documentation and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
"""

import http.client
import json
import socket
import sys
import syslog
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from xml.etree import ElementTree

from apply import ActionError, configuration, operation

SOCKET = Path('/var/run/tailscale/tailscaled.sock')
LOGIN_ATTEMPT = Path('/var/run/opnsense-tailscale-login')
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


class WriteUnconfirmed(OSError):
    """A LocalAPI write may have reached the daemon."""


def request(path, generation, method, endpoint, body=None):
    client = LocalAPI(path, generation, 1 if method == 'GET' else 5)
    try:
        client.connect()
        try:
            client.request(
                method, '/localapi/v0/' + endpoint,
                body=None if body is None else json.dumps(body),
                headers={'Content-Type': 'application/json'},
            )
            response = client.getresponse()
        except (OSError, http.client.HTTPException):
            if method != 'GET':
                raise WriteUnconfirmed from None
            raise
        if response.status == 204:
            return {}
        if response.status != 200:
            # Response bodies can contain keys or pending login URLs.
            if method == 'GET':
                raise ActionError('login_unavailable')
            raise ActionError('login_rejected')
        # A successful write is confirmed by the status; callers only use
        # response bodies for reads.
        if method != 'GET':
            return {}
        decoded = json.load(response)
        if not isinstance(decoded, dict):
            raise ActionError('login_unavailable')
        return decoded
    finally:
        client.close()


def status(path, generation):
    return request(path, generation, 'GET', 'status?peers=false')


def safe_browser_url(value):
    if not isinstance(value, str) or any(char.isspace() for char in value):
        return False
    try:
        parts = urlsplit(value)
    except ValueError:
        return False
    return (parts.scheme == 'https' and bool(parts.hostname)
            and parts.username is None and parts.password is None)


def login_result(snapshot, *, interactive=True, started=False):
    state = snapshot.get('BackendState')
    if state == 'Running':
        return {'result': 'running'}
    if state == 'NeedsMachineAuth':
        return {'result': 'needs_approval'}
    if state == 'Stopped':
        raise ActionError('stopped')
    if state == 'NeedsLogin':
        value = snapshot.get('AuthURL')
        if interactive and value:
            if not safe_browser_url(value):
                raise ActionError('insecure_login_url')
            return {'result': 'needs_browser', 'auth_url': value}
        if not started:
            return {'result': 'not_started'}
    return {'result': 'pending'} if started else {'reason': 'not_ready'}


def control_url(value):
    value = value.strip().rstrip('/')
    if value in ('', 'https://login.tailscale.com'):
        return DEFAULT_CONTROL
    return value


def enrolled(snapshot, prefs):
    saved = prefs.get('Config') or {}
    return (snapshot.get('HaveNodeKey') or saved.get('NodeID')
            or (saved.get('UserProfile') or {}).get('LoginName'))


def login_scope(generation, control, snapshot, prefs):
    saved = prefs.get('Config') or {}
    return [list(generation), control, bool(snapshot.get('HaveNodeKey')),
            saved.get('NodeID')]


def remember_login(generation, control, snapshot, prefs):
    # NeedsLogin without an AuthURL also describes an interactive login
    # waiting for control. Record the submission, without credentials.
    with TemporaryDirectory(dir=LOGIN_ATTEMPT.parent) as directory:
        receipt = Path(directory) / 'login'
        receipt.write_text(
            json.dumps(login_scope(generation, control, snapshot, prefs)),
            encoding='utf-8',
        )
        receipt.chmod(0o600)
        receipt.replace(LOGIN_ATTEMPT)


def login_attempt_finished(snapshot):
    state = snapshot.get('BackendState')
    return (state in ('Running', 'NeedsMachineAuth', 'Stopped')
            or (state == 'NeedsLogin' and bool(snapshot.get('AuthURL'))))


def auth_status(path):
    generation = identity(path)
    snapshot = status(path, generation)
    if login_attempt_finished(snapshot) and LOGIN_ATTEMPT.exists():
        # Recheck under the lock before removing a receipt; a newer login
        # could have been submitted since this status read.
        try:
            with operation():
                snapshot = status(path, generation)
                if login_attempt_finished(snapshot):
                    LOGIN_ATTEMPT.unlink(missing_ok=True)
        except ActionError as error:
            if str(error) != 'busy':
                raise
    result = login_result(snapshot)
    if result.get('result') != 'not_started' and result.get('reason') != 'not_ready':
        return result
    try:
        scope = json.loads(LOGIN_ATTEMPT.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return result
    prefs = request(path, generation, 'GET', 'prefs')
    control = control_url(prefs.get('ControlURL', ''))
    if scope == login_scope(generation, control, snapshot, prefs):
        return {'result': 'pending'}
    return result


def submit_login(path, generation, control, key, snapshot, prefs):
    start = ('POST', 'start', {'AuthKey': key})
    if snapshot.get('HaveNodeKey') and not prefs.get('LoggedOut'):
        # Start already attempts login for this profile. Triggering an
        # interactive login as well can invalidate its URL or spend a key twice.
        trigger = start
    else:
        request(path, generation, *start)
        if key and not prefs.get('WantRunning'):
            trigger = ('PATCH', 'prefs', {'WantRunning': True, 'WantRunningSet': True})
        else:
            trigger = ('POST', 'login-interactive')

    submitted = False
    try:
        request(path, generation, *trigger)
        submitted = True
    except WriteUnconfirmed:
        submitted = True
        raise
    finally:
        if submitted:
            remember_login(generation, control, snapshot, prefs)


def enroll(path, control, key, wait_seconds):
    generation = identity(path)
    snapshot = status(path, generation)
    if snapshot.get('BackendState') != 'NeedsLogin':
        if login_attempt_finished(snapshot):
            LOGIN_ATTEMPT.unlink(missing_ok=True)
        return login_result(snapshot)
    prefs = request(path, generation, 'GET', 'prefs')
    change_control = control != control_url(prefs.get('ControlURL', ''))
    snapshot = status(path, generation)
    if change_control and enrolled(snapshot, prefs):
        raise ActionError('different_control')
    if snapshot.get('BackendState') != 'NeedsLogin':
        return login_result(snapshot)

    # Omit UpdatePrefs so enrollment preserves unrelated preferences.
    try:
        if change_control:
            # Cancel any outstanding first login on the old server before
            # editing its URL. It may have enrolled since our first reads.
            LOGIN_ATTEMPT.unlink(missing_ok=True)
            request(path, generation, 'POST', 'start', {})
            prefs = request(path, generation, 'GET', 'prefs')
            snapshot = status(path, generation)
            if enrolled(snapshot, prefs):
                raise ActionError('different_control')
            if snapshot.get('BackendState') != 'NeedsLogin':
                return login_result(snapshot)
            request(path, generation, 'PATCH', 'prefs', {
                'ControlURL': control, 'ControlURLSet': True,
            })
        # Start clears any old URL or key before explicitly retrying. Status
        # checks let the operator retrieve a pending link without restarting it.
        LOGIN_ATTEMPT.unlink(missing_ok=True)
        submit_login(path, generation, control, key, snapshot, prefs)
    except (OSError, http.client.HTTPException):
        # A write with no reply may already have taken effect. Don't replay it.
        try:
            snapshot = status(path, generation)
            if login_attempt_finished(snapshot):
                LOGIN_ATTEMPT.unlink(missing_ok=True)
            result = login_result(snapshot, interactive=not key, started=True)
            if result['result'] != 'pending':
                return result
        except (OSError, http.client.HTTPException, ValueError):
            pass
        raise ActionError('login_unknown') from None

    deadline = time.monotonic() + wait_seconds
    while True:
        snapshot = status(path, generation)
        if login_attempt_finished(snapshot):
            LOGIN_ATTEMPT.unlink(missing_ok=True)
        result = login_result(snapshot, interactive=not key, started=True)
        if result['result'] != 'pending' or time.monotonic() >= deadline:
            return result
        time.sleep(0.25)


def login():
    config = configuration()
    if config.findtext('settings/enabled') != '1':
        raise ActionError('enable_first')
    value = config.findtext('settings/loginTimeout', '').strip()
    wait_seconds = 10
    if value.isascii() and value.isdecimal() and len(value) < 9:
        wait_seconds = min(int(value), 30) or 10
    return enroll(
        SOCKET,
        control_url(config.findtext('authentication/loginServer', '')),
        config.findtext('authentication/preAuthKey', '').strip(),
        wait_seconds,
    )


def main(action):
    syslog.openlog('opnsense-tailscale')
    try:
        if action == 'login':
            with operation():
                result = login()
        else:
            result = auth_status(SOCKET)
    except ActionError as error:
        result = {'reason': str(error)}
    except (OSError, http.client.HTTPException, ValueError,
            ElementTree.ParseError) as error:
        syslog.syslog(
            syslog.LOG_ERR,
            f'Unable to check Tailscale login: {type(error).__name__}',
        )
        result = {'reason': 'login_unavailable'}
    print(json.dumps(result))


if __name__ == '__main__':
    if len(sys.argv) != 2 or sys.argv[1] not in ('login', 'auth-status'):
        sys.exit(2)
    main(sys.argv[1])
