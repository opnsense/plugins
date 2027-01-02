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
import fcntl
import glob
import time
import os
import subprocess
import ipaddress
import sqlite3
from lib.api import QFeedsConfig


def is_ip_address(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


class PFLogCrawler:
    def __init__(self, target_dir:str, table_names:list=[]):
        self._table_names = table_names
        self._rule_ids = set()
        self._ioc_codes = {}
        self._collect_rule_ids()
        self._target_dir = target_dir
        self._connection = sqlite3.connect("%s/qfeeds_stats.db" % self._target_dir)
        self._connection.row_factory = sqlite3.Row

    def _collect_rule_ids(self):
        self._rule_ids = set()
        sp = subprocess.run(['/sbin/pfctl', '-sr'], capture_output=True, text=True)
        for line in sp.stdout.split("\n"):
            for table in self._table_names:
                if line.find("<%s>" % table) > 0:
                    self._rule_ids.add(line.split()[-1].strip('"'))
                    if 'label "' in line:
                        quote_start = line.find('"', line.find('label "'))
                        quote_end = line.find('"', quote_start + 1)
                        if quote_end > quote_start:
                            self._rule_ids.add(line[quote_start + 1:quote_end])

    @staticmethod
    def _parse_log_line(line):
        # quick scan for datetime, interface, direction, source, dest, source_port, dest_port
        parts = line.split()
        fw_line = parts[-1].split(',') # strip syslog
        if len(fw_line) < 7:
            return []
        ip_addresses = [x for x in fw_line if is_ip_address(x)]
        # Find destination IP position to get ports from next fields (only if numeric)
        dest_idx = fw_line.index(ip_addresses[1]) if len(ip_addresses) > 1 else len(fw_line)
        source_port = fw_line[dest_idx + 1] if dest_idx + 1 < len(fw_line) and fw_line[dest_idx + 1].isdigit() else None
        dest_port = fw_line[dest_idx + 2] if dest_idx + 2 < len(fw_line) and fw_line[dest_idx + 2].isdigit() else None

        return {
            'received_at': parts[1],
            'rid': fw_line[3],
            'interface': fw_line[4],
            'action': fw_line[6],
            'direction': fw_line[7],
            'ipversion': int(fw_line[8]) if fw_line[8].isdigit() else None,
            'protoname': fw_line[dest_idx-3] if fw_line[8] == '4' else fw_line[dest_idx-4],
            'src_ip': ip_addresses[0],
            'src_port': source_port,
            'dst_ip': ip_addresses[1],
            'dst_port': dest_port
        }

    def update(self, cleanup=False):
        # prevent duplicated log runners
        try:
            lck = open('%s/log-collector.lck' % self._target_dir, 'a')
            fcntl.flock(lck, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except IOError:
            return

        init_scriptfilename = '%s/../sql/setup-log.sql' % os.path.dirname(os.path.abspath(__file__))
        self._connection.executescript(open(init_scriptfilename, 'r').read())
        # hook qfeeds.db as metadata source
        self._connection.execute("attach database ? as meta", ("%s/qfeeds.db" % self._target_dir,))
        event_id = (self._connection.execute('select coalesce(max(id), 0) from events').fetchone() or [0])[0]

        records_processed = 0
        for filename in sorted(glob.glob("/var/log/filter/filter_*.log"), reverse=True):
            row = self._connection.execute('select ftell from filenames where fname = :1', [filename]).fetchone() or [0]
            with open(filename) as f_in:
                f_in.seek(row[0])
                for line in f_in:
                    for rule_id in self._rule_ids:
                        if rule_id in line:
                            self._connection.execute("""
                                insert into events(
                                    received_at,
                                    rid,
                                    interface,
                                    action,
                                    direction,
                                    ipversion,
                                    protoname,
                                    src_ip,
                                    src_port,
                                    dst_ip,
                                    dst_port
                                )
                                values(
                                    unixepoch(:received_at),
                                    :rid,
                                    :interface,
                                    :action,
                                    :direction,
                                    :ipversion,
                                    :protoname,
                                    :src_ip,
                                    :src_port,
                                    :dst_ip,
                                    :dst_port
                                )
                                """,
                                self._parse_log_line(line)
                            )
                            records_processed += 1
                self._connection.execute("""
                    insert into filenames(fname, ftell, updated_at)
                    values (:1, :2, :3)
                    on conflict(fname) do update set ftell = excluded.ftell, updated_at = excluded.updated_at""",
                    [filename, f_in.tell(), time.time()]
                )

            if row[0] > 0:
                # cleanup processed files
                self._connection.execute('delete from filenames where updated_at < unixepoch() - 86400;')
                break # bail on latest known file (log files are dated)

        # populate local cache of iocs which we have actually seen and remove non existing records from events_ioc.
        self._connection.execute("""
            insert into events_ioc(id, code)
            select  e.id, m.code
            from meta.v_ioc_meta m
            inner join events e on (e.src_ip = m.ioc or e.dst_ip = m.ioc) and m.kind = 'ip' and e.id > :1;
            """,
            [event_id]
        )
        if cleanup and records_processed > 0:
            # XXX: optimisitc cleanups, when too expensive we could improve scheduling
            self._connection.execute(
                'delete from events where received_at < unixepoch() - (:1 * 86400);',
                [QFeedsConfig().log_history_days()]
            )
            self._connection.execute(
                'delete from events_ioc where not exists (select 1 from events where events_ioc.id = events.id)'
            )

        self._connection.commit()
        return '%d records processed' % records_processed

    def top(self):
        self.update(False)
        cur = self._connection.execute(
            "select * from events where action != 'pass' order by received_at desc limit 1000"
        )
        return [dict(row) for row in cur.fetchall()]