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

import fcntl
import json
import re
import subprocess
import syslog
import time
from contextlib import contextmanager
from xml.etree import ElementTree

CONFIG = '/conf/config.xml'
CONFIGCTL = '/usr/local/sbin/configctl'
LOCK = '/var/run/opnsense-tailscale.lock'
RC = '/usr/local/etc/rc.d/tailscaled'
TAILSCALE = '/usr/local/bin/tailscale'


class ActionError(Exception):
    """An action result code safe to return to the caller."""


@contextmanager
def operation():
    with open(LOCK, 'a', encoding='utf-8') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ActionError('busy') from None
        yield


def configuration():
    tailscale = ElementTree.parse(CONFIG).find('./OPNsense/tailscale')
    if tailscale is None:
        return ElementTree.Element('tailscale')
    return tailscale


def run(command, timeout):
    return subprocess.run(
        command, timeout=timeout, stdin=subprocess.DEVNULL,
        capture_output=True, text=True,
    )


def require(command, timeout, failure):
    try:
        result = run(command, timeout)
    except subprocess.TimeoutExpired:
        reason = 'edit_timeout' if failure == 'edit_failed' else failure
        raise ActionError(reason) from None
    if result.returncode:
        details = result.stderr.strip().splitlines()
        if details:
            safe = re.sub(
                r'(?i)[a-z][a-z0-9+.-]*://\S+|\btskey-[\w-]+',
                '<redacted>', details[-1],
            )
            syslog.syslog(syslog.LOG_ERR, f'{failure}: {safe[:300]}')
        raise ActionError(failure)
    return result.stdout.strip()


def preference_args(settings):
    def boolean_flag(name, default='0'):
        return 'true' if settings.findtext(name, default) == '1' else 'false'

    options = {
        'accept-dns': boolean_flag('acceptDNS', '1'),
        'accept-routes': boolean_flag('acceptSubnetRoutes'),
        'advertise-exit-node': boolean_flag('advertiseExitNode'),
        'ssh': boolean_flag('enableSSH'),
        'exit-node': settings.findtext('useExitNode', '').strip(),
        'advertise-routes': ','.join(
            subnet.text.strip()
            for subnet in settings.findall('subnets/subnet4/subnet')
            if subnet.text
        ),
    }
    relay_mode = settings.findtext('relayMode') or 'unmanaged'
    if relay_mode == 'disabled':
        # An explicit empty value clears the saved relay listener.
        options['relay-server-port'] = ''
    elif relay_mode == 'enabled':
        # 0 lets Tailscale select an available UDP port.
        port = settings.findtext('relayPort') or '40000'
        if (not port.isascii() or not port.isdecimal()
                or len(port) > 5 or int(port) > 65535):
            raise ActionError('invalid_relay_port')
        options['relay-server-port'] = port
    elif relay_mode != 'unmanaged':
        raise ActionError('invalid_relay_mode')
    return [f'--{flag}={value}' for flag, value in options.items()]


def wait_for_localapi():
    deadline = time.monotonic() + 5
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            result = run(
                [TAILSCALE, 'status', '--json', '--peers=false'],
                min(1, remaining),
            )
            if result.returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(max(0, min(0.25, deadline - time.monotonic())))
    raise ActionError('localapi_unavailable')


def saved_settings():
    settings = configuration().find('settings')
    if settings is None:
        return ElementTree.Element('settings')
    return settings


def apply():
    settings = saved_settings()
    rendered = require(
        [CONFIGCTL, 'template', 'reload', 'OPNsense/Tailscale'],
        15, 'render_failed',
    )
    if rendered != 'OK':
        raise ActionError('render_failed')
    current_settings = ElementTree.tostring(saved_settings())
    if ElementTree.tostring(settings) != current_settings:
        raise ActionError('configuration_changed')
    enabled = run([RC, 'enabled'], 5).returncode == 0
    if enabled != (settings.findtext('enabled') == '1'):
        raise ActionError('enable_mismatch')
    running = run([RC, 'onestatus'], 5).returncode == 0
    if not enabled:
        if running:
            # rc can report failure if the process already removed its tunnel.
            try:
                require([RC, 'onestop'], 20, 'stop_failed')
            except ActionError:
                if run([RC, 'onestatus'], 5).returncode == 0:
                    raise
        return
    args = preference_args(settings)
    if not running:
        require([RC, 'start'], 20, 'start_failed')
        wait_for_localapi()
    require([TAILSCALE, 'set', *args], 10, 'edit_failed')


def main():
    syslog.openlog('opnsense-tailscale')
    try:
        with operation():
            apply()
        result = {'status': 'ok'}
    except ActionError as error:
        result = {'status': 'failed', 'reason': str(error)}
    except (OSError, ElementTree.ParseError,
            subprocess.TimeoutExpired) as error:
        syslog.syslog(
            syslog.LOG_ERR,
            f'Unable to apply Tailscale settings: {type(error).__name__}',
        )
        result = {'status': 'failed', 'reason': 'apply_failed'}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
