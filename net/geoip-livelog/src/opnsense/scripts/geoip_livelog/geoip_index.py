#!/usr/local/bin/python3

"""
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
    GeoIP live log index.

    Reads the country address lists managed by the firewall alias GeoIP
    subsystem (/usr/local/share/GeoIP/alias/<CC>-IPv4 and <CC>-IPv6) and
    builds two compact, sorted, memory-mappable lookup tables:

        v4 record: uint32 start, uint32 end, 2 byte country code (10 bytes)
        v6 record: 16 byte start, 16 byte end, 2 byte country code (34 bytes)

    The tables are rebuilt lazily whenever the source files change.  Lookups
    use a binary search directly on the mmap'ed file, so the index can be used
    from short-lived configd action processes without loading it into memory.
"""

import fcntl
import hashlib
import heapq
import ipaddress
import json
import mmap
import os
import re
import socket
import struct
import syslog
import tempfile
import time

DEFAULT_ALIAS_DIR = '/usr/local/share/GeoIP/alias'
DEFAULT_INDEX_DIR = '/var/db/geoip_livelog'
DEFAULT_COUNTRIES_FILE = '/usr/local/opnsense/contrib/iana/tzdata-iso3166.tab'

FILE_RE = re.compile(r'^([A-Z0-9]{2})-(IPv4|IPv6)$')
REC_V4 = struct.Struct('<II2s')
REC_V6 = struct.Struct('<16s16s2s')
REC_V4_SIZE = REC_V4.size
REC_V6_SIZE = REC_V6.size


def _log(priority, message):
    try:
        syslog.syslog(priority, 'geoip_livelog: %s' % message)
    except Exception:
        pass


def scan_alias_files(alias_dir):
    """Return a stable, sorted description of the GeoIP alias source files."""
    result = []
    try:
        entries = list(os.scandir(alias_dir))
    except OSError:
        return result

    for entry in entries:
        match = FILE_RE.match(entry.name)
        if not match:
            continue
        try:
            if not entry.is_file():
                continue
            stat = entry.stat()
        except OSError:
            continue
        result.append({
            'name': entry.name,
            'size': stat.st_size,
            'mtime_ns': stat.st_mtime_ns,
            'cc': match.group(1),
            'version': 4 if match.group(2) == 'IPv4' else 6,
        })
    result.sort(key=lambda item: item['name'])
    return result


def files_signature(files):
    digest = hashlib.sha1()
    for item in files:
        digest.update(
            ('%s:%d:%d\n' % (item['name'], item['size'], item['mtime_ns'])).encode('utf-8')
        )
    return digest.hexdigest()


def parse_network(line, version):
    """Parse one CIDR (or plain address) line into an inclusive integer range."""
    line = line.strip()
    if not line or line.startswith('#'):
        return None

    if '/' in line:
        address, prefix_text = line.rsplit('/', 1)
        try:
            prefix = int(prefix_text)
        except ValueError:
            return None
    else:
        address = line
        prefix = 32 if version == 4 else 128

    max_bits = 32 if version == 4 else 128
    if prefix < 0 or prefix > max_bits:
        return None

    family = socket.AF_INET if version == 4 else socket.AF_INET6
    try:
        packed = socket.inet_pton(family, address.strip())
    except OSError:
        return None

    value = int.from_bytes(packed, 'big')
    host_bits = max_bits - prefix
    if host_bits:
        start = (value >> host_bits) << host_bits
        end = start | ((1 << host_bits) - 1)
    else:
        start = end = value
    return start, end


def _merge_ranges(entries):
    """Merge same-country neighbours and resolve cross-country overlaps.

    GeoIP sources should be disjoint, but stale files from a previous dataset
    can overlap.  The index requires sorted, non-overlapping intervals for
    binary search, so on overlap the interval with the later start wins and
    the previous interval is truncated (with any tail pushed back for later
    processing).
    """
    heapq.heapify(entries)
    merged = []
    while entries:
        start, end, cc = heapq.heappop(entries)
        if merged:
            previous = merged[-1]
            if start <= previous[1]:
                previous_cc = previous[2]
                if cc == previous_cc:
                    if end > previous[1]:
                        previous[1] = end
                    continue
                old_end = previous[1]
                if start > previous[0]:
                    previous[1] = start - 1
                else:
                    merged.pop()
                if end < old_end:
                    heapq.heappush(entries, (end + 1, old_end, previous_cc))
                merged.append([start, end, cc])
                continue
            elif start == previous[1] + 1 and cc == previous[2]:
                previous[1] = end
                continue
        merged.append([start, end, cc])
    return merged


