#!/usr/local/bin/python3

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
    return tailscale if tailscale is not None else ElementTree.Element('tailscale')


def run(command, timeout):
    return subprocess.run(command, timeout=timeout, stdin=subprocess.DEVNULL, capture_output=True, text=True)


def require(command, timeout, failure):
    try:
        result = run(command, timeout)
    except subprocess.TimeoutExpired:
        raise ActionError('edit_timeout' if failure == 'edit_failed' else failure) from None
    if result.returncode:
        details = result.stderr.strip().splitlines()
        if details:
            safe = re.sub(r'(?i)[a-z][a-z0-9+.-]*://\S+|\btskey-[\w-]+', '<redacted>', details[-1])
            syslog.syslog(syslog.LOG_ERR, f'{failure}: {safe[:300]}')
        raise ActionError(failure)
    return result.stdout.strip()


def preference_args(settings):
    options = {
        'accept-dns': 'true' if settings.findtext('acceptDNS', '1') == '1' else 'false',
        'accept-routes': 'true' if settings.findtext('acceptSubnetRoutes') == '1' else 'false',
        'advertise-exit-node': 'true' if settings.findtext('advertiseExitNode') == '1' else 'false',
        'ssh': 'true' if settings.findtext('enableSSH') == '1' else 'false',
        'exit-node': settings.findtext('useExitNode', '').strip(),
        'advertise-routes': ','.join(
            subnet.text.strip() for subnet in settings.findall('subnets/subnet4/subnet') if subnet.text
        ),
    }
    relay = settings.findtext('relayMode') or 'unmanaged'
    if relay == 'disabled':
        options['relay-server-port'] = ''
    elif relay == 'enabled':
        port = settings.findtext('relayPort') or '40000'
        if not port.isascii() or not port.isdecimal() or len(port) > 5 or int(port) > 65535:
            raise ActionError('invalid_relay_port')
        options['relay-server-port'] = port
    elif relay != 'unmanaged':
        raise ActionError('invalid_relay_mode')
    return [f'--{flag}={value}' for flag, value in options.items()]


def wait_for_localapi():
    deadline = time.monotonic() + 5
    while (remaining := deadline - time.monotonic()) > 0:
        try:
            result = run([TAILSCALE, 'status', '--json', '--peers=false'], min(1, remaining))
            if result.returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(max(0, min(0.25, deadline - time.monotonic())))
    raise ActionError('localapi_unavailable')


def saved_settings():
    settings = configuration().find('settings')
    return settings if settings is not None else ElementTree.Element('settings')


def apply():
    settings = saved_settings()
    rendered = require([CONFIGCTL, 'template', 'reload', 'OPNsense/Tailscale'], 15, 'render_failed')
    if rendered != 'OK':
        raise ActionError('render_failed')
    if ElementTree.tostring(settings) != ElementTree.tostring(saved_settings()):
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
    except (OSError, ElementTree.ParseError, subprocess.TimeoutExpired) as error:
        syslog.syslog(syslog.LOG_ERR, f'Unable to apply Tailscale settings: {type(error).__name__}')
        result = {'status': 'failed', 'reason': 'apply_failed'}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
