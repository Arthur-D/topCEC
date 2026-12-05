"""Hardware-free tests for persistent display connector configuration."""
# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cec-tv'))

from display_connection import (
    BackendCapability, DisplayConnectionAuthentication, DisplayConnectionConflict,
    DisplayConnectionError, DisplayConnectionUnsupported, KernelArgumentManager,
    RpmOstreeBackend,
    display_argument, identify_connector, kernel_arguments, video_arguments,
)


class FakeBackend:
    def __init__(self, active=(), pending=(), *, supported=True, mutable=True,
                 mutate_error=None, active_error=None, pending_error=None,
                 apply_mutation=True):
        self.active = list(active)
        self.pending = list(pending)
        self.supported = supported
        self.mutable = mutable
        self.mutate_error = mutate_error
        self.active_error = active_error
        self.pending_error = pending_error
        self.apply_mutation = apply_mutation
        self.operations = []

    def capability(self):
        return BackendCapability(
            self.supported, self.mutable,
            'Supported' if self.supported else 'Unsupported test host')

    def active_arguments(self):
        if self.active_error:
            raise self.active_error
        return list(self.active)

    def pending_arguments(self):
        if self.pending_error:
            raise self.pending_error
        return list(self.pending)

    def mutate(self, operation, connector):
        self.operations.append((operation, connector))
        if self.mutate_error:
            raise self.mutate_error
        if not self.apply_mutation:
            return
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
        state = manager.inspect('HDMI-A-2', False, False)
        self.assertEqual(state['state'], 'enabled')
        self.assertTrue(state['external'])
        self.assertFalse(state['managed'])
        result = manager.change('HDMI-A-2', True, False)
        self.assertEqual(result, {'operation': None, 'managed': False})
        self.assertEqual(backend.operations, [])
        with self.assertRaisesRegex(DisplayConnectionConflict, 'outside topCEC'):
            manager.change('HDMI-A-2', False, False)

    def test_external_argument_requires_explicit_removal_confirmation(self):
        argument = display_argument('HDMI-A-2')
        unrelated = 'quiet'
        backend = FakeBackend([argument, unrelated], [argument, unrelated])
        manager = KernelArgumentManager(backend)
        state = manager.inspect('HDMI-A-2', False, False)
        self.assertTrue(state['external'])
        self.assertTrue(state['mutable'])
        with self.assertRaisesRegex(
                DisplayConnectionConflict, 'Explicit confirmation'):
            manager.change('HDMI-A-2', False, False)
        self.assertEqual(backend.operations, [])
        self.assertEqual(
            manager.change('HDMI-A-2', False, False, True),
            {'operation': 'delete', 'managed': False})
        self.assertEqual(backend.operations, [('delete', 'HDMI-A-2')])
        self.assertEqual(backend.pending, [unrelated])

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
        combined = FakeBackend(pending=[
            'quiet', 'video=HDMI-A-2:e,DP-1:e'])
        with self.assertRaisesRegex(DisplayConnectionConflict, 'conflicts'):
            KernelArgumentManager(combined).change(
                'HDMI-A-2', False, False, True)
        self.assertEqual(combined.operations, [])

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

    def test_status_reads_are_independent_and_do_not_require_pkexec(self):
        backend = FakeBackend(
            pending=[display_argument('HDMI-A-2')], mutable=False,
            active_error=DisplayConnectionError('/proc/cmdline unavailable'))
        state = KernelArgumentManager(backend).inspect(
            'HDMI-A-2', False, False)
        self.assertEqual(state['state'], 'unknown')
        self.assertFalse(state['active_known'])
        self.assertTrue(state['pending_known'])
        self.assertTrue(state['pending'])
        self.assertFalse(state['mutable'])
        self.assertIn('/proc/cmdline unavailable', state['message'])

    def test_failed_pending_read_is_not_reported_as_disabled(self):
        backend = FakeBackend(
            pending_error=DisplayConnectionError('rpm-ostree read failed'))
        state = KernelArgumentManager(backend).inspect(
            'HDMI-A-2', False, False)
        self.assertEqual(state['state'], 'unknown')
        self.assertTrue(state['active_known'])
        self.assertFalse(state['pending_known'])
        self.assertIn('rpm-ostree read failed', state['message'])

    def test_rpm_ostree_backend_uses_direct_absolute_polkit_command(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            booted = root / 'booted'
            cmdline = root / 'cmdline'
            rpm = root / 'rpm-ostree'
            pkexec = root / 'pkexec'
            for path in (booted, cmdline, rpm, pkexec):
                path.touch()
            cmdline.write_text('quiet video=HDMI-A-2:e\n')
            runner = Mock(side_effect=[
                SimpleNamespace(returncode=0, stdout='quiet video=HDMI-A-2:e\n',
                                stderr=''),
                SimpleNamespace(returncode=0, stdout='', stderr=''),
            ])
            backend = RpmOstreeBackend(
                rpm_ostree=str(rpm), pkexec=str(pkexec),
                ostree_booted=booted, proc_cmdline=cmdline, run=runner)
            self.assertFalse(
                (root / 'topcec-kargs-helper').exists(),
                'The obsolete helper must not be needed')
            self.assertEqual(backend.pending_arguments(), [
                'quiet', 'video=HDMI-A-2:e'])
            backend.mutate('delete', 'HDMI-A-2')
            self.assertEqual(runner.call_args.args[0], [
                str(pkexec), str(rpm), 'kargs',
                '--delete=video=HDMI-A-2:e'])
            self.assertNotIn('shell', runner.call_args.kwargs)

    def test_pkexec_absence_does_not_prevent_unprivileged_status_reads(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            booted = root / 'booted'
            cmdline = root / 'cmdline'
            rpm = root / 'rpm-ostree'
            for path in (booted, rpm):
                path.touch()
            cmdline.write_text('quiet\n')
            runner = Mock(return_value=SimpleNamespace(
                returncode=0, stdout='quiet video=HDMI-A-2:e\n', stderr=''))
            backend = RpmOstreeBackend(
                rpm_ostree=str(rpm), pkexec=None, ostree_booted=booted,
                proc_cmdline=cmdline, run=runner)
            capability = backend.capability()
            self.assertTrue(capability.supported)
            self.assertFalse(capability.mutable)
            self.assertEqual(backend.pending_arguments(), [
                'quiet', 'video=HDMI-A-2:e'])
            runner.assert_called_once()

    def test_direct_command_rejects_invalid_input_before_pkexec(self):
        runner = Mock()
        backend = RpmOstreeBackend(run=runner)
        for operation, connector in (
                ('append', 'HDMI-A-2;rm -rf /'),
                ('replace', 'HDMI-A-2')):
            with self.subTest(operation=operation, connector=connector), \
                    self.assertRaises(ValueError):
                backend.mutate(operation, connector)
        runner.assert_not_called()

    def test_direct_command_cancellation_timeout_and_failure_are_explicit(self):
        cases = (
            (SimpleNamespace(returncode=126, stdout='', stderr='Dismissed'),
             DisplayConnectionAuthentication),
            (subprocess.TimeoutExpired(['/usr/bin/pkexec'], 120),
             DisplayConnectionError),
            (SimpleNamespace(returncode=1, stdout='', stderr='rpm-ostree failed'),
             DisplayConnectionError),
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            booted = root / 'booted'
            rpm = root / 'rpm-ostree'
            pkexec = root / 'pkexec'
            for path in (booted, rpm, pkexec):
                path.touch()
            for result, error_type in cases:
                with self.subTest(error_type=error_type):
                    runner = Mock(
                        side_effect=result
                        if isinstance(result, Exception) else None,
                        return_value=result
                        if not isinstance(result, Exception) else None)
                    backend = RpmOstreeBackend(
                        rpm_ostree=str(rpm), pkexec=str(pkexec),
                        ostree_booted=booted, run=runner)
                    with self.assertRaises(error_type):
                        backend.mutate('append', 'HDMI-A-2')

    def test_failed_or_unverified_modification_is_not_reported_as_success(self):
        argument = display_argument('HDMI-A-2')
        failed = FakeBackend(
            mutate_error=DisplayConnectionError('rpm-ostree failed'))
        with self.assertRaisesRegex(DisplayConnectionError, 'failed'):
            KernelArgumentManager(failed).change('HDMI-A-2', True, False)

        unverified = FakeBackend(apply_mutation=False)
        with self.assertRaisesRegex(DisplayConnectionError, 'unconfirmed'):
            KernelArgumentManager(unverified).change(
                'HDMI-A-2', True, False)

        retained = FakeBackend([argument], [argument], apply_mutation=False)
        with self.assertRaisesRegex(DisplayConnectionError, 'unconfirmed'):
            KernelArgumentManager(retained).change(
                'HDMI-A-2', False, True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