def _read_ranges(files, version):
    entries = []
    for item in files:
        if item['version'] != version:
            continue
        cc = item['cc'].encode('ascii')
        path = item['_path']
        try:
            with open(path, 'rt', encoding='ascii', errors='ignore') as handle:
                for line in handle:
                    parsed = parse_network(line, version)
                    if parsed is not None:
                        entries.append((parsed[0], parsed[1], cc))
        except OSError as exc:
            _log(syslog.LOG_WARNING, 'cannot read %s: %s' % (path, exc))

    return _merge_ranges(entries)


def _write_ranges(path, ranges, version):
    directory = os.path.dirname(path)
    fd, tmp_path = tempfile.mkstemp(prefix='.tmp-', dir=directory)
    try:
        with os.fdopen(fd, 'wb') as handle:
            if version == 4:
                for start, end, cc in ranges:
                    handle.write(REC_V4.pack(start, end, cc))
            else:
                for start, end, cc in ranges:
                    handle.write(
                        REC_V6.pack(start.to_bytes(16, 'big'), end.to_bytes(16, 'big'), cc)
                    )
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


class GeoIPLookup:
    """Build, maintain and query the GeoIP alias lookup index."""

    def __init__(self, alias_dir=None, index_dir=None, countries_file=None):
        self.alias_dir = alias_dir or os.environ.get('GEOIP_LIVELOG_ALIAS_DIR') or DEFAULT_ALIAS_DIR
        self.index_dir = index_dir or os.environ.get('GEOIP_LIVELOG_INDEX_DIR') or DEFAULT_INDEX_DIR
        if countries_file is None:
            countries_file = os.environ.get('GEOIP_LIVELOG_COUNTRIES_FILE') or DEFAULT_COUNTRIES_FILE
        self.countries = self._load_countries(countries_file)
        self._meta_path = os.path.join(self.index_dir, 'meta.json')
        self._lock_path = os.path.join(self.index_dir, 'lock')
        self._v4_path = os.path.join(self.index_dir, 'ipv4.bin')
        self._v6_path = os.path.join(self.index_dir, 'ipv6.bin')
        self._maps = None
        self._cache = {}
        self.built = False

    @staticmethod
    def _load_countries(path):
        countries = {'EU': 'Unclassified'}
        try:
            with open(path, 'rt', encoding='utf-8') as handle:
                for line in handle:
                    line = line.strip()
                    if len(line) > 3 and not line.startswith('#'):
                        code = line[:2].upper()
                        name = line[2:].strip()
                        if len(code) == 2 and code.isalpha() and name:
                            countries[code] = name
        except OSError:
            pass
        return countries

    def _read_meta(self):
        try:
            with open(self._meta_path, 'rt', encoding='utf-8') as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                return data
        except (OSError, ValueError):
            pass
        return None

    def _index_matches(self, meta, signature):
        if not isinstance(meta, dict):
            return False
        return all((
            meta.get('signature') == signature,
            meta.get('alias_dir') == self.alias_dir,
            os.path.isfile(self._v4_path),
            os.path.isfile(self._v6_path),
        ))

    def ensure(self):
        """Build or refresh the index if the source alias files changed."""
        files = scan_alias_files(self.alias_dir)
        signature = files_signature(files)
        meta = self._read_meta()
        if self._index_matches(meta, signature):
            self._maps = None
            self._cache = {}
            self.built = False
            return False

        os.makedirs(self.index_dir, exist_ok=True)
        with open(self._lock_path, 'a+') as lock_handle:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)

            # Another request may have rebuilt the index while we waited.
            files = scan_alias_files(self.alias_dir)
            signature = files_signature(files)
            meta = self._read_meta()
            if self._index_matches(meta, signature):
                self._maps = None
                self._cache = {}
                self.built = False
                return False

            started = time.monotonic()
            for item in files:
                item['_path'] = os.path.join(self.alias_dir, item['name'])
            ranges_v4 = _read_ranges(files, 4)
            ranges_v6 = _read_ranges(files, 6)
            _write_ranges(self._v4_path, ranges_v4, 4)
            _write_ranges(self._v6_path, ranges_v6, 6)

            meta = {
                'alias_dir': self.alias_dir,
                'signature': signature,
                'built_at': int(time.time()),
                'build_seconds': round(time.monotonic() - started, 3),
                'files': [
                    {
                        'name': item['name'],
                        'size': item['size'],
                        'mtime_ns': item['mtime_ns'],
                    }
                    for item in files
                ],
                'records': {
                    'ipv4': len(ranges_v4),
                    'ipv6': len(ranges_v6),
                },
            }
            tmp_meta = self._meta_path + '.tmp'
            with open(tmp_meta, 'wt', encoding='utf-8') as handle:
                json.dump(meta, handle, indent=2, sort_keys=True)
                handle.write('\n')
            os.replace(tmp_meta, self._meta_path)

            _log(
                syslog.LOG_NOTICE,
                'index built from %d files in %.2fs (%d IPv4, %d IPv6 ranges)' % (
                    len(files), meta['build_seconds'], len(ranges_v4), len(ranges_v6)
                ),
            )
            self._maps = None
            self._cache = {}
            self.built = True
            return True

    @staticmethod
    def _open_table(path, record_size):
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return None, 0
        fd = os.open(path, os.O_RDONLY)
        try:
            mapping = mmap.mmap(fd, 0, access=mmap.ACCESS_READ)
        finally:
            os.close(fd)
        return mapping, len(mapping) // record_size

    def _load_maps(self):
        if self._maps is None:
            self._maps = {
                4: (*self._open_table(self._v4_path, REC_V4_SIZE), REC_V4),
                6: (*self._open_table(self._v6_path, REC_V6_SIZE), REC_V6),
            }
        return self._maps

    def lookup(self, address):
        """Return the ISO 3166 alpha-2 country code for an address, or ''."""
        if not address:
            return ''
        if address in self._cache:
            return self._cache[address]

        result = ''
        try:
            ip = ipaddress.ip_address(str(address).strip())
        except ValueError:
            ip = None

        if ip is not None:
            maps = self._load_maps()
            if ip.version == 4:
                result = self._lookup_v4(ip, maps)
            else:
                result = self._lookup_v6(ip, maps)
                if not result and ip.ipv4_mapped is not None:
                    result = self._lookup_v4(ip.ipv4_mapped, maps)

        if len(self._cache) >= 65536:
            self._cache.clear()
        self._cache[address] = result
        return result

    def _lookup_v4(self, ip, maps):
        mapping, count, unpacker = maps[4]
        if mapping is None or count == 0:
            return ''
        target = int(ip)
        low, high = 0, count
        while low < high:
            mid = (low + high) // 2
            start = unpacker.unpack_from(mapping, mid * REC_V4_SIZE)[0]
            if start <= target:
                low = mid + 1
            else:
                high = mid
        if low == 0:
            return ''
        _, end, cc = unpacker.unpack_from(mapping, (low - 1) * REC_V4_SIZE)
        if target <= end:
            return cc.decode('ascii', errors='ignore')
        return ''

    def _lookup_v6(self, ip, maps):
        mapping, count, unpacker = maps[6]
        if mapping is None or count == 0:
            return ''
        target = ip.packed
        low, high = 0, count
        while low < high:
            mid = (low + high) // 2
            start = unpacker.unpack_from(mapping, mid * REC_V6_SIZE)[0]
            if start <= target:
                low = mid + 1
            else:
                high = mid
        if low == 0:
            return ''
        _, end, cc = unpacker.unpack_from(mapping, (low - 1) * REC_V6_SIZE)
        if target <= end:
            return cc.decode('ascii', errors='ignore')
        return ''

    def country_name(self, code):
        if not code:
            return ''
        return self.countries.get(code.upper(), '')

    def enrich(self, records):
        """Add src_geoip/dst_geoip and name fields to parsed filter log rows."""
        for record in records:
            src_code = self.lookup(record.get('src', ''))
            dst_code = self.lookup(record.get('dst', ''))
            record['src_geoip'] = src_code
            record['dst_geoip'] = dst_code
            record['src_geoip_name'] = self.country_name(src_code)
            record['dst_geoip_name'] = self.country_name(dst_code)
        return records
