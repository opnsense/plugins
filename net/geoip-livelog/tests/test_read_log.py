import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, 'src', 'opnsense', 'scripts', 'geoip_livelog', 'read_log.py')


class ReadLogTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.alias_dir = os.path.join(self.tmp.name, 'alias')
        self.index_dir = os.path.join(self.tmp.name, 'index')
        self.log_dir = os.path.join(self.tmp.name, 'log')
        self.countries_file = os.path.join(self.tmp.name, 'tzdata-iso3166.tab')
        os.makedirs(self.alias_dir)
        os.makedirs(self.log_dir)
        with open(self.countries_file, 'w', encoding='utf-8') as handle:
            handle.write('# test country table\nUS\tUnited States\nDE\tGermany\n')
        with open(os.path.join(self.alias_dir, 'US-IPv4'), 'w') as handle:
            handle.write('1.2.3.0/24\n')
        with open(os.path.join(self.alias_dir, 'DE-IPv6'), 'w') as handle:
            handle.write('2a00:1450::/32\n')
        with open(os.path.join(self.log_dir, 'filter_1.log'), 'w') as handle:
            handle.write('dummy\n')

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, core_script):
        env = os.environ.copy()
        env.update({
            'GEOIP_LIVELOG_ALIAS_DIR': self.alias_dir,
            'GEOIP_LIVELOG_INDEX_DIR': self.index_dir,
            'GEOIP_LIVELOG_CORE_SCRIPT': core_script,
            'GEOIP_LIVELOG_LOG_DIR': self.log_dir,
            'GEOIP_LIVELOG_LEGACY_LOG': os.path.join(self.tmp.name, 'missing.log'),
            'GEOIP_LIVELOG_COUNTRIES_FILE': self.countries_file,
        })
        completed = subprocess.run(
            [sys.executable, SCRIPT, '--limit', '10', '--digest', ''],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_subprocess_fallback_enrichment(self):
        fake_core = os.path.join(self.tmp.name, 'fake_core_cli.py')
        with open(fake_core, 'w', encoding='utf-8') as handle:
            handle.write(
                "import argparse, json\n"
                "if __name__ == '__main__':\n"
                "    p = argparse.ArgumentParser()\n"
                "    p.add_argument('--limit', type=int, default=5)\n"
                "    p.add_argument('--digest', default='')\n"
                "    a = p.parse_args()\n"
                "    print(json.dumps([{\n"
                "      'src': '1.2.3.4', 'dst': '2a00:1450::1',\n"
                "      '__digest__': 'a' * 32, 'limit': a.limit, 'digest_arg': a.digest\n"
                "    }]))\n"
            )
        records = self._run(fake_core)
        self.assertEqual(len(records), 1)
        row = records[0]
        self.assertEqual(row['src_geoip'], 'US')
        self.assertEqual(row['src_geoip_name'], 'United States')
        self.assertEqual(row['dst_geoip'], 'DE')
        self.assertEqual(row['dst_geoip_name'], 'Germany')
        self.assertEqual(row['limit'], 10)
        self.assertEqual(row['digest_arg'], '')

    def test_core_module_import_path(self):
        fake_core = os.path.join(self.tmp.name, 'fake_core_module.py')
        with open(fake_core, 'w', encoding='utf-8') as handle:
            handle.write(
                "def fetch_rule_details():\n"
                "    return {}\n"
                "def parse_record(record, descr):\n"
                "    return {'src': '1.2.3.9', 'dst': '2a00:1450::2',\n"
                "            '__digest__': 'b' * 32, 'parser': 'module'}\n"
                "def reverse_log_reader(filename):\n"
                "    yield {'line': 'filterlog[1]: dummy'}\n"
            )
        records = self._run(fake_core)
        self.assertEqual(len(records), 1)
        row = records[0]
        self.assertEqual(row['parser'], 'module')
        self.assertEqual(row['src_geoip'], 'US')
        self.assertEqual(row['dst_geoip'], 'DE')

    def test_core_module_without_rules_debug(self):
        fake_core = os.path.join(self.tmp.name, 'fake_core_no_rules.py')
        with open(fake_core, 'w', encoding='utf-8') as handle:
            handle.write(
                "def fetch_rule_details():\n"
                "    raise UnboundLocalError('rule_map')\n"
                "def parse_record(record, descr):\n"
                "    assert descr == {}\n"
                "    return {'src': '1.2.3.10', 'dst': '2a00:1450::3',\n"
                "            '__digest__': 'c' * 32, 'parser': 'module'}\n"
                "def reverse_log_reader(filename):\n"
                "    yield {'line': 'filterlog[1]: dummy'}\n"
            )
        records = self._run(fake_core)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['src_geoip'], 'US')
        self.assertEqual(records[0]['dst_geoip'], 'DE')


if __name__ == '__main__':
    unittest.main()
