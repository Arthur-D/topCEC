"""Hardware-free tests for persistent display connector configuration."""
# SPDX-License-Identifier: GPL-3.0-or-later
import json
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cec-tv'))

from display_connection import (
    BackendCapability, DisplayConnectionAuthentication, DisplayConnectionConflict,
    DisplayConnectionUnsupported, KernelArgumentManager, RpmOstreeBackend,
    display_argument, identify_connector, kernel_arguments, video_arguments,
)


class FakeBackend:
    def __init__(self, active=(), pending=(), *, supported=True, mutable=True,
                 mutate_error=None):
        self.active = list(active)
        self.pending = list(pending)
        self.supported = supported
        self.mutable = mutable
        self.mutate_error = mutate_error
        self.operations = []

    def capability(self):
        return BackendCapability(
            self.supported, self.mutable,
            'Supported' if self.supported else 'Unsupported test host')

    def active_arguments(self):
        return list(self.active)

    def pending_arguments(self):
        return list(self.pending)

    def mutate(self, operation, connector):
        self.operations.append((operation, connector))
        if self.mutate_error:
            raise self.mutate_error
        argument = display_argument(connector)
        if operation == 'append':
            self.pending.append(argument)
        elif operation == 'delete':
            self.pending = [item for item in self.pending if item != argument]


