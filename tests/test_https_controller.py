"""The Controller's HTTPS tab logic (controller/https.py): settings, Caddy config, server mode, firewall."""

import os
import tempfile
import unittest
from pathlib import Path

from controller import https, server_process, tasks

TOKEN = '0f1e2d3c-4b5a-6978-8a9b-0c1d2e3f4a5b'


def _values(**overrides):
    values = {
        'HTTPS_ENABLED': 'true', 'HTTPS_DOMAIN': 'my-company.duckdns.org', 'DUCKDNS_TOKEN': TOKEN,
        'HTTPS_EMAIL': '', 'HTTPS_REDIRECT_HTTP': 'true', 'DOCTASK_INTERNAL_PORT': '32425',
        'DOCTASK_DATA_ROOT': 'C:/DocTaskData', 'LOG_ROOT': 'C:/DocTaskData/logs',
    }
    values.update(overrides)
    return values


class HttpsSettingsTests(unittest.TestCase):
    def test_the_tab_is_checked_and_completed(self):
        values = https.normalize_settings(True, ' My-Company ', TOKEN.upper(), 'it@example.test', True, '192.168.1.20')
        self.assertEqual(values['HTTPS_DOMAIN'], 'my-company.duckdns.org')
        self.assertEqual(values['DUCKDNS_TOKEN'], TOKEN)
        self.assertEqual(values['HTTPS_ENABLED'], 'true')
        self.assertEqual(https.normalize_settings(False, 'my-company.duckdns.org', '', '', True, '')['HTTPS_DOMAIN'],
                         'my-company.duckdns.org')
        for arguments in (
            (True, 'my_company', TOKEN, '', True, ''),          # underscore is not allowed
            (True, 'my-company', 'not-a-token', '', True, ''),
            (True, 'my-company', TOKEN, 'bukan email', True, ''),
            (True, 'my-company', TOKEN, '', True, '8.8.8.8'),   # must be a private local address
            (True, '', TOKEN, '', True, ''),                    # turning it on needs the name ...
            (True, 'my-company', '', '', True, ''),             # ... and the token
        ):
            with self.assertRaises(ValueError, msg=arguments):
                https.normalize_settings(*arguments)

    def test_https_decides_where_doctask_listens_and_which_ports_open(self):
        self.assertEqual(https.server_mode(_values()),
                         {'DOCTASK_INTERNAL_HOST': '127.0.0.1', 'TRUST_REVERSE_PROXY': 'true', 'SESSION_COOKIE_SECURE': 'true'})
        self.assertEqual(https.server_mode(_values(HTTPS_ENABLED='false'))['DOCTASK_INTERNAL_HOST'], '0.0.0.0')
        self.assertEqual(https.firewall_ports(_values()), [443, 80])
        self.assertEqual(https.firewall_ports(_values(HTTPS_REDIRECT_HTTP='false')), [443])
        self.assertEqual(https.firewall_ports(_values(HTTPS_ENABLED='false')), [32425])

    def test_the_server_process_gets_the_https_mode_whatever_doctask_env_says(self):
        environment = server_process.server_environment(_values(), base={'DOCTASK_INTERNAL_HOST': '0.0.0.0', 'PATH': 'x'})
        self.assertEqual(environment['DOCTASK_INTERNAL_HOST'], '127.0.0.1')
        self.assertEqual(environment['TRUST_REVERSE_PROXY'], 'true')
        self.assertEqual(environment['SESSION_COOKIE_SECURE'], 'true')
        self.assertEqual(environment['PATH'], 'x')


class CaddyConfigTests(unittest.TestCase):
    def test_caddyfile_proxies_to_doctask_and_never_holds_the_token(self):
        text = https.caddyfile_text(_values(HTTPS_EMAIL='it@example.test'))
        self.assertIn('my-company.duckdns.org {', text)
        self.assertIn('reverse_proxy 127.0.0.1:32425', text)
        self.assertIn('dns duckdns {env.DUCKDNS_TOKEN}', text)
        self.assertIn('admin off', text)
        self.assertIn('email it@example.test', text)
        self.assertIn('root "C:/DocTaskData/caddy/data"', text)
        self.assertNotIn(TOKEN, text)
        self.assertNotIn('disable_redirects', text)
        self.assertIn('auto_https disable_redirects', https.caddyfile_text(_values(HTTPS_REDIRECT_HTTP='false')))
        self.assertNotIn('email', https.caddyfile_text(_values()))

    def test_caddy_gets_the_token_only_from_its_environment(self):
        values = _values()
        environment = https.caddy_environment(values, base={})
        self.assertEqual(environment['DUCKDNS_TOKEN'], TOKEN)
        self.assertTrue(environment['XDG_DATA_HOME'].replace('\\', '/').endswith('DocTaskData/caddy/data'))
        command = https.caddy_command(values)
        self.assertEqual(command[1:3], ['run', '--config'])
        self.assertTrue(command[3].replace('\\', '/').endswith('DocTaskData/caddy/Caddyfile'))

    def test_caddyfile_is_written_under_the_data_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            values = _values(DOCTASK_DATA_ROOT=folder, LOG_ROOT=str(Path(folder) / 'logs'))
            path = https.write_caddyfile(values)
            self.assertEqual(path, Path(folder) / 'caddy' / 'Caddyfile')
            self.assertIn('my-company.duckdns.org', path.read_text(encoding='utf-8'))
            self.assertTrue((Path(folder) / 'logs' / 'caddy').is_dir())

    def test_a_missing_caddy_is_reported(self):
        original = https.caddy_executable
        https.caddy_executable = lambda: Path('missing') / 'caddy.exe'
        try:
            problems = https.check_caddy(_values())
        finally:
            https.caddy_executable = original
        self.assertEqual(len(problems), 1)
        self.assertIn('caddy.exe was not found', problems[0])


class FirewallTests(unittest.TestCase):
    def test_the_firewall_opens_caddys_ports_with_https_and_doctasks_port_without(self):
        with tempfile.TemporaryDirectory() as folder:
            original = os.environ.get('DOCTASK_ENV_FILE')
            os.environ['DOCTASK_ENV_FILE'] = str(Path(folder) / 'config' / 'doctask.env')
            try:
                tasks.write_task_files(_values(AUTOSTART_ENABLED='false', BACKUP_MODE='off'), user='COMPANY\\admin')
                self.assertEqual((tasks.tasks_dir() / 'port.txt').read_text(encoding='utf-8'), '443,80')
                tasks.write_task_files(_values(HTTPS_ENABLED='false', AUTOSTART_ENABLED='false', BACKUP_MODE='off'),
                                       user='COMPANY\\admin')
                self.assertEqual((tasks.tasks_dir() / 'port.txt').read_text(encoding='utf-8'), '32425')
            finally:
                if original is None:
                    os.environ.pop('DOCTASK_ENV_FILE', None)
                else:
                    os.environ['DOCTASK_ENV_FILE'] = original


if __name__ == '__main__':
    unittest.main()
