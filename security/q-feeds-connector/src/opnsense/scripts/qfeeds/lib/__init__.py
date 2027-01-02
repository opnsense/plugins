"""
    Copyright (c) 2025-2027 Deciso B.V.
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
import os
import subprocess
import tempfile
import time
import ujson
from datetime import datetime, UTC
from lib.api import Api, QFeedsConfig
from lib.db import DB
from lib.log import PFLogCrawler
from lib.file import LockedFile


class QFeedsActions:
    def __init__(self, target_dir, forced=False):
        self._target_dir = target_dir
        self._forced = forced

    @classmethod
    def list_actions(cls):
        return [
            'fetch_index',
            'fetch',
            'show_index',
            'firewall_load',
            'unbound_load',
            'dnscryptproxy_load',
            'db_update',
            'update',
            'stats',
            'logs_top',
            'get_ip_meta',
            'log_collect'
        ]

    @property
    def index_file(self):
        return "%s/index.json" % self._target_dir

    @property
    def index(self):
        if not os.path.exists(self.index_file) and self._forced:
            # require index file to get feeds
            list(self.fetch_index())
        elif not os.path.exists(self.index_file):
            return {}
        try:
            data = ujson.load(open(self.index_file)) or {}
        except ujson.JSONDecodeError:
            data = {}
        if type(data) is dict:
            for feed in data.get('feeds', []):
                feed_name = os.path.basename(feed['feed_type'])
                feed['local_filename'] = "%s/%s.json" % (self._target_dir, feed_name)
                feed['meta_filename'] = "%s/%s.meta.json" % (self._target_dir, feed_name)
                feed['updated_at_dt'] = datetime.fromisoformat(feed['updated_at']).timestamp()
                feed['next_update_dt'] = datetime.fromisoformat(feed['next_update']).timestamp()
                feed['local_updated'] = datetime.fromtimestamp(
                    self._file_stat(feed['local_filename']), UTC
                ).isoformat().replace("+00:00", "Z")

        return data

    def _file_stat(self, filename):
        if not os.path.exists(filename):
            return 0
        return os.stat(filename).st_mtime

    def fetch_index(self):
        if not os.path.isdir(self._target_dir):
            os.makedirs(self._target_dir)
        with LockedFile(self.index_file) as f:
            payload = Api().licenses()
            f.truncate()
            f.write(ujson.dumps(payload))
            yield 'downloaded index to %s' % f.filename

    def show_index(self):
        yield ujson.dumps(self.index)

    def fetch(self):
        for feed in self.index.get('feeds', []):
            if feed['licensed'] and feed['updated_at_dt'] != self._file_stat(feed['local_filename']):
                entries = 0
                with LockedFile(feed['local_filename']) as f:
                    f.truncate()
                    for block in Api().fetch(feed['feed_type']):
                        f.write("%s" % block)
                    f.seek(0)
                    # we expect a valid json file after processing, collect total number of iocs for logging
                    data = ujson.load(f.handle())
                    data = data if type(data) is dict else {}
                    entries = len(data['iocs']) if data.get('iocs') else 0

                os.utime(feed['local_filename'], (feed['updated_at_dt'], feed['updated_at_dt']))
                yield "downloaded %d entries into %s [%s]" % (entries, feed['local_filename'], feed['updated_at'])
            elif feed['licensed']:
                yield "skipped %s [%s]" % (feed['local_filename'], feed['updated_at'])

    def firewall_load(self):
        fhandles = {}
        conf = QFeedsConfig()
        for feed in self.index.get('feeds', []):
            if feed['licensed'] and os.path.exists(feed['local_filename']) and feed['type'] == 'ip':
                with open(feed['local_filename'], 'r') as f_in:
                    data = ujson.load(f_in)
                    if type(data) is not dict or not data.get('iocs'):
                        continue
                    # XXX: default alias, might be optional when items are defined in "Firewall aliases"
                    table_name = '__qfeeds_%s' % feed['feed_type']
                    fhandles[table_name] = tempfile.TemporaryFile('a+')
                    fhandles[table_name].write("\n".join(data['iocs'].keys()))
                    # construct meta map
                    meta_map = {}
                    for _, meta_items in data.get('meta', {}).items():
                        for meta_name, meta_opts in meta_items.items():
                            if type(meta_opts.get('id')) is int:
                                meta_map[meta_name] = meta_opts.get('id')

                    # flush all configured aliases to temp
                    for table_name, conf_opts in conf.fw_aliases.items():
                        if table_name not in fhandles:
                            fhandles[table_name] = tempfile.TemporaryFile('a+')
                        this_inc = set()
                        this_excl = set()
                        for item in conf_opts['include'].split(','):
                            if item in meta_map:
                                this_inc.add(meta_map[item])
                        for item in conf_opts['exclude'].split(','):
                            if item in meta_map:
                                this_excl.add(meta_map[item])

                        for ioc, ioc_meta in data['iocs'].items():
                            if len(this_inc) > 0 and len(set(ioc_meta.get('m', [])) & this_inc) == 0:
                                continue # include selected
                            if len(set(ioc_meta.get('m', [])) & this_excl) > 0:
                                continue # exclude selected
                            fhandles[table_name].write("%s\n"%ioc)

        # dump all collected aliases
        for table_name, fhandle in fhandles.items():
            fhandle.seek(0)
            sp = subprocess.run(
                ['/sbin/pfctl', '-t', table_name, '-T', 'replace', '-f', '/dev/stdin'],
                input=fhandle.read(),
                capture_output=True,
                text=True
            )

            yield 'load feed %s [%s]' % (table_name, sp.stderr.strip().replace("\n", " "))

    def unbound_load(self):
        bl_conf = '/usr/local/etc/unbound/qfeeds-blocklists.conf'
        bl_configured = os.path.exists(bl_conf) and os.path.getsize(bl_conf) > 20
        bl_stat = '/tmp/qfeeds-unbound-bl.stat'
        if bl_configured or os.path.exists(bl_stat):
            # when de-configuring domain lists, we need to reconfigure unbound on deselect, track an empty file to
            # detect that event (written by the unbound helper).
            if os.path.exists(bl_stat):
                os.remove(bl_stat)

            # when qfeeds-blocklists.conf is ~empty, skip updates
            # Run the rebuild as a configd job; large DNSBLs can exceed configctl's timeout.
            subprocess.run(['/usr/local/sbin/configctl', '-d', 'unbound', 'dnsbl'])
            yield 'scheduled unbound blocklist update'

    def dnscryptproxy_load(self):
        script_path = '/usr/local/opnsense/scripts/dnscryptproxy/blocklists/qfeeds_bl.py'
        dnscrypt_proxy_dir = '/usr/local/etc/dnscrypt-proxy'
        if os.path.exists(script_path) and os.path.isdir(dnscrypt_proxy_dir):
            subprocess.run([script_path], capture_output=True, text=True)
            # Trigger dnscrypt-proxy DNSBL update to merge blacklist-qfeeds.txt
            # Only if DNSCrypt-proxy is installed (directory exists)
            result = subprocess.run(['/usr/local/sbin/configctl', 'dnscryptproxy', 'dnsbl'],
                                  capture_output=True, text=True)
            if result.returncode == 0:
                yield 'update dnscrypt-proxy blocklist'
            else:
                yield 'dnscrypt-proxy not available'
        elif not os.path.isdir(dnscrypt_proxy_dir):
            yield 'dnscrypt-proxy not installed'
        else:
            yield 'dnscrypt-proxy blocklist script not found'

    def db_update(self):
        last_updated = 0
        for feed in self.index.get('feeds', []):
            if feed['licensed']:
                last_updated = max(self._file_stat(feed['local_filename']), last_updated)

        db = DB(self._target_dir, False)
        if int(last_updated) != int(db.last_updated()):
            db.load()
            yield 'database sync executed'
        else:
            yield 'database sync skipped, no new data'

    def update(self):
        update_sleep = 99999
        try:
            index_payload = self.index
        except TypeError:
            # when the index can't be parsed, assume we have none while updating
            index_payload = {}
        do_update = len(index_payload.get('feeds', [])) == 0
        for feed in index_payload.get('feeds', []):
            update_sleep = min(feed['next_update_dt'] - time.time(), update_sleep)
            if feed['licensed'] and update_sleep <= 300: # 5 minute cron interval
                do_update = True
        if do_update:
                if 0 < update_sleep <= 300:
                    time.sleep(update_sleep)
                for action in [
                    'fetch_index', 'fetch', 'db_update', 'firewall_load', 'unbound_load', 'dnscryptproxy_load'
                ]:
                    yield from getattr(self, action)()

    def stats(self):
        result = {'feeds': []}
        for feed in self.index.get('feeds', []):
            if feed['licensed'] and os.path.exists(feed['local_filename']) and feed['type'] == 'ip':
                table_name = '__qfeeds_%s' % feed['feed_type']
                sp = subprocess.Popen(
                    ['/sbin/pfctl', '-t', table_name, '-vT', 'show'],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True
                )
                record = {
                    'name': feed['feed_type'],
                    'total_entries': 0,
                    'packets_blocked': 0,
                    'bytes_blocked': 0,
                    'addresses_blocked': 0
                }
                while (line := sp.stdout.readline()):
                    if line.startswith(' '):
                        record['total_entries'] += 1
                    elif 'Packets:' in line and 'Packets: 0 ' not in line:
                        parts = line.split()
                        if parts[3].isdigit() and parts[5].isdigit() and parts[0].lower().find('block') > 0:
                            record['packets_blocked'] += int(parts[3])
                            record['bytes_blocked'] += int(parts[5])
                            record['addresses_blocked'] += 1

                result['feeds'].append(record)
        result['totals'] = {
            'entries': sum(r['total_entries'] for r in result['feeds']),
            # assumes no overlaps in datafeeds
            'addresses_blocked': sum(r['addresses_blocked'] for r in result['feeds']),
            'packets_blocked': sum(r['packets_blocked'] for r in result['feeds']),
            'bytes_blocked': sum(r['bytes_blocked'] for r in result['feeds']),
        }

        yield  ujson.dumps(result)

    def get_ip_meta(self):
        yield ujson.dumps(DB(self._target_dir).get_ip_meta())

    def _used_log_feeds(self):
        feeds = []
        for table_name in QFeedsConfig().fw_aliases.keys():
            feeds.append(table_name)

        for feed in self.index.get('feeds', []):
            if feed['type'] == 'ip':
                feeds.append('__qfeeds_%s' % feed['feed_type'])
        return feeds

    def log_collect(self):
        yield PFLogCrawler(self._target_dir, self._used_log_feeds()).update()

    def logs_top(self):
        yield ujson.dumps({'rows': PFLogCrawler(self._target_dir, self._used_log_feeds()).top()})
