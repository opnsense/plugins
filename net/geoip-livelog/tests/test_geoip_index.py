import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'src', 'opnsense', 'scripts', 'geoip_livelog'))

from geoip_index import GeoIPLookup, files_signature, parse_network, scan_alias_files  # noqa: E402


class GeoIPIndexTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alias_dir = os.path.join(self.tmp.name, 'alias')
        self.index_dir = os.path.join(self.tmp.name, 'index')
        self.countries_file = os.path.join(self.tmp.name, 'tzdata-iso3166.tab')
        os.makedirs(self.alias_dir)
        with open(self.countries_file, 'w', encoding='utf-8') as handle:
            handle.write('# test country table\nUS\tUnited States\nDE\tGermany\n')

        self._write('US-IPv4', '1.2.3.0/24\n5.6.7.8\n10.0.0.0/25\n10.0.0.128/25\ninvalid\n1.2.3.4/33\n')
        self._write('DE-IPv4', '192.0.2.0/24\n203.0.113.0/24\n')
        self._write('US-IPv6', '2001:db8::/32\n2606:4700::/32\n')
        self._write('DE-IPv6', '2a00:1450::/32\n')
        # Files that should be ignored by the scanner.
        self._write('README.txt', 'not a geoip file\n')
        self._write('us-IPv4', '9.9.9.0/24\n')

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, name, content):
        path = os.path.join(self.alias_dir, name)
        with open(path, 'w', encoding='ascii') as handle:
            handle.write(content)

    def test_parse_network(self):
        self.assertEqual(parse_network('192.0.2.0/24', 4), (3221225984, 3221226239))
        self.assertEqual(parse_network('192.0.2.5', 4), (3221225989, 3221225989))
        self.assertEqual(parse_network('# comment', 4), None)
        self.assertEqual(parse_network('bad', 4), None)
        self.assertEqual(parse_network('192.0.2.0/33', 4), None)
        self.assertEqual(parse_network('2001:db8::/32', 6)[0], int('20010db8000000000000000000000000', 16))

    def test_build_merge_and_lookup(self):
        lookup = GeoIPLookup(alias_dir=self.alias_dir, index_dir=self.index_dir, countries_file=self.countries_file)
        self.assertTrue(lookup.ensure())
        self.assertFalse(lookup.ensure())

        self.assertEqual(lookup.lookup('1.2.3.0'), 'US')
        self.assertEqual(lookup.lookup('1.2.3.255'), 'US')
        self.assertEqual(lookup.lookup('1.2.4.0'), '')
        self.assertEqual(lookup.lookup('5.6.7.8'), 'US')
        self.assertEqual(lookup.lookup('5.6.7.9'), '')
        self.assertEqual(lookup.lookup('10.0.0.1'), 'US')
        self.assertEqual(lookup.lookup('10.0.0.255'), 'US')
        self.assertEqual(lookup.lookup('192.0.2.55'), 'DE')
        self.assertEqual(lookup.lookup('192.0.2.255'), 'DE')
        self.assertEqual(lookup.lookup('203.0.113.1'), 'DE')
        self.assertEqual(lookup.lookup('192.168.1.1'), '')
        self.assertEqual(lookup.lookup('9.9.9.9'), '')
        self.assertEqual(lookup.lookup('not-an-ip'), '')

        self.assertEqual(lookup.lookup('2001:db8::1'), 'US')
        self.assertEqual(lookup.lookup('2001:db8:ffff:ffff:ffff:ffff:ffff:ffff'), 'US')
        self.assertEqual(lookup.lookup('2001:db9::1'), '')
        self.assertEqual(lookup.lookup('2a00:1450::1'), 'DE')
        self.assertEqual(lookup.lookup('::ffff:1.2.3.4'), 'US')

        self.assertEqual(lookup.country_name('US'), 'United States')
        self.assertEqual(lookup.country_name('DE'), 'Germany')
        self.assertEqual(lookup.country_name('EU'), 'Unclassified')
        self.assertEqual(lookup.country_name(''), '')
        self.assertEqual(lookup.country_name('ZZ'), '')

        with open(os.path.join(self.index_dir, 'meta.json'), encoding='utf-8') as handle:
            meta = json.load(handle)
        # US: 1.2.3.0/24, 5.6.7.8, merged 10.0.0.0/24 = 3; DE = 2
        self.assertEqual(meta['records']['ipv4'], 5)
        self.assertEqual(meta['records']['ipv6'], 3)
        self.assertEqual(len(meta['files']), 4)

    def test_rebuild_on_change(self):
        lookup = GeoIPLookup(alias_dir=self.alias_dir, index_dir=self.index_dir, countries_file=self.countries_file)
        lookup.ensure()
        self.assertEqual(lookup.lookup('192.0.2.1'), 'DE')
        self.assertEqual(lookup.lookup('198.51.100.1'), '')

        old_signature = files_signature(scan_alias_files(self.alias_dir))
        self._write('DE-IPv4', '198.51.100.0/24\n203.0.113.0/24\n')
        new_signature = files_signature(scan_alias_files(self.alias_dir))
        self.assertNotEqual(old_signature, new_signature)

        self.assertTrue(lookup.ensure())
        self.assertEqual(lookup.lookup('198.51.100.7'), 'DE')
        self.assertEqual(lookup.lookup('192.0.2.1'), '')

    def test_enrich(self):
        lookup = GeoIPLookup(alias_dir=self.alias_dir, index_dir=self.index_dir, countries_file=self.countries_file)
        lookup.ensure()
        records = [
            {'src': '1.2.3.4', 'dst': '2a00:1450::1'},
            {'src': '192.168.1.1', 'dst': '203.0.113.9'},
            {'src': '', 'dst': 'garbage'},
        ]
        lookup.enrich(records)
        self.assertEqual(records[0]['src_geoip'], 'US')
        self.assertEqual(records[0]['src_geoip_name'], 'United States')
        self.assertEqual(records[0]['dst_geoip'], 'DE')
        self.assertEqual(records[0]['dst_geoip_name'], 'Germany')
        self.assertEqual(records[1]['src_geoip'], '')
        self.assertEqual(records[1]['dst_geoip'], 'DE')
        self.assertEqual(records[2]['src_geoip'], '')
        self.assertEqual(records[2]['dst_geoip'], '')

    def test_overlapping_country_ranges(self):
        overlap_alias = os.path.join(self.tmp.name, 'overlap-alias')
        overlap_index = os.path.join(self.tmp.name, 'overlap-index')
        os.makedirs(overlap_alias)
        with open(os.path.join(overlap_alias, 'US-IPv4'), 'w') as handle:
            handle.write('10.0.0.0/16\n')
        with open(os.path.join(overlap_alias, 'DE-IPv4'), 'w') as handle:
            handle.write('10.0.3.0/24\n')

        lookup = GeoIPLookup(alias_dir=overlap_alias, index_dir=overlap_index, countries_file=self.countries_file)
        lookup.ensure()
        self.assertEqual(lookup.lookup('10.0.2.255'), 'US')
        self.assertEqual(lookup.lookup('10.0.3.10'), 'DE')
        # The overlapping later range must not hide the remainder of 10.0.0.0/16.
        self.assertEqual(lookup.lookup('10.0.4.1'), 'US')
        self.assertEqual(lookup.lookup('10.0.255.255'), 'US')

    def test_empty_alias_directory(self):
        empty_alias = os.path.join(self.tmp.name, 'empty-alias')
        empty_index = os.path.join(self.tmp.name, 'empty-index')
        os.makedirs(empty_alias)
        lookup = GeoIPLookup(alias_dir=empty_alias, index_dir=empty_index, countries_file=self.countries_file)
        self.assertTrue(lookup.ensure())
        self.assertEqual(lookup.lookup('1.2.3.4'), '')
        self.assertTrue(os.path.isfile(os.path.join(empty_index, 'meta.json')))
        self.assertTrue(os.path.isfile(os.path.join(empty_index, 'ipv4.bin')))
        self.assertTrue(os.path.isfile(os.path.join(empty_index, 'ipv6.bin')))


if __name__ == '__main__':
    unittest.main()
