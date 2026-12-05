# SPDX-License-Identifier: GPL-3.0-or-later
"""Safe discovery and management of persistent DRM connector availability."""
from dataclasses import dataclass
from pathlib import Path
import re
import shlex
import subprocess


CONNECTOR_PATTERN = re.compile(r'[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*-\d+')
CARD_CONNECTOR_PATTERN = re.compile(r'card\d+-(.+)')
VIDEO_ARGUMENT_PATTERN = re.compile(r'([^:,\s]+):(.+)')


class DisplayConnectionError(RuntimeError):
    """The requested display connection operation cannot be completed safely."""


class DisplayConnectionUnsupported(DisplayConnectionError):
    pass


class DisplayConnectionConflict(DisplayConnectionError):
    pass


class DisplayConnectionAuthentication(DisplayConnectionError):
    pass


def validate_connector(connector):
    if not isinstance(connector, str) or not CONNECTOR_PATTERN.fullmatch(connector):
        raise ValueError(f'Invalid DRM connector name: {connector!r}')
    return connector


def normalize_connector(output_name):
    if not isinstance(output_name, str):
        raise ValueError('Display output name must be a string')
    match = CARD_CONNECTOR_PATTERN.fullmatch(output_name)
    connector = match.group(1) if match else output_name
    return validate_connector(connector)


def identify_connector(output_name, drm_directory='/sys/class/drm'):
    connector = normalize_connector(output_name)
    try:
        entries = [
            entry for entry in Path(drm_directory).iterdir()
            if entry.is_dir() and re.fullmatch(
                rf'card\d+-{re.escape(connector)}', entry.name)
        ]
    except OSError as error:
        raise DisplayConnectionError(
            f'Could not inspect DRM connectors: {error}') from error
    if not entries:
        raise DisplayConnectionError(
            f'DRM connector {connector!r} was not found for display {output_name!r}.')
    if len(entries) != 1:
        raise DisplayConnectionError(
            f'DRM connector {connector!r} is ambiguous across multiple graphics devices.')
    return connector


def kernel_arguments(value):
    if isinstance(value, str):
        try:
            return shlex.split(value)
        except ValueError as error:
            raise ValueError('Cannot parse kernel arguments: ' + str(error)) from error
    if not isinstance(value, (list, tuple)) or any(
            not isinstance(argument, str) for argument in value):
        raise ValueError('Kernel arguments must be a string or an array of strings')
    return list(value)


def video_arguments(value):
    entries = []
    for argument in kernel_arguments(value):
        if not argument.startswith('video='):
            continue
        specification = argument[len('video='):]
        for component in specification.split(','):
            match = VIDEO_ARGUMENT_PATTERN.fullmatch(component)
            if not match:
                continue
            connector, options = match.groups()
            try:
                validate_connector(connector)
            except ValueError:
                continue
            entries.append({
                'argument': argument,
                'connector': connector,
                'options': options,
            })
    return entries


def connector_video_arguments(value, connector):
    validate_connector(connector)
    return [entry for entry in video_arguments(value)
            if entry['connector'] == connector]


def display_argument(connector):
    return f'video={validate_connector(connector)}:e'


@dataclass(frozen=True)
class BackendCapability:
    supported: bool
    mutable: bool
    message: str


@dataclass(frozen=True)
class KernelArgumentSnapshot:
    active: object
    pending: object
    active_error: object = None
    pending_error: object = None


