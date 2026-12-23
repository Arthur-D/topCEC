# SPDX-License-Identifier: GPL-3.0-or-later
"""Hardware-free Plasma inhibition and window matching tests."""
import json
import tempfile
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cec-tv'))
from inhibitor_identity import (
    ApplicationIdentityResolver, DbusInhibitorIdentity, ProcessIdentityResolver,
    portal_sender_from_path, steam_app_id_from_cgroup,
)
from standby_apps import (
    InhibitionHistory, PlasmaInhibitions, decode_windows, evaluate_inhibitions,
    fallback_inhibition_details, fallback_inhibition_id, fallback_policy_apps,
    forced_inhibitions, fullscreen_apps, matching_inhibitions, observed_apps,
)

METHOD_CALL = 1
METHOD_RETURN = 2
ERROR = 3
SIGNAL = 4


class FakeDbusMessage:
    def __init__(self, message_type, interface='', member='', args=(), sender='',
                 destination='', serial=0, reply_serial=0, path=''):
        self.message_type = message_type
        self.interface = interface
        self.member = member
        self.args = list(args)
        self.sender = sender
        self.destination = destination
        self.serial = serial
        self.reply_serial = reply_serial
        self.path = path

    def get_type(self):
        return self.message_type

    def get_interface(self):
        return self.interface

    def get_member(self):
        return self.member

    def get_args_list(self):
        return self.args

    def get_sender(self):
        return self.sender

    def get_destination(self):
        return self.destination

    def get_serial(self):
        return self.serial

    def get_reply_serial(self):
        return self.reply_serial

    def get_path(self):
        return self.path


class FakeProcessResolver:
    def __init__(self, process):
        self.process = process
        self.same = True

    def resolve(self, sender):
        return self.process if self.process and sender == ':1.14896' else None

    def still_same_process(self, process):
        return self.same and process is self.process

    def disconnect(self, sender):
        pass


class FakeIdentityBus:
    def __init__(self, owners=None, process_id=3784831):
        self.process_id = process_id
        self.owners = owners or {
            'org.freedesktop.portal.Desktop': ':1.portal',
            'org.freedesktop.impl.portal.desktop.kde': ':1.backend',
            'org.freedesktop.ScreenSaver': ':1.screensaver',
            'org.kde.Solid.PowerManagement.PolicyAgent': ':1.powerdevil',
        }
        self.filter = None

    def add_message_filter(self, callback):
        self.filter = callback

    def call_blocking(self, service, path, interface, method, signature, args, **kwargs):
        if method == 'GetNameOwner':
            return self.owners.get(args[0], args[0])
        if method == 'GetConnectionCredentials':
            return {'ProcessID': self.process_id}
        raise RuntimeError('Unexpected D-Bus call: ' + method)


class FakeMonitorBus:
    def __init__(self, denied=False):
        self.denied = denied
        self.exit_on_disconnect = True
        self.disconnection_callback = None
        self.filter = None
        self.monitor_calls = []
        self.setup_filter_result = None

    def set_exit_on_disconnect(self, value):
        self.exit_on_disconnect = value

    def call_on_disconnection(self, callback):
        self.disconnection_callback = callback

    def add_message_filter(self, callback):
        self.filter = callback

    def call_blocking(self, service, path, interface, method, signature, args, **kwargs):
        if self.denied:
            raise RuntimeError('AccessDenied')
        if self.filter:
            self.setup_filter_result = self.filter(
                self, FakeDbusMessage(METHOD_RETURN, args=[None]))
        self.monitor_calls.append(
            (service, path, interface, method, signature, args, kwargs))

    def lose_connection(self):
        if self.disconnection_callback:
            self.disconnection_callback(self)


def fake_dbus(monitor=None):
    monitor = monitor or FakeMonitorBus()
    return SimpleNamespace(
        SessionBus=Mock(return_value=monitor),
        DBusException=RuntimeError,
        lowlevel=SimpleNamespace(
            MESSAGE_TYPE_METHOD_CALL=METHOD_CALL,
            MESSAGE_TYPE_METHOD_RETURN=METHOD_RETURN,
            MESSAGE_TYPE_ERROR=ERROR,
            MESSAGE_TYPE_SIGNAL=SIGNAL,
            HANDLER_RESULT_HANDLED=0,
            HANDLER_RESULT_NOT_YET_HANDLED=1))


