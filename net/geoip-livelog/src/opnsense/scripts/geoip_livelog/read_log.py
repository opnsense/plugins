#!/usr/local/bin/python3

"""
    Copyright (c) 2017-2019 Ad Schellevis <ad@opnsense.org>
    Copyright (c) 2026 d4rkd3n1337 <d4rkd3n1337@ydk.army>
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

    --------------------------------------------------------------------------------------
    Firewall live log reader with GeoIP enrichment.

    The core OPNsense read_log.py script remains responsible for parsing
    filterlog records and resolving rule labels.  This wrapper adds the
    src_geoip/dst_geoip fields using the index built from the firewall alias
    GeoIP databases in /usr/local/share/GeoIP/alias.
"""
import argparse
import glob
import importlib.util
import json
import os
import subprocess
import sys
import syslog

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

from geoip_index import GeoIPLookup  # noqa: E402

CORE_SCRIPT = os.environ.get(
    'GEOIP_LIVELOG_CORE_SCRIPT',
    '/usr/local/opnsense/scripts/filter/read_log.py'
)
CORE_LOG_DIR = os.environ.get('GEOIP_LIVELOG_LOG_DIR', '/var/log/filter')
CORE_LEGACY_LOG = os.environ.get('GEOIP_LIVELOG_LEGACY_LOG', '/var/log/filter.log')


def _log(priority, message):
    try:
        syslog.syslog(priority, 'geoip_livelog: %s' % message)
    except Exception:
        pass


def _load_core_module():
    """Import the core reader so we can reuse its parser in this process."""
    if not os.path.isfile(CORE_SCRIPT):
        return None
    try:
        spec = importlib.util.spec_from_file_location('core_filter_read_log', CORE_SCRIPT)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for required in ('fetch_rule_details', 'parse_record', 'reverse_log_reader'):
            if not hasattr(module, required):
                return None
        return module
    except Exception:
        return None


def _read_with_core_module(module, limit, digest):
    try:
        running_conf_descr = module.fetch_rule_details()
    except Exception:
        # /tmp/rules.debug may be unavailable, rule labels are optional.
        running_conf_descr = {}
    result = []
    filter_logs = []
    if os.path.isdir(CORE_LOG_DIR):
        filter_logs = list(sorted(glob.glob(os.path.join(CORE_LOG_DIR, 'filter_*.log')), reverse=True))
    if os.path.isfile(CORE_LEGACY_LOG):
        filter_logs.append(CORE_LEGACY_LOG)

    for filename in filter_logs:
        do_exit = False
        for record in module.reverse_log_reader(filename):
            if record['line'].find('filterlog') > -1:
                rule = module.parse_record(record, running_conf_descr)
                if rule is None:
                    continue
                result.append(rule)
                if limit != 0 and len(result) >= limit:
                    do_exit = True
                elif digest.strip() != '' and digest == rule['__digest__']:
                    do_exit = True
                if do_exit:
                    break
        if do_exit:
            break
    return result


def _read_with_core_subprocess(limit, digest):
    completed = subprocess.run(
        [sys.executable, CORE_SCRIPT, '--limit', str(limit), '--digest', digest],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            'core read_log.py failed (%s): %s' % (completed.returncode, completed.stderr.strip())
        )
    data = json.loads(completed.stdout or '[]')
    return data if isinstance(data, list) else []


def read_records(limit, digest):
    digest = (digest or '').strip()
    core_module = _load_core_module()
    if core_module is not None:
        try:
            return _read_with_core_module(core_module, limit, digest)
        except Exception as exc:
            _log(syslog.LOG_WARNING, 'core module reader failed, trying subprocess: %s' % exc)
    return _read_with_core_subprocess(limit, digest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--limit', help='limit results', type=int, default=5)
    parser.add_argument('--digest', help='row digest', default='')
    args = parser.parse_args()

    try:
        records = read_records(args.limit, args.digest)
    except Exception as exc:
        _log(syslog.LOG_ERR, 'failed to read firewall log: %s' % exc)
        records = []

    try:
        lookup = GeoIPLookup()
        try:
            lookup.ensure()
        except Exception as exc:
            _log(syslog.LOG_WARNING, 'failed to build GeoIP index: %s' % exc)
        records = lookup.enrich(records)
    except Exception as exc:
        _log(syslog.LOG_WARNING, 'failed to enrich log records: %s' % exc)

    print(json.dumps(records))


if __name__ == '__main__':
    main()