class RpmOstreeBackend:
    name = 'rpm-ostree'

    def __init__(self, *, rpm_ostree='/usr/bin/rpm-ostree',
                 pkexec='/usr/bin/pkexec',
                 ostree_booted='/run/ostree-booted',
                 proc_cmdline='/proc/cmdline', run=subprocess.run):
        self.rpm_ostree = rpm_ostree
        self.pkexec = pkexec
        self.ostree_booted = Path(ostree_booted)
        self.proc_cmdline = Path(proc_cmdline)
        self.run = run

    def capability(self):
        if not self.ostree_booted.exists():
            return BackendCapability(
                False, False, 'This system is not booted through ostree; persistent '
                'display connector arguments are unavailable.')
        if not self.rpm_ostree or not Path(self.rpm_ostree).exists():
            return BackendCapability(
                False, False, 'rpm-ostree is required but was not found on the host.')
        if not self.pkexec or not Path(self.pkexec).exists():
            return BackendCapability(
                True, False, 'Polkit privilege escalation (pkexec) is unavailable; '
                'display connector status can still be read.')
        return BackendCapability(
            True, True, 'Persistent kernel arguments can be managed with rpm-ostree.')

    def active_arguments(self):
        try:
            return kernel_arguments(self.proc_cmdline.read_text(encoding='utf-8'))
        except (OSError, UnicodeError, ValueError) as error:
            raise DisplayConnectionError(
                'Cannot read the active kernel command line: ' + str(error)) from error

    def pending_arguments(self):
        capability = self.capability()
        if not capability.supported:
            raise DisplayConnectionUnsupported(capability.message)
        try:
            result = self.run(
                [self.rpm_ostree, 'kargs'], capture_output=True, text=True,
                timeout=15)
        except (OSError, subprocess.SubprocessError) as error:
            raise DisplayConnectionError(
                'Could not read rpm-ostree kernel arguments: ' + str(error)) from error
        if result.returncode:
            message = (result.stderr or result.stdout or '').strip()
            raise DisplayConnectionError(
                'rpm-ostree could not read persistent kernel arguments'
                + (': ' + message if message else '.'))
        try:
            return kernel_arguments(result.stdout)
        except ValueError as error:
            raise DisplayConnectionError(str(error)) from error

    def mutate(self, operation, connector):
        validate_connector(connector)
        if operation not in ('append', 'delete'):
            raise ValueError('Unsupported kernel argument operation')
        capability = self.capability()
        if not capability.mutable:
            raise DisplayConnectionUnsupported(capability.message)
        argument = f'--{operation}={display_argument(connector)}'
        try:
            result = self.run(
                [self.pkexec, self.rpm_ostree, 'kargs', argument],
                capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired as error:
            raise DisplayConnectionError(
                'Administrator authentication or rpm-ostree timed out; no success '
                'was reported.') from error
        except OSError as error:
            raise DisplayConnectionError(
                'Could not start the Polkit rpm-ostree command: ' + str(error)) from error
        if result.returncode:
            message = (result.stderr or result.stdout or '').strip()
            lowered = message.lower()
            if (result.returncode == 126
                    or 'not authorized' in lowered
                    or 'dismissed' in lowered
                    or 'authentication' in lowered
                    or 'cancelled' in lowered
                    or 'canceled' in lowered):
                raise DisplayConnectionAuthentication(
                    'Administrator authentication was cancelled or not authorized. '
                    'No change was confirmed.')
            raise DisplayConnectionError(
                'The privileged display connector change failed'
                + (': ' + message if message else '.'))


class KernelArgumentManager:
    def __init__(self, backend=None):
        self.backend = backend or RpmOstreeBackend()

    @staticmethod
    def _counts(arguments, connector):
        entries = connector_video_arguments(arguments, connector)
        enabled = [entry for entry in entries if entry['options'] == 'e']
        expected = display_argument(connector)
        conflicting = [
            entry for entry in entries
            if entry['options'] != 'e' or entry['argument'] != expected
        ]
        return entries, enabled, conflicting

    def snapshot(self):
        capability = self.backend.capability()
        if not capability.supported:
            raise DisplayConnectionUnsupported(capability.message)
        return self.backend.active_arguments(), self.backend.pending_arguments()

    def status_snapshot(self):
        capability = self.backend.capability()
        if not capability.supported:
            raise DisplayConnectionUnsupported(capability.message)
        try:
            active = self.backend.active_arguments()
            active_error = None
        except DisplayConnectionError as error:
            active = None
            active_error = str(error)
        try:
            pending = self.backend.pending_arguments()
            pending_error = None
        except DisplayConnectionError as error:
            pending = None
            pending_error = str(error)
        return KernelArgumentSnapshot(
            active, pending, active_error, pending_error)

    @staticmethod
    def _snapshot_parts(snapshot):
        if isinstance(snapshot, KernelArgumentSnapshot):
            return (
                snapshot.active, snapshot.pending,
                snapshot.active_error, snapshot.pending_error,
            )
        if snapshot is None:
            return None, None, None, None
        active, pending = snapshot
        return active, pending, None, None

    def inspect(self, connector, desired, managed, snapshot=None):
        validate_connector(connector)
        if type(desired) is not bool or type(managed) is not bool:
            raise ValueError('Desired and managed states must be booleans')
        capability = self.backend.capability()
        if not capability.supported:
            return {
                'connector': connector, 'desired': desired, 'managed': managed,
                'state': 'unsupported', 'active': False, 'pending': False,
                'active_known': False, 'pending_known': False,
                'external': False, 'restart_required': None,
                'mutable': False, 'capability_message': capability.message,
                'message': capability.message,
            }
        if snapshot is None:
            snapshot = self.status_snapshot()
        active, pending, active_error, pending_error = self._snapshot_parts(snapshot)
        active_known = active is not None
        pending_known = pending is not None
        active_entries = active_enabled = active_conflicts = []
        pending_entries = pending_enabled = pending_conflicts = []
        if active_known:
            active_entries, active_enabled, active_conflicts = self._counts(
                active, connector)
        if pending_known:
            pending_entries, pending_enabled, pending_conflicts = self._counts(
                pending, connector)
        duplicate = len(active_enabled) > 1 or len(pending_enabled) > 1
        conflict = duplicate or len(active_conflicts) + len(pending_conflicts) > 0
        active_enabled_state = (
            bool(active_enabled) and not active_conflicts if active_known else False)
        pending_enabled_state = (
            bool(pending_enabled) and not pending_conflicts if pending_known else False)
        enabled_known = (active_enabled_state or pending_enabled_state)
        external = enabled_known and not managed
        actual_managed = enabled_known and managed
        restart_required = (
            active_enabled_state != pending_enabled_state
            if active_known and pending_known and not conflict else None)

        if conflict:
            state = 'conflict'
            message = (
                'Another, duplicate, or malformed video argument configures this '
                'connector. topCEC did not overwrite it.')
        elif active_error or pending_error:
            state = 'unknown'
            errors = list(filter(None, (active_error, pending_error)))
            message = 'Kernel argument status is unavailable: ' + '; '.join(errors)
        elif pending_enabled_state:
            state = 'enabled' if active_enabled_state else 'enabled-restart-required'
            if active_enabled_state:
                message = ('Enabled and active'
                           + (' (configured outside topCEC).' if external else '.'))
            else:
                message = 'Enabled — restart required'
                if external:
                    message += ' (configured outside topCEC).'
                else:
                    message += '.'
        elif active_enabled_state:
            state = 'disabled-restart-required'
            message = (
                'Disabled for the next boot — restart required to remove the '
                'currently active argument.')
        else:
            state = 'disabled'
            message = 'Disabled.'
        if not active_known and not pending_known and not (active_error or pending_error):
            return {
                'connector': connector, 'desired': desired, 'managed': managed,
                'state': 'unknown', 'active': False, 'pending': False,
                'active_known': False, 'pending_known': False,
                'external': False, 'restart_required': None,
                'mutable': False, 'capability_message': capability.message,
                'message': 'Kernel argument status is unavailable.',
            }
        return {
            'connector': connector, 'desired': desired,
            'managed': actual_managed, 'external': external,
            'state': state,
            'active': active_enabled_state, 'pending': pending_enabled_state,
            'active_known': active_known, 'pending_known': pending_known,
            'restart_required': restart_required,
            'mutable': (capability.mutable
                        and active_known and pending_known and not conflict
                        and not active_error and not pending_error),
            'capability_message': capability.message, 'message': message,
        }

    def change(self, connector, desired, managed, allow_external_removal=False):
        connector = validate_connector(connector)
        if (type(desired) is not bool or type(managed) is not bool
                or type(allow_external_removal) is not bool):
            raise ValueError(
                'Desired, managed, and external removal states must be booleans')
        if desired and allow_external_removal:
            raise ValueError(
                'External removal confirmation is only valid when disabling')
        capability = self.backend.capability()
        if not capability.supported:
            raise DisplayConnectionUnsupported(capability.message)
        active, pending = self.snapshot()
        pending_entries, pending_enabled, pending_conflicts = self._counts(
            pending, connector)
        _, active_enabled, active_conflicts = self._counts(active, connector)

        if desired:
            if len(pending_enabled) > 1 or pending_conflicts:
                raise DisplayConnectionConflict(
                    'Existing connector-specific video configuration conflicts '
                    'with topCEC; it was not overwritten.')
            if pending_enabled:
                return {'operation': None, 'managed': managed and desired}
            if active_conflicts:
                raise DisplayConnectionConflict(
                    'The active boot has conflicting connector-specific video configuration; '
                    'topCEC did not overwrite it.')
            if not capability.mutable:
                raise DisplayConnectionUnsupported(capability.message)
            self.backend.mutate('append', connector)
            self._verify_change(connector, enabled=True)
            return {'operation': 'append', 'managed': True}

        if pending_enabled:
            if (len(pending_enabled) > 1 or len(active_enabled) > 1):
                raise DisplayConnectionConflict(
                    'Duplicate connector arguments exist in the kernel configuration; '
                    'topCEC did not remove any of them.')
            if pending_conflicts or active_conflicts:
                raise DisplayConnectionConflict(
                    'Existing connector-specific video configuration conflicts '
                    'with removal; topCEC did not modify it.')
            if not managed and not allow_external_removal:
                raise DisplayConnectionConflict(
                    'The connector argument was configured outside topCEC. '
                    'Explicit confirmation is required before removing it.')
            if not capability.mutable:
                raise DisplayConnectionUnsupported(capability.message)
            self.backend.mutate('delete', connector)
            self._verify_change(connector, enabled=False)
            return {'operation': 'delete', 'managed': False}
        return {'operation': None, 'managed': False}

    def _verify_change(self, connector, enabled):
        pending = self.backend.pending_arguments()
        _entries, exact, conflicts = self._counts(pending, connector)
        valid = len(exact) == (1 if enabled else 0) and not conflicts
        if not valid:
            raise DisplayConnectionError(
                'rpm-ostree did not contain the expected pending kernel argument '
                'after the change. The result remains unconfirmed.')
