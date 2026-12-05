# SPDX-License-Identifier: GPL-3.0-or-later
"""Safe discovery and management of persistent DRM connector availability."""
from dataclasses import dataclass
from pathlib import Path
import re
import shlex
import shutil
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


class RpmOstreeBackend:
    name = 'rpm-ostree'

    def __init__(self, *, rpm_ostree=None, pkexec=None, helper=None,
                 ostree_booted='/run/ostree-booted',
                 proc_cmdline='/proc/cmdline', run=subprocess.run):
        self.rpm_ostree = rpm_ostree or shutil.which('rpm-ostree')
        self.pkexec = pkexec or shutil.which('pkexec')
        self.helper = helper or '/usr/libexec/topcec/topcec-kargs-helper'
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
                'the display connector configuration cannot be changed.')
        if not Path(self.helper).is_file():
            return BackendCapability(
                True, False, 'The topCEC privileged host helper is not installed. '
                'Install the host RPM and restart topcec.service.')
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
        capability = self.capability()
        if not capability.mutable:
            raise DisplayConnectionUnsupported(capability.message)
        validate_connector(connector)
        if operation not in ('append', 'delete'):
            raise ValueError('Unsupported kernel argument operation')
        try:
            result = self.run(
                [self.pkexec, self.helper, operation, connector],
                capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired as error:
            raise DisplayConnectionError(
                'Administrator authentication or rpm-ostree timed out; no success '
                'was reported.') from error
        except OSError as error:
            raise DisplayConnectionError(
                'Could not start the privileged host helper: ' + str(error)) from error
        if result.returncode:
            message = (result.stderr or result.stdout or '').strip()
            lowered = message.lower()
            if (result.returncode in (126, 127)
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
        conflicting = [entry for entry in entries if entry['options'] != 'e']
        return entries, enabled, conflicting

    def snapshot(self):
        capability = self.backend.capability()
        if not capability.supported:
            raise DisplayConnectionUnsupported(capability.message)
        return self.backend.active_arguments(), self.backend.pending_arguments()

    def inspect(self, connector, desired, managed, snapshot=None):
        validate_connector(connector)
        if type(desired) is not bool or type(managed) is not bool:
            raise ValueError('Desired and managed states must be booleans')
        capability = self.backend.capability()
        if not capability.supported:
            return {
                'connector': connector, 'desired': desired, 'managed': managed,
                'state': 'unsupported', 'active': False, 'pending': False,
                'mutable': False, 'capability_message': capability.message,
                'message': capability.message,
            }
        try:
            active, pending = snapshot or self.snapshot()
        except DisplayConnectionError as error:
            return {
                'connector': connector, 'desired': desired, 'managed': managed,
                'state': 'error', 'active': False, 'pending': False,
                'mutable': capability.mutable,
                'capability_message': capability.message, 'message': str(error),
            }
        active_entries, active_enabled, active_conflicts = self._counts(
            active, connector)
        pending_entries, pending_enabled, pending_conflicts = self._counts(
            pending, connector)
        exact = len(active_enabled) == 1 and len(pending_enabled) == 1
        duplicate = len(active_enabled) > 1 or len(pending_enabled) > 1
        conflict = duplicate or len(active_conflicts) + len(pending_conflicts) > 0
        if conflict and (desired or len(pending_enabled) > 0):
            state = 'conflict'
            message = (
                'Another or malformed video argument already configures this connector. '
                'topCEC did not overwrite it.')
        elif desired:
            if exact:
                state = 'enabled'
                message = 'Enabled and active.'
            elif pending_enabled:
                state = 'enabled-restart-required'
                message = 'Enabled — restart required.'
            elif active_enabled:
                state = 'enabled-restart-required'
                message = (
                    'Enabled in the current boot but not in the pending boot configuration.')
            else:
                state = 'conflict' if active_entries or pending_entries else 'error'
                message = (
                    'The requested connector argument is absent from the pending configuration.'
                    if state == 'error' else
                    'Another video argument configures this connector.')
        else:
            if pending_enabled and not managed:
                state = 'conflict'
                message = (
                    'The enabled argument is configured outside topCEC and was not removed.')
            elif active_enabled:
                state = 'disabled-restart-required'
                message = 'Disabled — restart required.'
            else:
                state = 'disabled'
                message = 'Disabled.'
        return {
            'connector': connector, 'desired': desired, 'managed': managed,
            'state': state,
            'active': len(active_enabled) == 1 and not active_conflicts,
            'pending': len(pending_enabled) == 1 and not pending_conflicts,
            'mutable': capability.mutable,
            'capability_message': capability.message, 'message': message,
        }

    def change(self, connector, desired, managed):
        connector = validate_connector(connector)
        if type(desired) is not bool or type(managed) is not bool:
            raise ValueError('Desired and managed states must be booleans')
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
            if len(pending_enabled) > 1:
                raise DisplayConnectionConflict(
                    'Duplicate connector arguments exist in the pending configuration; '
                    'topCEC did not remove any of them.')
            if not managed:
                raise DisplayConnectionConflict(
                    'The connector argument was configured outside topCEC and will not be removed.')
            if not capability.mutable:
                raise DisplayConnectionUnsupported(capability.message)
            self.backend.mutate('delete', connector)
            self._verify_change(connector, enabled=False)
            return {'operation': 'delete', 'managed': False}
        return {'operation': None, 'managed': False}

    def _verify_change(self, connector, enabled):
        _active, pending = self.snapshot()
        _entries, exact, conflicts = self._counts(pending, connector)
        valid = len(exact) == (1 if enabled else 0) and not conflicts
        if not valid:
            raise DisplayConnectionError(
                'rpm-ostree did not contain the expected pending kernel argument '
                'after the change. The result remains unconfirmed.')
