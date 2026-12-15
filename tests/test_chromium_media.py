# SPDX-License-Identifier: GPL-3.0-or-later
"""Hardware-free tests for Chromium-family browser media monitoring."""
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cec-tv'))
sys.path.insert(0, str(ROOT / 'packaging'))
from chromium_extension_manifest import extension_files
from chromium_media import BROWSERS, ChromiumMedia
from configuration import SCHEMA_VERSION, validate_config


class ChromiumMediaChecks(unittest.TestCase):
    def setUp(self):
        self.media = ChromiumMedia(read_exe=lambda _: '/usr/bin/unrelated')

    def desktop(self, rows, now=10):
        self.assertTrue(self.media.update_windows(json.dumps(rows), now))

    def window(self, desktop, title, output):
        return {'pid': 42, 'desktop': desktop, 'class': desktop,
                'title': title, 'output': output}

    def report(self, browser, instance, title, audible, muted=False, now=10):
        self.media.update(json.dumps({
            'browser': browser, 'instance': instance * 32, 'version': 1,
            'windows': [{'window_id': 1, 'active_title': title,
                         'tabs': [{'audible': audible, 'muted': muted}]}],
        }), now)

    def test_all_supported_browsers_match_audio_to_display(self):
        for browser, (name, aliases) in BROWSERS.items():
            with self.subTest(browser=browser):
                self.media = ChromiumMedia(read_exe=lambda _: '/usr/bin/unrelated')
                self.desktop([self.window(next(iter(aliases)), 'Video - ' + name, 'TV')])
                self.report(browser, 'a', 'Video', True)
                self.assertEqual(self.media.state(browser, ['TV'], 11, 15), (True, None))
                self.assertEqual(self.media.state(browser, ['other'], 11, 15), (False, None))
                self.report(browser, 'a', 'Video', True, muted=True, now=11)
                self.assertEqual(self.media.state(browser, ['TV'], 11, 15), (False, None))

    def test_missing_stale_and_ambiguous_data_block(self):
        self.desktop([self.window('chromium', 'Video - Chromium', 'TV')])
        self.assertIn('unavailable', self.media.state('chromium', ['TV'], 10, 15)[1])
        self.report('chromium', 'a', 'Video', True)
        self.report('chromium', 'b', 'Video', False)
        self.assertIn('uniquely', self.media.state('chromium', ['TV'], 11, 15)[1])
        self.desktop([self.window('chromium', 'Video - Chromium', 'TV')], now=30)
        self.assertIn('stale', self.media.state('chromium', ['TV'], 30, 15)[1])

    def test_video_mode_distinguishes_audio_and_unknown_frames(self):
        self.desktop([self.window('chromium', 'Video - Chromium', 'TV')])
        report = {'browser': 'chromium', 'instance': 'a' * 32, 'version': 1,
                  'windows': [{'window_id': 1, 'active_title': 'Video',
                               'tabs': [{'audible': True, 'muted': False, 'video': False},
                                        {'audible': False, 'muted': True, 'video': True}]}]}
        self.media.update(json.dumps(report), 10)
        self.assertEqual(self.media.state('chromium', ['TV'], 11, 15, video=True), (True, None))
        report['windows'][0]['tabs'][1]['video'] = False
        self.media.update(json.dumps(report), 11)
        self.assertEqual(self.media.state('chromium', ['TV'], 11, 15, video=True), (False, None))
        report['windows'][0]['tabs'][1]['video'] = None
        self.media.update(json.dumps(report), 11)
        self.assertIn('unknown', self.media.state('chromium', ['TV'], 11, 15, video=True)[1])
        self.assertEqual(self.media.state('chromium', ['other'], 11, 15, video=True), (False, None))
        report['windows'][0]['tabs'][0]['video'] = True
        self.media.update(json.dumps(report), 12)
        self.assertEqual(self.media.state('chromium', ['TV'], 12, 15, video=True), (True, None))

    def test_browser_only_on_another_display_needs_no_extension(self):
        self.desktop([self.window('chromium', 'Video - Chromium', 'other')])
        self.assertEqual(self.media.state('chromium', ['TV'], 11, 15), (False, None))
        self.desktop([self.window('chromium', 'Video - Chromium', 'unknown')])
        self.assertIn('unavailable', self.media.state('chromium', ['TV'], 11, 15)[1])

    def test_invalid_new_snapshot_does_not_reuse_previous_silent_state(self):
        self.desktop([self.window('chromium', 'Video - Chromium', 'TV')])
        self.report('chromium', 'a', 'Video', False)
        invalid = {'browser': 'chromium', 'instance': 'a' * 32, 'version': 1,
                   'windows': [{'window_id': 1, 'active_title': 'Video',
                                'tabs': [{'audible': None, 'muted': False}]}]}
        with self.assertRaises(ValueError):
            self.media.update(json.dumps(invalid), 11)
        self.assertIn('invalid', self.media.state('chromium', ['TV'], 11, 15)[1])

    def test_browser_web_app_is_identified_by_executable_and_unknown_is_conservative(self):
        inspected = []
        self.media = ChromiumMedia(read_exe=lambda pid: inspected.append(pid)
                                   or '/opt/google/chrome/chrome')
        row = self.window('', 'Video - Google Chrome', 'TV')
        self.desktop([row])
        self.assertEqual(inspected, [42])
        self.report('chrome', 'a', 'Video', True)
        self.assertEqual(self.media.state('chrome', ['TV'], 11, 15), (True, None))
        self.media = ChromiumMedia(read_exe=lambda _: '/some/unknown/chrome')
        row = self.window('', 'Video', 'TV')
        self.desktop([row])
        self.assertIn('identity is unknown', self.media.state('chrome', ['TV'], 11, 15)[1])

    def test_inaccessible_unrelated_process_does_not_interrupt_snapshot(self):
        def inaccessible(pid):
            raise PermissionError(pid)

        self.media = ChromiumMedia(read_exe=inaccessible)
        self.desktop([
            self.window('org.example.authentication', 'Authentication - Browserish', 'TV'),
            self.window('org.chromium.Chromium', 'Video - Chromium', 'TV'),
        ])
        self.report('chromium', 'a', 'Video', True)
        self.assertEqual(self.media.state('chromium', ['TV'], 11, 15), (True, None))

    def test_disappearing_process_is_skipped_but_other_windows_are_monitored(self):
        def executable(pid):
            if pid == 41:
                raise ProcessLookupError(pid)
            return '/opt/google/chrome/chrome'

        self.media = ChromiumMedia(read_exe=executable)
        disappearing = self.window('', 'Gone', 'TV')
        disappearing['pid'] = 41
        browser = self.window('', 'Video - Google Chrome', 'TV')
        browser['pid'] = 42
        self.desktop([disappearing, browser])
        self.report('chrome', 'a', 'Video', True)
        self.assertEqual(self.media.state('chrome', ['TV'], 11, 15), (True, None))

    def test_inaccessible_ambiguous_window_preserves_fail_safe(self):
        self.media = ChromiumMedia(
            read_exe=lambda _: (_ for _ in ()).throw(PermissionError('denied')))
        self.desktop([self.window('', 'Unknown', 'TV')])
        self.report('chrome', 'a', 'Unknown', True)
        self.assertIn('identity is unknown', self.media.state('chrome', ['TV'], 11, 15)[1])

    def test_settings_validate_and_default_to_off(self):
        self.assertEqual(validate_config({'schema_version': SCHEMA_VERSION})
                         ['chromium_audio_blocks_standby'], [])
        with self.assertRaises(ValueError):
            validate_config({'schema_version': SCHEMA_VERSION,
                             'chromium_audio_blocks_standby': ['chrome', 'chrome']})

    def test_setup_registers_native_and_flatpak_hosts_without_overwriting_other_hosts(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            env = {**os.environ, 'HOME': str(home), 'XDG_CONFIG_HOME': str(home / '.config'),
                   'XDG_DATA_HOME': str(home / '.local/share')}
            script = ROOT / 'packaging/setup-chromium-extension.py'
            for mode in ([], ['--flatpak']):
                command = [sys.executable, str(script), 'chromium', *mode]
                subprocess.run(command, env=env, check=True, capture_output=True, text=True)
                extension = home / (
                    '.var/app/org.chromium.Chromium/data/topcec/extension'
                    if mode else '.local/share/topcec/browsers/chromium/extension')
                expected = extension_files(ROOT / 'chromium-extension/manifest.json')
                self.assertSetEqual(
                    {str(path.relative_to(extension)) for path in extension.rglob('*')
                     if path.is_file()},
                    set(expected))
                for name in expected:
                    self.assertTrue((extension / name).is_file())
                subprocess.run(command + ['--extension-id', 'a' * 32], env=env,
                               check=True, capture_output=True, text=True)
                config = (home / '.var/app/org.chromium.Chromium/config'
                          if mode else home / '.config')
                manifest = config / 'chromium/NativeMessagingHosts/net.local.topcec.media.json'
                value = json.loads(manifest.read_text())
                self.assertEqual(value['allowed_origins'], ['chrome-extension://' + 'a' * 32 + '/'])
                self.assertTrue(os.access(value['path'], os.X_OK))
                value['path'] = '/unrelated'
                manifest.write_text(json.dumps(value))
                result = subprocess.run(command + ['--extension-id', 'a' * 32], env=env,
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(json.loads(manifest.read_text())['path'], '/unrelated')

    def test_extension_detects_html_video_and_player_canvases_in_shadow_roots(self):
        if not shutil.which('node'):
            self.skipTest('Node.js unavailable')
        subprocess.run(['node', str(ROOT / 'tests/test_chromium_video.js')],
                       check=True, timeout=10)

    def test_native_host_delivers_to_isolated_session_bus(self):
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('D-Bus test tools unavailable')
        subprocess.run(['dbus-run-session', '--', sys.executable, __file__,
                        '--native-integration'], check=True, timeout=15)

    def test_browser_bus_does_not_expose_power_controls(self):
        if not shutil.which('dbus-run-session') or not shutil.which('gdbus'):
            self.skipTest('D-Bus test tools unavailable')
        subprocess.run(['dbus-run-session', '--', sys.executable, __file__,
                        '--service-isolation'], check=True, timeout=20)

    def test_browser_setup_through_host_service(self):
        if not shutil.which('dbus-run-session'):
            self.skipTest('D-Bus test tools unavailable')
        subprocess.run(['dbus-run-session', '--', sys.executable, __file__,
                        '--service-setup'], check=True, timeout=30)


def service_setup():
    import dbus
    import time

    with tempfile.TemporaryDirectory() as directory:
        home = Path(directory)
        fake_flatpak = home / 'flatpak'
        fake_flatpak.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$TEST_OVERRIDE_LOG"\n')
        fake_flatpak.chmod(0o755)
        env = {**os.environ, 'HOME': directory, 'XDG_CONFIG_HOME': directory,
               'XDG_DATA_HOME': directory, 'PATH': directory + os.pathsep + os.environ['PATH'],
               'TEST_OVERRIDE_LOG': str(home / 'override.log')}
        monitor = subprocess.Popen(
            [sys.executable, str(ROOT / 'cec-tv/monitor.py'), '--no-kde-timeout'],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            bus = dbus.SessionBus()
            for _ in range(50):
                if bus.name_has_owner('net.local.CecActivity'):
                    break
                if monitor.poll() is not None:
                    raise AssertionError('Monitor exited: ' + monitor.communicate()[1])
                time.sleep(0.1)
            else:
                raise AssertionError('Monitor D-Bus service did not start')
            service = dbus.Interface(bus.get_object('net.local.CecActivity', '/net/local/CecActivity'),
                                     'net.local.CecActivity')
            request = {'browser': 'chromium', 'flatpak': True,
                       'extension_id': '', 'grant_access': False}
            result = json.loads(service.SetupBrowser(json.dumps(request), timeout=10))
            assert not result['registered']
            assert Path(result['extension'], 'manifest.json').is_file()
            assert not (home / 'override.log').exists()
            request.update(extension_id='a' * 32, grant_access=True)
            result = json.loads(service.SetupBrowser(json.dumps(request), timeout=10))
            assert result['registered'] and result['access_granted']
            manifest = json.loads(Path(result['manifest']).read_text())
            assert manifest['allowed_origins'] == ['chrome-extension://' + 'a' * 32 + '/']
            assert (home / 'override.log').read_text().splitlines() == [
                'override', '--user', '--talk-name=net.local.topcec.BrowserMedia',
                'org.chromium.Chromium']
            request['extension_id'] = 'bad;id'
            try:
                service.SetupBrowser(json.dumps(request), timeout=10)
            except dbus.DBusException as error:
                assert 'Invalid browser setup' in str(error)
            else:
                raise AssertionError('Invalid extension ID accepted')
            request.update(browser='firefox', flatpak=False, extension_id='', grant_access=False)
            result = json.loads(service.SetupBrowser(json.dumps(request), timeout=10))
            assert result['browser'] == 'firefox' and result['registered']
            assert not result['flatpak'] and not result['access_granted']
            assert Path(result['extension'], 'manifest.json').is_file()
            assert Path(result['extension'], 'background.js').is_file()
            request['extension_id'] = 'a' * 32
            try:
                service.SetupBrowser(json.dumps(request), timeout=10)
            except dbus.DBusException as error:
                assert 'Firefox does not use' in str(error)
            else:
                raise AssertionError('Firefox accepted a Chromium extension ID')
        finally:
            monitor.terminate()
            monitor.communicate(timeout=5)


def service_isolation():
    import time

    with tempfile.TemporaryDirectory() as directory:
        env = {**os.environ, 'HOME': directory, 'XDG_CONFIG_HOME': directory}
        monitor = subprocess.Popen(
            [sys.executable, str(ROOT / 'cec-tv/monitor.py'), '--no-kde-timeout'],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            for _ in range(50):
                result = subprocess.run(
                    ['gdbus', 'introspect', '--session', '--dest', 'net.local.topcec.BrowserMedia',
                     '--object-path', '/net/local/topcec/BrowserMedia'],
                    capture_output=True, text=True)
                if result.returncode == 0:
                    break
                if monitor.poll() is not None:
                    raise AssertionError('Monitor exited: ' + monitor.communicate()[1])
                time.sleep(0.1)
            assert result.returncode == 0, result.stderr
            assert 'Report' in result.stdout
            denied = subprocess.run(
                ['gdbus', 'call', '--session', '--dest', 'net.local.topcec.BrowserMedia',
                 '--object-path', '/net/local/CecActivity', '--method',
                 'net.local.CecActivity.RequestPower', 'off'], capture_output=True, text=True)
            assert denied.returncode != 0, 'Browser service exposed power controls'
        finally:
            monitor.terminate()
            monitor.communicate(timeout=5)


def native_integration():
    import dbus
    import dbus.service
    from dbus.mainloop.glib import DBusGMainLoop
    from gi.repository import GLib
    import threading

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SessionBus()
    name = dbus.service.BusName('net.local.topcec.BrowserMedia', bus)
    received = []

    class Service(dbus.service.Object):
        @dbus.service.method('net.local.topcec.BrowserMedia', in_signature='s', out_signature='')
        def Report(self, value):
            received.append(str(value))

    service = Service(name, '/net/local/topcec/BrowserMedia')
    loop = GLib.MainLoop()
    thread = threading.Thread(target=loop.run, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory() as directory:
            host = Path(directory) / 'chromium-native-host.py'
            shutil.copyfile(ROOT / 'cec-tv/chromium-native-host.py', host)
            host.with_name('browser-id').write_text('chromium')
            message = json.dumps({'version': 1, 'windows': [{
                'window_id': 1, 'active_title': 'A "title" with ü',
                'tabs': [{'audible': True, 'muted': False}]}]}).encode()
            result = subprocess.run([sys.executable, str(host)],
                                    input=struct.pack('<I', len(message)) + message,
                                    capture_output=True, check=True, timeout=10)
            assert json.loads(result.stdout[4:]) == {'accepted': True}
            assert len(received) == 1
            data = json.loads(received[0])
            assert data['browser'] == 'chromium'
            assert data['windows'][0]['active_title'] == 'A "title" with ü'
    finally:
        loop.quit()
        thread.join(timeout=3)
        service.remove_from_connection()


if __name__ == '__main__':
    if sys.argv[1:] == ['--native-integration']:
        native_integration()
    elif sys.argv[1:] == ['--service-isolation']:
        service_isolation()
    elif sys.argv[1:] == ['--service-setup']:
        service_setup()
    else:
        unittest.main(verbosity=2)