class StandbyAppsChecks(unittest.TestCase):
    @staticmethod
    def portal_messages():
        return (
            FakeDbusMessage(
                METHOD_CALL, 'org.freedesktop.portal.Inhibit', 'Inhibit',
                ['', 8, {'reason': 'Playing a game'}], sender=':1.14896',
                destination='org.freedesktop.portal.Desktop', serial=10),
            FakeDbusMessage(
                METHOD_CALL, 'org.freedesktop.impl.portal.Inhibit', 'Inhibit',
                ['/org/freedesktop/portal/desktop/request/1_14896/t',
                 '', '', 8, {'reason': 'Playing a game'}],
                sender=':1.portal',
                destination='org.freedesktop.impl.portal.desktop.kde', serial=11),
            FakeDbusMessage(
                METHOD_CALL, 'org.kde.Solid.PowerManagement.PolicyAgent',
                'AddInhibition', [4, '', 'Playing a game'], sender=':1.backend',
                destination='org.kde.Solid.PowerManagement.PolicyAgent',
                serial=12),
            FakeDbusMessage(
                METHOD_RETURN, args=[71], destination=':1.backend',
                reply_serial=12, sender=':1.powerdevil'),
        )

    def test_portal_sender_path_is_strict_and_extracts_unique_name(self):
        self.assertEqual(
            portal_sender_from_path(
                '/org/freedesktop/portal/desktop/request/1_14896/t'),
            ':1.14896')
        self.assertIsNone(portal_sender_from_path('/other/request/1_14896/t'))
        self.assertIsNone(portal_sender_from_path(
            '/org/freedesktop/portal/desktop/request/1_14896'))
        self.assertIsNone(portal_sender_from_path(
            '/org/freedesktop/portal/desktop/request/../../t'))

    def test_steam_app_id_is_extracted_only_from_steam_systemd_scope(self):
        self.assertEqual(steam_app_id_from_cgroup(
            '/user.slice/user-1000.slice/app.slice/'
            'app-steam-app1086940-3784288.scope'), '1086940')
        self.assertIsNone(steam_app_id_from_cgroup(
            'app-steam-app1086940-invalid.scope'))
        self.assertIsNone(steam_app_id_from_cgroup(
            'app-flatpak-app1086940-3784288.scope'))

    def test_bg3_portal_cookie_resolves_game_and_not_steam_overlay(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            steamapps = home / 'SteamLibrary/steamapps'
            steamapps.mkdir(parents=True)
            (steamapps / 'appmanifest_1086940.acf').write_text(
                '"AppState"\n{\n "appid" "1086940"\n '
                '"name" "Baldur\'s Gate 3"\n}\n',
                encoding='utf-8')
            process = {
                'pid': 3784831, 'start_time': 1234, 'comm': 'bg3',
                'exe': str(steamapps / 'common/Baldurs Gate 3/bin/bg3'),
                'cmdline': str(steamapps / 'common/Baldurs Gate 3/bin/bg3'),
                'cgroup': ('0::/user.slice/user-1000.slice/user@1000.service/'
                           'app.slice/app-steam-app1086940-3784288.scope'),
            }
            apps = ApplicationIdentityResolver(
                home=home, steam_roots=[home / 'SteamLibrary'])
            identity = DbusInhibitorIdentity(
                FakeIdentityBus(), fake_dbus(), resolver=FakeProcessResolver(process),
                app_resolver=apps)
            for message in self.portal_messages():
                identity._message(None, message)
            rows = identity.apply([{
                'kind': 'idle', 'app': '', 'reason': 'Playing a game',
                'mode': 'block', 'cookie': 71,
            }, {
                'kind': 'idle', 'app': 'steam', 'reason': 'Playing a game',
                'mode': 'block', 'cookie': 72,
            }])
            self.assertEqual(rows[0]['app'], 'steam:1086940')
            self.assertEqual(rows[0]['resolved_identity']['name'], "Baldur's Gate 3")
            self.assertEqual(rows[1]['app'], 'steam')
            app_records = identity.active_apps(rows)
            self.assertEqual([app['id'] for app in app_records], ['steam:1086940'])
            self.assertTrue(any(
                "Baldur's Gate 3" in message for message in identity.drain_diagnostics()))

            windows = [
                {'desktop': 'steam_app_1086940', 'class': 'steam_app_1086940',
                 'output': 'TV'},
                {'desktop': 'steam', 'class': 'steam', 'output': 'TV'},
            ]
            policies = [{
                **app_records[0], 'steam_id': '1086940',
            }, {'id': 'steam.desktop', 'name': 'Steam'}]
            blocker = matching_inhibitions(
                rows, ['steam:1086940'], policies, windows, True, 'TV')
            self.assertEqual([item['app'] for item in blocker], ['steam'])
            blocker = matching_inhibitions(
                rows, ['steam.desktop'], policies, windows, True, 'TV')
            self.assertEqual([item['app'] for item in blocker], ["Baldur's Gate 3"])

    def test_aggregate_cookie_matches_exact_powerdevil_application_rows(self):
        game = {
            'pid': 1, 'start_time': 2, 'exe': '/games/bg3',
            'comm': 'bg3', 'cgroup': 'app-steam-app1086940-123.scope',
        }
        overlay = {
            'pid': 2, 'start_time': 3, 'exe': '/steam/gameoverlayui',
            'comm': 'gameoverlayui', 'cgroup': '',
        }
        resolver = Mock()
        resolver.resolve.side_effect = {
            ':1.14896': game, ':1.14897': overlay,
        }.get
        resolver.still_same_process.return_value = True
        apps = Mock()
        apps.resolve.side_effect = lambda process: (
            {'id': 'steam:1086940', 'name': "Baldur's Gate 3",
             'steam_id': '1086940'}
            if process is game else
            {'id': 'executable:/steam/gameoverlayui', 'name': 'gameoverlayui'}
        )
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(), resolver=resolver, app_resolver=apps)

        for sender, path, powerdevil_app, serial, cookie in (
                (':1.14896',
                 '/org/freedesktop/portal/desktop/request/1_14896/game',
                 '', 12, 19),
                (':1.14896',
                 '/org/freedesktop/portal/desktop/request/1_14896/game-duplicate',
                 '', 14, 21),
                (':1.14897',
                 '/org/freedesktop/portal/desktop/request/1_14897/overlay',
                 'steam', 13, 20)):
            identity._message(None, FakeDbusMessage(
                METHOD_CALL, 'org.freedesktop.portal.Inhibit', 'Inhibit',
                ['', 8, {'reason': 'Playing a game'}], sender=sender,
                destination='org.freedesktop.portal.Desktop', serial=10))
            identity._message(None, FakeDbusMessage(
                METHOD_CALL, 'org.freedesktop.impl.portal.Inhibit', 'Inhibit',
                [path, '', '', 8, {'reason': 'Playing a game'}],
                sender=':1.portal',
                destination='org.freedesktop.impl.portal.desktop.kde', serial=11))
            identity._message(None, FakeDbusMessage(
                METHOD_CALL, 'org.kde.Solid.PowerManagement.PolicyAgent',
                'AddInhibition', [4, powerdevil_app, 'Playing a game'],
                sender=':1.backend',
                destination='org.kde.Solid.PowerManagement.PolicyAgent',
                serial=serial))
            identity._message(None, FakeDbusMessage(
                METHOD_RETURN, args=[cookie], destination=':1.backend',
                reply_serial=serial, sender=':1.powerdevil'))

        rows = identity.apply([
            {'kind': 'idle', 'app': '', 'reason': 'Playing a game',
             'mode': 'block', 'cookie': 3},
            {'kind': 'idle', 'app': 'steam', 'reason': 'Playing a game',
             'mode': 'block', 'cookie': 3},
        ])
        self.assertEqual(rows[0]['app'], 'steam:1086940')
        self.assertEqual(rows[1]['app'], 'steam')
        self.assertEqual(
            [app['id'] for app in identity.active_apps(rows)], ['steam:1086940'])

        for message in (
                FakeDbusMessage(
                    METHOD_CALL, 'org.freedesktop.portal.Inhibit', 'Inhibit',
                    ['', 8, {'reason': 'Playing a game'}], sender=':1.14897',
                    destination='org.freedesktop.portal.Desktop', serial=10),
                FakeDbusMessage(
                    METHOD_CALL, 'org.freedesktop.impl.portal.Inhibit', 'Inhibit',
                    ['/org/freedesktop/portal/desktop/request/1_14897/overlay-empty',
                     '', '', 8, {'reason': 'Playing a game'}],
                    sender=':1.portal',
                    destination='org.freedesktop.impl.portal.desktop.kde', serial=11),
                FakeDbusMessage(
                    METHOD_CALL, 'org.kde.Solid.PowerManagement.PolicyAgent',
                    'AddInhibition', [4, '', 'Playing a game'],
                    sender=':1.backend',
                    destination='org.kde.Solid.PowerManagement.PolicyAgent',
                    serial=15),
                FakeDbusMessage(
                    METHOD_RETURN, args=[22], destination=':1.backend',
                    reply_serial=15, sender=':1.powerdevil')):
            identity._message(None, message)
        rows = identity.apply([{
            'kind': 'idle', 'app': '', 'reason': 'Playing a game',
            'mode': 'block', 'cookie': 3,
        }])
        self.assertEqual(rows[0]['app'], '')
        self.assertEqual(identity.active_apps(rows), [])

        identity._message(None, FakeDbusMessage(
            SIGNAL, 'org.freedesktop.portal.Request', 'Closed',
            path='/org/freedesktop/portal/desktop/request/1_14897/overlay'))
        identity._message(None, FakeDbusMessage(
            SIGNAL, 'org.freedesktop.portal.Request', 'Closed',
            path='/org/freedesktop/portal/desktop/request/1_14897/overlay-empty'))
        rows = identity.apply([
            {'kind': 'idle', 'app': '', 'reason': 'Playing a game',
             'mode': 'block', 'cookie': 3},
            {'kind': 'idle', 'app': 'steam', 'reason': 'Playing a game',
             'mode': 'block', 'cookie': 3},
        ])
        self.assertEqual(rows[0]['app'], 'steam:1086940')

    def test_monitoring_uses_a_dedicated_consume_only_connection(self):
        normal = FakeIdentityBus()
        monitor = FakeMonitorBus()
        dbus = fake_dbus(monitor)
        identity = DbusInhibitorIdentity(
            normal, dbus, resolver=FakeProcessResolver(None))

        self.assertTrue(identity.available)
        self.assertIs(identity.monitor_bus, monitor)
        dbus.SessionBus.assert_called_once_with(private=True)
        self.assertFalse(monitor.exit_on_disconnect)
        self.assertEqual(monitor.setup_filter_result, 1)
        self.assertFalse(hasattr(normal, 'rules'))
        self.assertIsNone(normal.filter)
        self.assertEqual(monitor.filter, identity._message)
        self.assertEqual(len(monitor.monitor_calls), 1)
        service, path, interface, method, signature, args, _kwargs = (
            monitor.monitor_calls[0])
        self.assertEqual(
            (service, path, interface, method, signature),
            ('org.freedesktop.DBus', '/org/freedesktop/DBus',
             'org.freedesktop.DBus.Monitoring', 'BecomeMonitor', 'asu'))
        rules, flags = args
        self.assertEqual(flags, 0)
        self.assertTrue(rules)
        self.assertFalse(any('eavesdrop' in rule for rule in rules))
        self.assertTrue(any(
            "type='method_call'" in rule and "member='AddInhibition'" in rule
            for rule in rules))
        self.assertTrue(any(
            "type='method_return'" in rule
            and "org.kde.Solid.PowerManagement.PolicyAgent" in rule
            for rule in rules))
        self.assertEqual(identity._message(None, self.portal_messages()[0]), 0)

    def test_call_reply_serial_and_cookie_are_required_for_correlation(self):
        process = {
            'pid': 1, 'start_time': 2, 'exe': '/usr/bin/player', 'comm': 'player',
            'cgroup': '', 'cmdline': '/usr/bin/player',
        }
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(), resolver=FakeProcessResolver(process))
        messages = self.portal_messages()
        for message in messages[:-1]:
            identity._message(None, message)
        identity._message(None, FakeDbusMessage(
            METHOD_RETURN, args=[71], destination=':1.backend',
            reply_serial=99, sender=':1.powerdevil'))
        row = identity.apply([{
            'kind': 'idle', 'app': '', 'reason': 'Playing a game',
            'mode': 'block', 'cookie': 71,
        }])[0]
        self.assertEqual(row['app'], '')
        self.assertIsNotNone(fallback_inhibition_id(row))

    def test_screensaver_request_and_portal_lifecycle_are_independent(self):
        process = {
            'pid': 1, 'start_time': 2, 'exe': '/usr/bin/player', 'comm': 'player',
            'cgroup': '', 'cmdline': '/usr/bin/player',
        }
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(), resolver=FakeProcessResolver(process))
        identity._message(None, FakeDbusMessage(
            METHOD_CALL, 'org.freedesktop.ScreenSaver', 'Inhibit',
            ['Player', 'Watching video'], sender=':1.14896',
            destination='org.freedesktop.ScreenSaver', serial=20))
        identity._message(None, FakeDbusMessage(
            METHOD_CALL, 'org.kde.Solid.PowerManagement.PolicyAgent',
            'AddInhibition', [4, '', 'Watching video'], sender=':1.screensaver',
            destination='org.kde.Solid.PowerManagement.PolicyAgent', serial=21))
        identity._message(None, FakeDbusMessage(
            METHOD_RETURN, args=[99], destination=':1.screensaver',
            reply_serial=21, sender=':1.powerdevil'))
        request = {
            'kind': 'idle', 'app': '', 'reason': 'Watching video',
            'mode': 'block', 'cookie': 99,
        }
        self.assertEqual(identity.apply([request])[0]['app'], 'executable:/usr/bin/player')

        for message in self.portal_messages():
            identity._message(None, message)
        portal_request = {
            'kind': 'idle', 'app': '', 'reason': 'Playing a game',
            'mode': 'block', 'cookie': 71,
        }
        self.assertEqual(identity.apply([portal_request])[0]['app'],
                         'executable:/usr/bin/player')
        identity._message(None, FakeDbusMessage(
            SIGNAL, 'org.freedesktop.portal.Request', 'Closed',
            path='/org/freedesktop/portal/desktop/request/1_14896/t'))
        self.assertEqual(identity.apply([portal_request])[0]['app'], '')

    def test_ambiguous_original_requests_never_claim_an_inhibitor(self):
        process = {
            'pid': 1, 'start_time': 2, 'exe': '/usr/bin/player', 'comm': 'player',
            'cgroup': '', 'cmdline': '/usr/bin/player',
        }
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(), resolver=FakeProcessResolver(process))
        original, forwarded, add, reply = self.portal_messages()
        identity._message(None, original)
        duplicate = FakeDbusMessage(
            original.message_type, original.interface, original.member,
            original.args, sender=original.sender, destination=original.destination,
            serial=99)
        identity._message(None, duplicate)
        for message in (forwarded, add, reply):
            identity._message(None, message)
        row = identity.apply([{
            'kind': 'idle', 'app': '', 'reason': 'Playing a game',
            'mode': 'block', 'cookie': 71,
        }])[0]
        self.assertEqual(row['app'], '')
        self.assertIsNotNone(fallback_inhibition_id(row))
        self.assertTrue(any('not uniquely observed' in message
                            for message in identity.drain_diagnostics()))

    def test_unobserved_pid_reused_and_disconnected_requests_keep_fallback(self):
        process = {
            'pid': 1, 'start_time': 2, 'exe': '/usr/bin/player', 'comm': 'player',
            'cgroup': '', 'cmdline': '/usr/bin/player',
        }
        resolver = FakeProcessResolver(process)
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(), resolver=resolver)
        request = {'kind': 'idle', 'app': '', 'reason': 'Playing a game',
                   'mode': 'block', 'cookie': 71}
        self.assertEqual(identity.apply([request])[0]['app'], '')
        original, forwarded, add, reply = self.portal_messages()
        identity._message(None, original)
        resolver.same = False
        identity._message(None, forwarded)
        identity._message(None, add)
        identity._message(None, reply)
        self.assertEqual(identity.apply([request])[0]['app'], '')
        identity._message(None, FakeDbusMessage(
            SIGNAL, 'org.freedesktop.DBus', 'NameOwnerChanged',
            ['ignored', ':1.14896', '']))
        self.assertNotIn(':1.14896', identity.original_requests)

    def test_monitoring_failure_and_powerdevil_restart_degrade_to_fallback(self):
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(FakeMonitorBus(denied=True)))
        self.assertFalse(identity.available)
        self.assertIn('using fallback policy', identity.drain_diagnostics()[0])
        request = {'kind': 'idle', 'app': '', 'reason': 'Playing a game',
                   'mode': 'block', 'cookie': 71}
        self.assertIsNotNone(fallback_inhibition_id(identity.apply([request])[0]))

        process = {
            'pid': 1, 'start_time': 2, 'exe': '/usr/bin/player', 'comm': 'player',
            'cgroup': '', 'cmdline': '/usr/bin/player',
        }
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(), resolver=FakeProcessResolver(process))
        for message in self.portal_messages():
            identity._message(None, message)
        self.assertEqual(identity.apply([request])[0]['app'], 'executable:/usr/bin/player')
        identity._message(None, FakeDbusMessage(
            SIGNAL, 'org.freedesktop.DBus', 'NameOwnerChanged',
            ['org.kde.Solid.PowerManagement.PolicyAgent',
             ':1.powerdevil', ':1.restarted']))
        self.assertEqual(identity.cookies, {})

    def test_monitor_disconnect_does_not_interrupt_normal_inhibitor_polling(self):
        monitor = FakeMonitorBus()
        identity = DbusInhibitorIdentity(
            FakeIdentityBus(), fake_dbus(monitor),
            resolver=FakeProcessResolver(None))

        monitor.lose_connection()

        self.assertFalse(identity.available)
        self.assertIn('disconnected', identity.error)
        self.assertIn('using fallback policy', identity.drain_diagnostics()[0])
        request = {'kind': 'idle', 'app': '', 'reason': 'Playing a game',
                   'mode': 'block', 'cookie': 71}
        self.assertIsNotNone(fallback_inhibition_id(identity.apply([request])[0]))

    def test_process_identity_checks_start_time_and_handles_missing_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory) / '42'
            proc.mkdir()
            fields = ['S', *('1' for _ in range(19))]
            fields[19] = '1234'
            (proc / 'stat').write_text('42 (player) ' + ' '.join(fields) + '\n',
                                       encoding='ascii')
            (proc / 'comm').write_text('player\n', encoding='ascii')
            (proc / 'cmdline').write_bytes(b'/usr/bin/player\0')
            (proc / 'cgroup').write_text('', encoding='ascii')
            (proc / 'exe').symlink_to('/usr/bin/player')
            (proc / 'root').mkdir()
            resolver = ProcessIdentityResolver(
                FakeIdentityBus(process_id=42), fake_dbus(), proc_root=directory)
            first = resolver.resolve(':1.14896')
            self.assertEqual((first['pid'], first['start_time'], first['exe']),
                             (42, 1234, '/usr/bin/player'))
            fields[19] = '9999'
            (proc / 'stat').write_text('42 (player) ' + ' '.join(fields) + '\n',
                                       encoding='ascii')
            self.assertFalse(resolver.still_same_process(first))
            resolver.disconnect(':1.14896')
            self.assertEqual(resolver.cache, {})

            (proc / 'stat').unlink()
            self.assertIsNone(resolver.resolve(':1.14896'))

    def test_steam_manifest_icon_and_stable_desktop_identity_are_cached(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            steam = root / '.local/share/Steam'
            steamapps = steam / 'steamapps'
            cache = steam / 'appcache/librarycache'
            steamapps.mkdir(parents=True)
            cache.mkdir(parents=True)
            manifest = steamapps / 'appmanifest_1086940.acf'
            icon = cache / '1086940_icon.png'
            icon.write_bytes(b'icon')
            process = {
                'pid': 1, 'start_time': 2, 'exe': '/tmp/bg3', 'comm': 'bg3',
                'cgroup': 'app-steam-app1086940-123.scope',
            }
            resolver = ApplicationIdentityResolver(home=root)
            manifest.write_text(
                '"AppState"\n{\n "appid" "1086940"\n'
                ' "name" "Baldur\'s Gate 3"\n}\n',
                encoding='utf-8')
            first = resolver.resolve(process)
            self.assertEqual(first['id'], 'steam:1086940')
            self.assertEqual(first['name'], "Baldur's Gate 3")
            self.assertEqual(first['icon'], str(icon))
            resolver.set_installed_apps([{
                'id': 'steam_app_1086940.desktop', 'name': "Baldur's Gate 3",
                'steam_id': '1086940', 'icon': 'bg3',
            }])
            stable = resolver.resolve({**process, 'pid': 2, 'start_time': 99})
            self.assertEqual(stable['id'], 'steam_app_1086940.desktop')
            self.assertEqual(stable['icon'], 'bg3')

    def test_flatpak_chrome_inhibitor_uses_friendly_display_name(self):
        path = '/app/extra/chrome'
        self.assertEqual(observed_apps([path], []), [{'id': path, 'name': 'Google Chrome'}])
        requests = [{'kind': 'idle', 'app': path, 'reason': 'Blink Wake Lock'}]
        blocker, = matching_inhibitions(requests, [], [], [], True, 'TV')
        self.assertEqual((blocker['app'], blocker['reason']),
                         ('Google Chrome', 'Blink Wake Lock'))
        self.assertEqual(matching_inhibitions(requests, [path], [], [], True, 'TV'), [])

    def test_history_persists_idle_requests_and_maps_installed_apps(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'history.json'
            history = InhibitionHistory(path)
            history.observe([{'kind': 'idle', 'app': 'Player'},
                             {'kind': 'sleep:idle', 'app': 'Steam'},
                             {'kind': 'sleep', 'app': 'Downloader'},
                             {'kind': 'idle', 'app': ''}])
            self.assertEqual(InhibitionHistory(path).names, {'Player', 'Steam'})
            self.assertCountEqual(observed_apps(history.names, [
                {'id': 'player.desktop', 'name': 'Player'}]),
                [{'id': 'player.desktop', 'name': 'Player'}, {'id': 'Steam', 'name': 'Steam'}])
            self.assertEqual(observed_apps({'Player'}, [
                {'id': 'player.desktop', 'name': 'Player', 'launcher_group': 'player.desktop'},
                {'id': 'player-copy.desktop', 'name': 'Player', 'launcher_group': 'player.desktop'},
            ]), [{'id': 'Player', 'name': 'Player', 'launcher_group': 'player.desktop'}])
            path.write_text('broken', encoding='utf-8')
            history = InhibitionHistory(path)
            history.observe([{'kind': 'idle', 'app': 'Other'}])
            self.assertIn('Cannot read', history.error)
            self.assertEqual(path.read_text(encoding='utf-8'), 'broken')

    def test_force_inhibition_follows_open_windows_and_selected_displays(self):
        apps = [{'id': 'player.desktop', 'name': 'Player'}]
        windows = [{'desktop': 'player', 'class': 'player', 'output': 'DP-1'}]
        match = lambda outputs, fresh=True: forced_inhibitions(
            ['player.desktop'], apps, windows, fresh, outputs)
        self.assertEqual(match(['DP-1'])[0]['reason'], 'Force inhibit (window open)')
        self.assertEqual(match(['TV']), [])
        self.assertEqual(match([]), [])
        self.assertTrue(match(['TV'], False)[0]['locationUnknown'])
        windows[0]['output'] = 'unknown'
        self.assertTrue(match(['TV'])[0]['locationUnknown'])
        self.assertEqual(forced_inhibitions(['player.desktop'], apps, [], True, ['TV']), [])
        apps[0]['window_class'] = 'PlayerWindow'
        windows[0] = {'desktop': '', 'class': 'PlayerWindow', 'output': 'TV'}
        self.assertEqual(match(['TV'])[0]['app'], 'Player')
        windows[0] = {'desktop': '', 'class': '', 'output': 'TV'}
        self.assertTrue(match(['TV'])[0]['identityUnknown'])

    def test_history_save_failure_is_reported_and_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'history.json'
            history = InhibitionHistory(path)
            requests = [{'kind': 'idle', 'app': 'Player'}]
            with patch('standby_apps.os.replace', side_effect=OSError('disk full')) as replace:
                history.observe(requests, 0)
                self.assertIn('disk full', history.error)
                history.observe(requests, 1)
                self.assertEqual(replace.call_count, 1)
            history.observe(requests, 11)
            self.assertIsNone(history.error)
            self.assertEqual(InhibitionHistory(path).names, {'Player'})

    def test_resolved_application_details_survive_restart_without_pid_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'history.json'
            history = InhibitionHistory(path)
            history.observe([{
                'kind': 'idle', 'app': 'steam:1086940',
                'reason': 'Playing a game',
                'resolved_identity': {
                    'id': 'steam:1086940', 'name': "Baldur's Gate 3",
                    'steam_id': '1086940', 'icon': 'applications-games',
                },
            }])
            restarted = InhibitionHistory(path)
            self.assertEqual(restarted.names, {'steam:1086940'})
            self.assertEqual(restarted.applications, {
                'steam:1086940': {
                    'id': 'steam:1086940', 'name': "Baldur's Gate 3",
                    'steam_id': '1086940', 'icon': 'applications-games',
                },
            })
            self.assertEqual(observed_apps(
                restarted.names, list(restarted.applications.values()))[0]['name'],
                "Baldur's Gate 3")

    def test_steam_window_matches_selected_game_and_display(self):
        apps = [{'id': 'game.desktop', 'name': 'Game', 'steam_id': '553850',
                 'window_class': 'OtherClass'}]
        window = {'desktop': '', 'class': 'steam_app_553850', 'output': 'TV'}
        match = lambda outputs: forced_inhibitions(
            ['game.desktop'], apps, [window], True, outputs)
        self.assertEqual(match(['TV'])[0]['app'], 'Game')
        self.assertEqual(match(['other']), [])
        window['class'] = 'steam_app_553851'
        self.assertEqual(match(['TV']), [])
        window['class'] = 'OtherClass'
        self.assertEqual(match(['TV'])[0]['app'], 'Game')
        window['class'] = 'steam_app_553850'
        requests = [{'kind': 'idle', 'app': 'game.desktop', 'reason': 'Playing'}]
        self.assertEqual(matching_inhibitions(
            requests, [], apps, [window], True, ['other']), [])
        self.assertFalse(matching_inhibitions(
            requests, [], apps, [window], True, ['TV'])[0]['locationUnknown'])

    def test_fullscreen_apps_match_steam_and_leave_nonfullscreen_out(self):
        game = {'id': 'HELLDIVERS 2.desktop', 'name': 'HELLDIVERS 2',
                'steam_id': '553850'}
        windows = decode_windows(json.dumps([
            {'desktop': 'steam', 'class': 'steam_app_553850', 'output': 'TV',
             'fullscreen': True},
            {'desktop': 'editor', 'class': 'editor', 'output': 'DP-1',
             'fullscreen': False},
            {'desktop': '', 'class': 'other-game', 'output': 'DP-1',
             'fullscreen': True},
            {'desktop': '', 'class': '', 'output': 'TV', 'fullscreen': True},
        ]))
        apps = fullscreen_apps(windows, [game, {'id': 'steam.desktop', 'name': 'Steam'}])
        self.assertEqual(apps, [game, {'id': 'other-game', 'name': 'other-game'}])
        self.assertEqual(forced_inhibitions(
            [game['id']], apps, windows, True, ['TV'])[0]['app'], game['name'])
        self.assertEqual(forced_inhibitions(
            ['other-game'], apps, windows, True, ['DP-1'])[0]['app'], 'other-game')
        with self.assertRaises(ValueError):
            decode_windows('[{"desktop":"","class":"game","output":"TV",'
                           '"fullscreen":"true"}]')

    def test_selected_idle_request_is_scoped_to_display_and_preserves_reason(self):
        requests = [
            {'kind': 'sleep:idle', 'app': 'org.example.Player', 'reason': 'Playing video'},
            {'kind': 'sleep', 'app': 'org.example.Player', 'reason': 'Download'},
            {'kind': 'idle', 'app': 'other', 'reason': 'Ignored'},
        ]
        apps = [{'id': 'org.example.Player.desktop', 'name': 'Player'},
                {'id': 'other.desktop', 'name': 'Other'}]
        windows = decode_windows(json.dumps([
            {'desktop': 'org.example.Player', 'class': 'player', 'output': 'DP-1'}]))
        match = lambda exceptions, display, fresh=True: matching_inhibitions(
            requests, ['other.desktop', *exceptions], apps, windows, fresh, display)
        expected = [{'app': 'org.example.Player', 'reason': 'Playing video',
                     'locationUnknown': False, 'identityUnknown': False}]
        self.assertEqual(match([], 'DP-1'), expected)
        self.assertEqual(match([], 'HDMI-1'), [])
        self.assertEqual(match([], ['HDMI-1', 'DP-1']), expected)
        self.assertEqual(match([], []), [])
        self.assertEqual(match(['org.example.Player.desktop'], 'DP-1'), [])
        self.assertTrue(match([], 'HDMI-1', False)[0]['locationUnknown'])
        self.assertTrue(matching_inhibitions(
            requests, ['other.desktop'], apps, [], True, 'DP-1')[0]['locationUnknown'])

    def test_unidentified_request_blocks_until_its_name_is_excepted(self):
        requests = [{'kind': 'idle', 'app': 'unrecognized', 'reason': 'Playing'}]
        self.assertTrue(matching_inhibitions(
            requests, [], [], [], True, 'TV')[0]['identityUnknown'])
        self.assertEqual(matching_inhibitions(
            requests, ['Unrecognized'], [], [], True, 'TV'), [])

    def test_unnamed_requests_use_structured_persistent_fallback_policies(self):
        request = {
            'kind': 'idle', 'app': '', 'reason': 'Playing a game', 'mode': 'block',
        }
        policy_id = fallback_inhibition_id(request)
        self.assertEqual(fallback_inhibition_details(policy_id), {
            'source': 'powerdevil', 'type': 'idle', 'reason': 'Playing a game',
        })
        self.assertEqual(fallback_policy_apps([policy_id]), [{
            'id': policy_id,
            'name': 'Unknown application',
            'fallback': True,
            'inhibition_source': 'powerdevil',
            'inhibition_type': 'idle',
            'inhibition_reason': 'Playing a game',
        }])
        blocking, allowed = evaluate_inhibitions(
            [request], [], [], [], True, ['TV'])
        self.assertEqual(blocking[0]['app'], 'Unknown application')
        self.assertTrue(blocking[0]['identityUnknown'])
        self.assertEqual(allowed, [])
        self.assertEqual(evaluate_inhibitions(
            [request], [policy_id], [], [], True, ['TV']), ([], [{
                'app': 'Unknown application',
                'reason': 'Playing a game',
                'policyId': policy_id,
                'fallback': True,
                'occurrences': 1,
            }]))
        self.assertNotEqual(
            policy_id, fallback_inhibition_id({**request, 'reason': 'Video'}))
        self.assertNotEqual(
            policy_id, fallback_inhibition_id({**request, 'kind': 'sleep:idle'}))
        self.assertIsNone(fallback_inhibition_id({**request, 'app': 'steam'}))
        self.assertIsNone(fallback_inhibition_details(policy_id + '!'))

    def test_unnamed_duplicates_are_consistent_and_force_wins(self):
        request = {
            'kind': 'idle', 'app': '', 'reason': 'Playing a game', 'mode': 'block',
        }
        policy_id = fallback_inhibition_id(request)
        blocking, allowed = evaluate_inhibitions(
            [request, dict(request)], [], [], [], True, 'TV')
        self.assertEqual(len(blocking), 1)
        self.assertEqual(blocking[0]['occurrences'], 2)
        self.assertEqual(allowed, [])
        self.assertEqual(evaluate_inhibitions(
            [request, dict(request)], [policy_id], [], [], True, 'TV')[1][0]
            ['occurrences'], 2)
        blocking, allowed = evaluate_inhibitions(
            [request], [policy_id], [], [], True, 'TV', [policy_id])
        self.assertEqual(len(blocking), 1)
        self.assertTrue(blocking[0]['forcePolicy'])
        self.assertEqual(allowed, [])

    def test_named_and_unnamed_requests_with_the_same_reason_are_independent(self):
        unnamed = {
            'kind': 'idle', 'app': '', 'reason': 'Playing a game', 'mode': 'block',
        }
        named = {**unnamed, 'app': 'steam'}
        policy_id = fallback_inhibition_id(unnamed)
        apps = [{'id': 'steam.desktop', 'name': 'Steam'}]
        windows = [{'desktop': 'steam', 'class': 'steam', 'output': 'TV'}]
        only_steam_allowed = matching_inhibitions(
            [unnamed, named], ['steam.desktop'], apps, windows, True, 'TV')
        self.assertEqual([item.get('policyId') for item in only_steam_allowed], [policy_id])
        only_unknown_allowed = matching_inhibitions(
            [unnamed, named], [policy_id], apps, windows, True, 'TV')
        self.assertEqual([item['app'] for item in only_unknown_allowed], ['steam'])

    def test_sleep_only_and_malformed_inhibition_data_are_not_idle_blockers(self):
        self.assertEqual(matching_inhibitions([
            {'kind': 'sleep', 'app': '', 'reason': 'Download', 'mode': 'block'},
            {'kind': 'idle', 'app': '', 'reason': None, 'mode': 'block'},
            {'app': '', 'reason': 'Incomplete', 'mode': 'block'},
            'invalid',
        ], [], [], [], True, 'TV'), [])

    def test_exact_powerdevil_response_preserves_unnamed_idle_request(self):
        callbacks = []
        interface = Mock()
        interface.Get.side_effect = lambda *a, **kw: callbacks.append(kw)
        dbus = SimpleNamespace(Interface=lambda *_: interface, DBusException=RuntimeError)
        monitor = PlasmaInhibitions(Mock(), dbus)
        monitor.poll(0)
        callbacks[-1]['reply_handler']([
            ('sleep', 'io.github.ArthurD.NativMix',
             'Keep trusted-LAN remote controller processing available.', 'block', 3),
            ('idle', '', 'Playing a game', 'block', 3),
            ('idle', 'steam', 'Playing a game', 'block', 3),
        ])
        self.assertIsNone(monitor.health(0.1))
        self.assertEqual(len(monitor.requests), 3)
        unknown = matching_inhibitions(
            monitor.requests, [], [], [], True, 'TV')
        self.assertEqual(len(unknown), 2)
        self.assertEqual(unknown[0]['app'], 'Unknown application')
        self.assertEqual(unknown[0]['reason'], 'Playing a game')
        self.assertEqual(unknown[1]['app'], 'steam')

    def test_browser_executable_request_matches_installed_browser_window(self):
        for path, desktop, name, window_class in (
            ('/app/chromium/chrome', 'org.chromium.Chromium', 'Chromium', 'chromium'),
            ('/app/extra/chrome', 'com.google.Chrome', 'Google Chrome', 'google-chrome'),
        ):
            app_id = desktop + '.desktop'
            requests = [{'kind': 'idle', 'app': path, 'reason': 'Video'}]
            apps = [{'id': app_id, 'name': name, 'window_class': window_class}]
            windows = [{'desktop': desktop, 'class': window_class, 'output': 'other'}]
            with self.subTest(path=path):
                self.assertEqual(
                    matching_inhibitions(requests, [], apps, windows, True, 'TV'), [])
                result = matching_inhibitions(requests, [], apps, windows, True, 'other')
                self.assertEqual(len(result), 1)
                self.assertFalse(result[0]['locationUnknown'])
                self.assertFalse(result[0]['identityUnknown'])
                for exceptions in ([path], [app_id]):
                    self.assertEqual(
                        matching_inhibitions(requests, exceptions, apps, windows, True, 'other'), [])

    def test_ambiguous_names_and_unknown_window_outputs_block_safely(self):
        requests = [{'kind': 'idle', 'app': 'Player', 'reason': 'Playing'}]
        apps = [{'id': 'one.desktop', 'name': 'Player'},
                {'id': 'two.desktop', 'name': 'Player'}]
        windows = [{'desktop': 'one', 'class': '', 'output': 'other'}]
        self.assertTrue(matching_inhibitions(
            requests, ['one.desktop'], apps, windows, True, 'TV')[0]['locationUnknown'])
        apps.pop()
        windows[0]['output'] = 'unknown'
        self.assertTrue(matching_inhibitions(
            requests, [], apps, windows, True, 'TV')[0]['locationUnknown'])

    def test_bad_window_snapshot_is_rejected(self):
        with self.assertRaises(ValueError):
            decode_windows('[{"desktop": "foo", "output": "TV"}]')

    def test_async_status_errors_timeout_and_late_reply(self):
        callbacks = []
        interface = Mock()
        interface.Get.side_effect = lambda *a, **kw: callbacks.append(kw)
        dbus = SimpleNamespace(Interface=lambda *_: interface, DBusException=RuntimeError)
        clock = [0]
        monitor = PlasmaInhibitions(Mock(), dbus, clock=lambda: clock[0])
        monitor.poll(0)
        callbacks[-1]['reply_handler']([('idle', 'player', 'Playing', 'block', 1)])
        self.assertIsNone(monitor.health(0))
        self.assertEqual(monitor.requests[0]['reason'], 'Playing')
        monitor.poll(2)
        monitor.poll(11)
        callbacks[1]['reply_handler']([])
        self.assertIn('timed out', monitor.health(11))
        callbacks[-1]['error_handler']('unavailable')
        self.assertIn('unavailable', monitor.health(11))
        clock[0] = 13
        monitor.poll(13)
        callbacks[-1]['reply_handler']([])
        self.assertIsNone(monitor.health(13))

    def test_malformed_powerdevil_entries_fail_closed_without_replacing_requests(self):
        callbacks = []
        interface = Mock()
        interface.Get.side_effect = lambda *a, **kw: callbacks.append(kw)
        dbus = SimpleNamespace(Interface=lambda *_: interface, DBusException=RuntimeError)
        monitor = PlasmaInhibitions(Mock(), dbus)
        monitor.poll(0)
        callbacks[-1]['reply_handler']([
            ('idle', 'player', 'Playing', 'block', 1),
        ])
        valid_requests = list(monitor.requests)
        monitor.poll(2)
        callbacks[-1]['reply_handler']([
            ('idle', '', 'Missing cookie', 'block'),
        ])
        self.assertEqual(monitor.requests, valid_requests)
        self.assertIn('Invalid Plasma inhibition entry', monitor.error)


if __name__ == '__main__':
    unittest.main(verbosity=2)