class DisplayConnectionChecks(unittest.TestCase):
    def test_connector_identification_validates_and_rejects_ambiguity(self):
        with tempfile.TemporaryDirectory() as directory:
            drm = Path(directory)
            (drm / 'card1-HDMI-A-2').mkdir()
            self.assertEqual(identify_connector('HDMI-A-2', drm), 'HDMI-A-2')
            self.assertEqual(identify_connector('card1-HDMI-A-2', drm), 'HDMI-A-2')
            with self.assertRaises(ValueError):
                identify_connector('HDMI-A-2;touch /tmp/nope', drm)
            with self.assertRaisesRegex(RuntimeError, 'not found'):
                identify_connector('DP-1', drm)
            (drm / 'card2-HDMI-A-2').mkdir()
            with self.assertRaisesRegex(RuntimeError, 'ambiguous'):
                identify_connector('HDMI-A-2', drm)

    def test_kernel_argument_parser_preserves_unrelated_arguments_and_token_order(self):
        commandline = r'quiet rd.luks=1 video=HDMI-A-2:e video=DP-1:d console="tty 0"'
        self.assertEqual(kernel_arguments(commandline), [
            'quiet', 'rd.luks=1', 'video=HDMI-A-2:e',
            'video=DP-1:d', 'console=tty 0',
        ])
        self.assertEqual(video_arguments(commandline), [
            {'argument': 'video=HDMI-A-2:e',
             'connector': 'HDMI-A-2', 'options': 'e'},
            {'argument': 'video=DP-1:d',
             'connector': 'DP-1', 'options': 'd'},
        ])
        with self.assertRaises(ValueError):
            kernel_arguments('broken="quote')

    def test_active_and_pending_states_distinguish_restart(self):
        argument = display_argument('HDMI-A-2')
        scenarios = (
            ([], [], False, 'disabled'),
            ([argument], [], False, 'disabled-restart-required'),
            ([], [argument], True, 'enabled-restart-required'),
            ([argument], [argument], True, 'enabled'),
        )
        for active, pending, desired, expected in scenarios:
            with self.subTest(active=active, pending=pending):
                manager = KernelArgumentManager(FakeBackend(active, pending))
                self.assertEqual(
                    manager.inspect('HDMI-A-2', desired, False)['state'],
                    expected)

    def test_enable_is_idempotent_and_supports_multiple_displays(self):
        backend = FakeBackend()
        manager = KernelArgumentManager(backend)
        first = manager.change('HDMI-A-2', True, False)
        second = manager.change('HDMI-A-2', True, first['managed'])
        other = manager.change('DP-1', True, False)
        self.assertEqual(backend.operations, [
            ('append', 'HDMI-A-2'), ('append', 'DP-1')])
        self.assertTrue(second['managed'])
        self.assertTrue(other['managed'])
        self.assertEqual(set(backend.pending), {
            display_argument('HDMI-A-2'), display_argument('DP-1')})

    def test_existing_manual_argument_is_recognized_without_claiming_ownership(self):
        argument = display_argument('HDMI-A-2')
        backend = FakeBackend([argument], [argument])
        manager = KernelArgumentManager(backend)
        result = manager.change('HDMI-A-2', True, False)
        self.assertEqual(result, {'operation': None, 'managed': False})
        self.assertEqual(backend.operations, [])
        with self.assertRaisesRegex(DisplayConnectionConflict, 'outside topCEC'):
            manager.change('HDMI-A-2', False, False)

    def test_disable_removes_only_topcec_owned_argument(self):
        argument = display_argument('HDMI-A-2')
        backend = FakeBackend([argument], [argument])
        manager = KernelArgumentManager(backend)
        self.assertEqual(
            manager.change('HDMI-A-2', False, True),
            {'operation': 'delete', 'managed': False})
        self.assertEqual(backend.operations, [('delete', 'HDMI-A-2')])
        self.assertEqual(backend.pending, [])

    def test_duplicate_and_conflicting_arguments_are_not_overwritten(self):
        enabled = display_argument('HDMI-A-2')
        conflicting = 'video=HDMI-A-2:d'
        manager = KernelArgumentManager(FakeBackend(pending=[conflicting]))
        with self.assertRaisesRegex(DisplayConnectionConflict, 'conflicts'):
            manager.change('HDMI-A-2', True, False)
        duplicate = FakeBackend(pending=[enabled, enabled])
        with self.assertRaisesRegex(DisplayConnectionConflict, 'Duplicate'):
            KernelArgumentManager(duplicate).change('HDMI-A-2', False, True)
        self.assertEqual(duplicate.operations, [])
        self.assertEqual(KernelArgumentManager(duplicate).inspect(
            'HDMI-A-2', True, True)['state'], 'conflict')

    def test_unsupported_hosts_and_authentication_failures_are_explicit(self):
        unsupported = FakeBackend(supported=False)
        manager = KernelArgumentManager(unsupported)
        state = manager.inspect('HDMI-A-2', True, False)
        self.assertEqual(state['state'], 'unsupported')
        self.assertEqual(state['capability_message'], 'Unsupported test host')
        with self.assertRaises(DisplayConnectionUnsupported):
            manager.change('HDMI-A-2', True, False)
        read_only = KernelArgumentManager(FakeBackend(mutable=False)).inspect(
            'HDMI-A-2', False, False)
        self.assertFalse(read_only['mutable'])
        self.assertEqual(read_only['capability_message'], 'Supported')
        cancelled = FakeBackend(
            mutate_error=DisplayConnectionAuthentication('cancelled'))
        with self.assertRaises(DisplayConnectionAuthentication):
            KernelArgumentManager(cancelled).change('HDMI-A-2', True, False)

    def test_rpm_ostree_backend_uses_argument_arrays_and_polkit_helper(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            booted = root / 'booted'
            cmdline = root / 'cmdline'
            rpm = root / 'rpm-ostree'
            pkexec = root / 'pkexec'
            helper = root / 'helper'
            for path in (booted, cmdline, rpm, pkexec, helper):
                path.touch()
            cmdline.write_text('quiet video=HDMI-A-2:e\n')
            runner = Mock(side_effect=[
                SimpleNamespace(returncode=0, stdout='quiet video=HDMI-A-2:e\n',
                                stderr=''),
                SimpleNamespace(returncode=127, stdout='', stderr='Not authorized'),
            ])
            backend = RpmOstreeBackend(
                rpm_ostree=str(rpm), pkexec=str(pkexec), helper=str(helper),
                ostree_booted=booted, proc_cmdline=cmdline, run=runner)
            self.assertEqual(backend.pending_arguments(), [
                'quiet', 'video=HDMI-A-2:e'])
            with self.assertRaises(DisplayConnectionAuthentication):
                backend.mutate('delete', 'HDMI-A-2')
            self.assertEqual(runner.call_args.args[0], [
                str(pkexec), str(helper), 'delete', 'HDMI-A-2'])
            self.assertNotIn('shell', runner.call_args.kwargs)

    def test_helper_rejects_unvalidated_input_before_privileged_command(self):
        with patch('sys.argv', [
                    'topcec-kargs-helper.py', 'delete',
                    'HDMI-A-2;rm -rf /']), \
                self.assertRaises(ValueError):
            runpy.run_path(
                str(ROOT / 'cec-tv/topcec-kargs-helper.py'),
                run_name='helper_test')['main']()


if __name__ == '__main__':
    unittest.main(verbosity=2)
