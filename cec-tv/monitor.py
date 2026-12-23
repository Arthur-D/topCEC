#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""TV activity monitor with opt-in real CEC. Default remains simulation.
--cec enables actual power commands, requires fresh KWin snapshots and stops on
adapter failures. Use start-cec-live.fish to exclude the old idle controller.
"""
import argparse
from collections import Counter
import grp
import json
import math
import os
import pwd
import re
import selectors
import shlex
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from activity_policy import ActivityPolicy, DEFAULT_TIMEOUT
from cec_power_state import CecPowerStateMachine
from configuration import (
    DEFAULT_CONFIG, SCHEMA_VERSION, default_config_path, load_config, merge_cli, save_config,
    validate_config, mouse_outputs,
)
from display_connection import (
    DisplayConnectionError, KernelArgumentManager, identify_connector, validate_connector,
    video_arguments,
)
from firefox_media import (PIP_CAPTION, FirefoxPiPScan, FirefoxWebExtensionProvider,
                           is_firefox_executable, scan_firefox_pip)
from chromium_media import BROWSERS, ChromiumMedia, browser_key, metadata_browser
from standby_apps import (InhibitionHistory, PlasmaInhibitions, decode_windows,
                          evaluate_inhibitions, fallback_inhibition_id,
                          fallback_policy_apps, forced_inhibitions, fullscreen_apps,
                          is_screen_inhibition,
                          merge_application_records, observed_apps)
from providers import ActivityProvider as ActivityProviderContract
from providers import CecBackend, MediaProvider as MediaProviderContract

TARGET = DEFAULT_CONFIG['target_output']
TIMEOUT = DEFAULT_TIMEOUT
SCAN_INTERVAL = 2.0
SCAN_TIMEOUT = 5.0
SCAN_MAX_AGE = 8.0


def log(message):
    print(time.strftime('[%H:%M:%S]'), message, flush=True)


class PointerSuppressionLog:
    SUMMARY_INTERVAL = 60.0
    MAX_ENTRIES = 16
    OVERFLOW_KEY = ('overflow',)

    def __init__(self, emit, clock=None, max_entries=None):
        self.emit = emit
        self.clock = clock or time.monotonic
        self.max_entries = max_entries or self.MAX_ENTRIES
        self.entries = {}

    def clear(self):
        self.entries.clear()

    @staticmethod
    def _summary(detail, count):
        return (
            f"KWin pointer suppression summary: {count} additional reports suppressed "
            f"in the last 60 seconds; {detail}")

    def suppress(self, report_kind, destination, reason, identity, source, message,
                 group_reason=None):
        now = self.clock()
        key = (report_kind, destination, group_reason or reason, identity)
        for stale_key, entry in list(self.entries.items()):
            if (stale_key != key
                    and now - entry['last_seen'] >= self.SUMMARY_INTERVAL):
                del self.entries[stale_key]
        entry = self.entries.get(key)

        if (entry is None
                and (self.OVERFLOW_KEY in self.entries
                     or len(self.entries) >= self.max_entries - 1)):
            key = self.OVERFLOW_KEY
            entry = self.entries.get(key)

        detail = (
            f"report {report_kind}; output {destination}; {reason}; {source}"
        )
        if entry is None:
            self.entries[key] = {
                'last_summary': now,
                'last_seen': now,
                'count': 0,
                'detail': detail,
            }
            self.emit(message)
            return

        entry['last_seen'] = now
        entry['count'] += 1
        entry['detail'] = (
            'mixed conditions; latest: ' + detail
            if key == self.OVERFLOW_KEY else detail)
        if now - entry['last_summary'] >= self.SUMMARY_INTERVAL:
            self.emit(self._summary(entry['detail'], entry['count']))
            entry['last_summary'] = now
            entry['count'] = 0


def browser_setup(request):
    if not isinstance(request, dict) or set(request) != {
            'browser', 'flatpak', 'extension_id', 'grant_access'}:
        raise ValueError('Invalid browser setup request')
    browser, flatpak = request['browser'], request['flatpak']
    extension_id, grant_access = request['extension_id'], request['grant_access']
    if (not isinstance(browser, str) or (browser not in BROWSERS and browser != 'firefox')
            or type(flatpak) is not bool or type(grant_access) is not bool
            or not isinstance(extension_id, str)
            or (extension_id and not re.fullmatch('[a-p]{32}', extension_id))
            or (grant_access and (not flatpak or not extension_id))):
        raise ValueError('Invalid browser setup options or extension ID')
    if browser == 'firefox':
        if extension_id or grant_access:
            raise ValueError('Firefox does not use a Chromium extension ID or Flatpak grant')
        extension = Path(__file__).resolve().parent.parent / 'firefox-extension'
        if not extension.is_dir():
            extension = Path('/usr/share/topcec/firefox-extension')
        if not all((extension / name).is_file()
                   for name in ('manifest.json', 'background.js')):
            raise RuntimeError('Firefox extension files are not installed; update topCEC.')
        return {
            'browser': browser, 'extension': str(extension), 'flatpak': flatpak,
            'registered': True, 'access_granted': False,
        }
    script = Path(__file__).resolve().parent.parent / 'packaging/setup-chromium-extension.py'
    if not script.is_file():
        script = Path('/usr/share/topcec/packaging/setup-chromium-extension.py')
    if not script.is_file():
        raise RuntimeError('Browser setup is not installed; update the host installation.')
    command = [sys.executable, str(script), browser, '--json']
    if flatpak:
        command.append('--flatpak')
    if extension_id:
        command += ['--extension-id', extension_id]
    if grant_access:
        command.append('--grant-flatpak-access')
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError('Browser setup failed: ' + str(error)) from error
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Browser setup failed without details')
    try:
        response = json.loads(result.stdout)
    except (ValueError, TypeError) as error:
        raise RuntimeError('Invalid browser setup response') from error
    if (not isinstance(response, dict) or response.get('browser') != browser
            or response.get('flatpak') is not flatpak
            or not isinstance(response.get('extension'), str)
            or type(response.get('registered')) is not bool
            or type(response.get('access_granted')) is not bool):
        raise RuntimeError('Invalid browser setup response')
    return response


def input_group_command(username, gid, local_path='/etc/group',
                        vendor_path='/usr/lib/group'):
    """Handle Atomic desktops whose vendor groups are invisible to usermod."""
    command = 'usermod -aG input -- ' + shlex.quote(username)
    try:
        local = Path(local_path).read_text().splitlines()
        vendor = Path(vendor_path).read_text().splitlines()
    except OSError:
        return 'sudo ' + command, False
    if (not any(line.startswith('input:') for line in local)
            and any(line.split(':')[:3] == ['input', 'x', str(gid)]
                    for line in vendor)):
        # Recheck at execution time so copying/rerunning never duplicates a group.
        script = (
            "set -eu; if ! grep -q '^input:' /etc/group; then "
            "grep '^input:' /usr/lib/group >> /etc/group; fi; " + command)
        return 'sudo sh -c ' + shlex.quote(script), True
    return 'sudo ' + command, False


def input_permission_help(error):
    help_text = (
        'Check that the selected input path belongs to the intended keyboard or '
        'controller. Choose a stable /dev/input/by-id/ path in Input. '
        'The host user needs read access to that device; changing the path does '
        'not grant access. Ask your administrator for scoped device permissions.')
    result = {'message': help_text, 'command': ''}
    if not isinstance(error, PermissionError) or not error.filename:
        return result
    result['path'] = os.fsdecode(error.filename)
    try:
        device = os.stat(error.filename)
        group = grp.getgrnam('input')
        user = pwd.getpwuid(os.getuid())
        process_groups = {*os.getgroups(), os.getgid()}
    except (OSError, KeyError) as diagnostic_error:
        log('Could not inspect input permission recovery: ' + str(diagnostic_error))
        return result
    if (not stat.S_ISCHR(device.st_mode) or device.st_gid != group.gr_gid
            or not device.st_mode & stat.S_IRGRP):
        return result
    warning = (
        'The input group grants access to keyboard and other input events, '
        'not just this device. Only join it if you trust applications running '
        'as your user; scoped device permissions are a narrower alternative. ')
    session = (
        'Fully log out and log back in after changing membership so the desktop '
        'and user service inherit it. If the user manager persists across logout, '
        'reboot. After signing back in, open Diagnostics and select Retry '
        'monitoring. Older GUIs can retry by saving and applying settings.')
    if group.gr_gid in process_groups:
        result['message'] = (
            help_text + '\nThe backend already has the input group. Joining it '
            'again will not fix this error; check device ACLs or other host '
            'security policy.')
    elif user.pw_gid == group.gr_gid or user.pw_name in group.gr_mem:
        result['message'] = (
            'Your account already belongs to input, but the backend session '
            'has not inherited that membership. ' + warning + session)
    else:
        result['message'] = (
            'This device is group-readable by input, and the backend user is '
            'not a member. First confirm this is the intended input device. '
            'To join input, run the command below manually in a host terminal '
            '(administrator password required). ' + warning + session)
        result['command'], vendor_only = input_group_command(
            user.pw_name, group.gr_gid)
        if vendor_only:
            result['message'] += (
                '\nOn this Atomic desktop, input exists only in /usr/lib/group. '
                'usermod alone cannot persist membership in that vendor group. '
                'The command first copies the input entry into /etc/group if '
                'missing, then adds your account. Rebooting before this step '
                'does not fix membership.')
    return result


class CecPower:
    OPERATION_TIMEOUT = 130.0

    def __init__(self, port, *, logger=None):
        self.port = port
        self.logger = logger
        self.state_machine = CecPowerStateMachine()
        self.process = None
        self.pending = None
        self.pending_wake_source = None
        self.sent = None
        self.started = 0
        self.on_retry_after = 0.0

    def _log(self, message):
        (self.logger or log)(message)

    @property
    def fault(self):
        return self.state_machine.fault

    @fault.setter
    def fault(self, error):
        self.state_machine.set_fault(error)

    @property
    def may_be_off(self):
        return self.state_machine.may_be_off

    def request(self, action, *, source=None):
        if action == 'off' and not self.state_machine.can_standby:
            return
        if action == 'on' and self.process is not None and self.sent == 'on':
            # Activity cancels a queued OFF but never duplicates an in-flight ON.
            self.pending = None
            self.pending_wake_source = None
            return
        if action != 'on' or self.pending != 'on':
            self.pending_wake_source = source if action == 'on' else None
            if action == 'on':
                self._log(f'TV wake requested (trigger: {source or "unspecified"})')
        self.pending = action
        if action == 'on' and self.process is not None and self.sent == 'off':
            pid = getattr(self.process, 'pid', None)
            if pid is None:
                self.state_machine.set_fault(
                    'Could not cancel standby command: process PID unavailable')
            else:
                import os
                import signal
                try:
                    os.killpg(pid, signal.SIGTERM)
                    self._log('CEC standby cancellation requested for wake')
                except ProcessLookupError:
                    pass
                except OSError as error:
                    self.state_machine.set_fault(
                        f'Could not cancel standby command: {error}')

    def activity(self, wake_requested=False, *, source=None):
        if wake_requested or self.may_be_off:
            self.request('on', source=source)

    def refresh(self):
        if self.process is None and self.pending is None:
            self.pending = 'status'

    def validate_port(self):
        fd = os.open(self.port, os.O_RDWR | os.O_NONBLOCK | os.O_NOCTTY)
        try:
            if not stat.S_ISCHR(os.fstat(fd).st_mode):
                raise OSError('CEC adapter must be a host character device: ' + self.port)
        finally:
            os.close(fd)

    def poll(self):
        timed_out = False
        if self.process is not None:
            if self.process.poll() is None:
                if time.monotonic() - self.started < self.OPERATION_TIMEOUT:
                    return
                import os, signal
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                    timed_out = True
                except ProcessLookupError:
                    # The child can exit between poll() and killpg(); its final
                    # status/output below remains authoritative in that race.
                    pass
            output, errors = self.process.communicate()
            try:
                if timed_out:
                    raise TimeoutError(
                        f'CEC operation exceeded {self.OPERATION_TIMEOUT:g}-second deadline')
                result = json.loads(output)
                if self.process.returncode or not result.get('ok'):
                    raise RuntimeError(result.get('error', errors or 'CEC failed'))
                self.state_machine.confirm(result['state'])
                self._log(('CEC status: TV ' if self.sent == 'status'
                           else 'CEC confirmed: TV ') + result['state'])
            except Exception as error:
                if self.sent == 'status':
                    self.state_machine.set_fault(str(error))
                else:
                    self.state_machine.fail(error, self.sent)
                self._log('CEC ERROR: ' + self.fault + '; further standby blocked')
                if self.sent == 'on':
                    # A new activity event may queue a retry, at most once per
                    # ten seconds after failure. Never retry without activity.
                    self.on_retry_after = time.monotonic() + 10.0
            self.process = None
        if self.pending is not None:
            if self.pending == 'on' and time.monotonic() < self.on_retry_after:
                return
            action, self.pending = self.pending, None
            source, self.pending_wake_source = self.pending_wake_source, None
            if action == 'off' and not self.state_machine.can_standby:
                return
            helper = str(Path(__file__).with_name('cec-power-command.py'))
            process = subprocess.Popen(
                [sys.executable, helper, action, '--port', self.port],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                start_new_session=True)
            if action != 'status':
                self.state_machine.begin(action)
            self.process = process
            self.started, self.sent = time.monotonic(), action
            if action == 'status':
                self._log(f'CEC reading: status (adapter {self.port!r})')
            elif action == 'on':
                self._log(f'CEC sending: on (adapter {self.port!r}, '
                          f'trigger: {source or "unspecified"})')
            else:
                self._log('CEC sending: standby')

    def close(self):
        # Do not abandon a delayed OFF after the monitor has stopped.
        self.pending = None
        self.pending_wake_source = None
        if self.process is not None:
            try:
                self.process.communicate(timeout=self.OPERATION_TIMEOUT)
            except subprocess.TimeoutExpired:
                import os, signal
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.communicate()
            self.process = None
        if self.may_be_off:
            self._log('TV wake requested (trigger: shutdown recovery)')
            self._log(f'CEC sending: on (adapter {self.port!r}, '
                      'trigger: shutdown recovery)')
            try:
                result = subprocess.run(
                    [sys.executable, str(Path(__file__).with_name('cec-power-command.py')),
                     'on', '--port', self.port], capture_output=True, text=True, timeout=130)
                self._log('CEC shutdown: ' + result.stdout.strip())
            except Exception as error:
                self._log('CEC shutdown error: ' + str(error))


def request_manual_power(power, action, fail_safe_reason):
    if action not in ('on', 'off'):
        raise ValueError('Power action must be "on" or "off"')
    if power is None:
        raise RuntimeError('CEC power control is not enabled')
    if action == 'off':
        if fail_safe_reason:
            raise RuntimeError('Standby blocked: ' + str(fail_safe_reason))
        process = getattr(power, 'process', None)
        if not power.state_machine.can_standby or power.pending == 'on' or (
            process is not None and getattr(power, 'sent', None) == 'on'
        ):
            raise RuntimeError('Standby blocked by CEC recovery state')
        if power.pending == 'off' or (
            process is not None and getattr(power, 'sent', None) == 'off'
        ):
            raise RuntimeError('Standby request is already in progress')
    if action == 'on':
        power.request(action, source='D-Bus net.local.CecActivity.RequestPower("on")')
    else:
        power.request(action)
    if action == 'off' and power.pending != 'off':
        raise RuntimeError('Standby request was not queued')


class KdeTimeout:
    def __init__(self, fallback_timeout=DEFAULT_TIMEOUT):
        self.process = None
        self.next_read = 0
        self.started = 0
        self.error = 'Waiting for KDE display timeout'
        self.value = 'unread'
        self.fallback_timeout = fallback_timeout
        self.fallback_active = False

    def use_fallback(self, timer, now):
        if self.fallback_active:
            return
        self.fallback_active = True
        timer.set_timeout(self.fallback_timeout, now)
        timeout = ('disabled' if self.fallback_timeout is None else
                   f'{self.fallback_timeout:g} seconds')
        log(f'{self.error}; using fallback timeout of {timeout}')

    def poll(self, timer, now):
        if self.process is not None:
            if self.process.poll() is not None:
                output, errors = self.process.communicate()
                try:
                    result = json.loads(output)
                    value = result.get('timeout')
                    if self.process.returncode or not result.get('ok'):
                        raise ValueError(result.get('error', errors))
                    if value is not None and (type(value) is not int or value <= 0):
                        raise ValueError('Invalid display timeout')
                    if value != self.value or self.fallback_active:
                        self.value = value
                        timer.set_timeout(value, now)
                        log('KDE display timeout (AC power): ' +
                            ('never; automatic standby disabled' if value is None
                             else f'{value} seconds ({value / 60:g} minutes)'))
                    self.error = None
                    self.fallback_active = False
                except Exception as error:
                    self.error = 'Cannot read KDE display timeout: ' + str(error)
                    self.use_fallback(timer, now)
                self.process = None
                self.next_read = now + 5
            elif now - self.started > 5:
                self.process.kill()
                self.process.communicate()
                self.process = None
                self.next_read = now + 5
                self.error = 'KDE settings did not respond'
                self.use_fallback(timer, now)
        if self.process is None and now >= self.next_read:
            try:
                self.process = subprocess.Popen(
                    [sys.executable, str(Path(__file__).with_name('cec-kde-settings.py'))],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self.started = now
            except (OSError, subprocess.SubprocessError) as error:
                self.error = 'Cannot read KDE display timeout: ' + str(error)
                self.next_read = now + 5
                self.use_fallback(timer, now)
        return self.error

    def close(self):
        if self.process is not None:
            if self.process.poll() is None:
                self.process.kill()
            self.process.communicate()


class Timer(ActivityPolicy):
    """Compatibility name for the extracted activity policy."""


class Axis:
    def __init__(self, info, deadzone_percent=2.0):
        self.low, self.high = info.min, info.max
        span = self.high - self.low
        # Deadband around the last accepted position, not around zero:
        # pedals may rest at an endpoint and the wheel may rest off-centre.
        # Never cap the threshold at 100 on high-resolution steering axes.
        self.threshold = max(1, 2 * info.fuzz + 1,
                             math.ceil(max(0, span) * deadzone_percent / 100))
        self.current = self.anchor = info.value

    def reset(self):
        self.anchor = self.current

    def update(self, value, active):
        if self.high <= self.low or not self.low <= value <= self.high:
            # Bad samples must not become the baseline for a later false jump.
            return False
        self.current = value
        if not active:
            self.anchor = value
            return False
        if abs(value - self.anchor) >= self.threshold:
            self.anchor = value
            return True
        return False


class EvdevActivityProvider:
    def __init__(self, ecodes, axis_deadzone_percent, rz_deadzone_percent,
                 device_axis_deadzones=None):
        self.ecodes = ecodes
        self.axis_deadzone_percent = axis_deadzone_percent
        self.rz_deadzone_percent = rz_deadzone_percent
        self.device_axis_deadzones = device_axis_deadzones or {}

    def seed(self, device, path=None):
        ecodes = self.ecodes
        device_path = path or getattr(device, 'path', None)
        overrides = {}
        if device_path and self.device_axis_deadzones:
            identity = Path(device_path).resolve()
            for path, axes in self.device_axis_deadzones.items():
                if Path(path).resolve() == identity:
                    overrides.update(axes)
        return {code: Axis(info, overrides.get(
            str(code), self.rz_deadzone_percent if code == ecodes.ABS_RZ
            else self.axis_deadzone_percent)) for code, info in
                device.capabilities(absinfo=True).get(ecodes.EV_ABS, [])
                if code < ecodes.ABS_MT_SLOT}

    def event_activity(self, state, event, focused):
        ecodes = self.ecodes
        if event.type == ecodes.EV_ABS:
            if (state.get('pointer', False)
                    and event.code in (getattr(ecodes, 'ABS_X', 0),
                                       getattr(ecodes, 'ABS_Y', 1))):
                return None
            axis = state['axes'].get(event.code)
            if axis is None:
                return None
            anchor = axis.anchor
            if axis.update(event.value, focused):
                movement = abs(event.value - anchor)
                movement_percent = 100 * movement / (axis.high - axis.low)
                return (f'wheel/pedal ({ecodes.ABS.get(event.code, event.code)}, '
                        f'value {event.value}, movement {movement_percent:.4g}% '
                        f'({movement} raw counts), threshold {axis.threshold})')
        elif event.type == ecodes.EV_KEY and event.value in (1, 2) and focused:
            return 'keyboard/wheel'
        return None


def is_pointer_device(device, ecodes):
    """Recognize relative and button-bearing absolute pointer event devices."""
    try:
        capabilities = device.capabilities()
    except OSError:
        return False
    def codes(event_type):
        return {
            item[0] if isinstance(item, tuple) else item
            for item in capabilities.get(event_type, ())
            if isinstance(item, int) or (
                isinstance(item, tuple) and item and isinstance(item[0], int))
        }

    relative = codes(getattr(ecodes, 'EV_REL', 2))
    absolute = codes(ecodes.EV_ABS)
    if relative.intersection((getattr(ecodes, 'REL_X', 0),
                              getattr(ecodes, 'REL_Y', 1))):
        return True
    if not absolute.intersection((getattr(ecodes, 'ABS_X', 0),
                                  getattr(ecodes, 'ABS_Y', 1))):
        return False
    keys = codes(getattr(ecodes, 'EV_KEY', 1))
    mouse_buttons = {
        code for code in range(
            getattr(ecodes, 'BTN_MOUSE', 0x110),
            getattr(ecodes, 'BTN_TASK', 0x117) + 1)
        if code in keys
    }
    pointer_buttons = {
        getattr(ecodes, 'BTN_TOUCH', 0x14a),
        getattr(ecodes, 'BTN_STYLUS', 0x14b),
        getattr(ecodes, 'BTN_STYLUS2', 0x14c),
    }
    return bool(mouse_buttons or keys.intersection(pointer_buttons))


class PointerSourceTracker:
    MAX_EVENT_AGE = 0.1
    SCAN_INTERVAL = 5

    def __init__(self, open_device, ecodes):
        self.open_device = open_device
        self.ecodes = ecodes
        self.devices = {}
        self.selected_identities = set()
        self.next_scan = 0

    def configure(self, selected_identities):
        selected = set(selected_identities)
        if selected != self.selected_identities:
            for state in self.devices.values():
                state.last_motion = None
                state.uncertain_motion = None
                state.absolute.clear()
        self.selected_identities = selected

    def scan(self):
        for path in sorted(Path('/dev/input').glob('event*')):
            identity = str(path.resolve())
            if identity in self.devices:
                continue
            try:
                device = self.open_device(str(path))
            except OSError:
                continue
            if is_pointer_device(device, self.ecodes):
                self.devices[identity] = PointerSourceDevice(
                    device, str(path), identity)
            else:
                device.close()

    def poll(self, now):
        if now >= self.next_scan:
            self.next_scan = now + self.SCAN_INTERVAL
            try:
                self.scan()
            except OSError:
                # Optional diagnostics must not stop power monitoring.
                pass
        codes = self.ecodes
        for identity, state in list(self.devices.items()):
            try:
                # Drain batches without letting a busy input device starve the main loop.
                for _ in range(16):
                    for event in state.device.read():
                        if event.type == codes.EV_SYN:
                            if event.code == codes.SYN_DROPPED:
                                state.dropped = True
                                state.last_motion = None
                                state.uncertain_motion = time.time()
                                state.absolute.clear()
                            elif event.code == codes.SYN_REPORT:
                                state.dropped = False
                                state.uncertain_motion = None
                        elif not state.dropped:
                            relative_motion = (
                                event.type == codes.EV_REL and event.value
                                and event.code in (codes.REL_X, codes.REL_Y))
                            absolute_motion = (
                                event.type == codes.EV_ABS
                                and event.code in (codes.ABS_X, codes.ABS_Y)
                                and state.absolute.get(event.code) != event.value)
                            if absolute_motion:
                                state.absolute[event.code] = event.value
                            if relative_motion or absolute_motion:
                                state.last_motion = event.timestamp()
            except BlockingIOError:
                pass
            except OSError:
                self.devices.pop(identity).device.close()

    def attribute(self):
        # Fresh evdev clients use CLOCK_REALTIME. Compare kernel timestamps,
        # so queued input isn't mistaken for fresh motion after a stalled poll.
        received = time.time()
        self.poll(time.monotonic())
        recent = []
        uncertain = []
        for identity, state in self.devices.items():
            if state.last_motion is not None:
                age = received - state.last_motion
                if 0 <= age <= self.MAX_EVENT_AGE:
                    recent.append((identity, state, age))
            if (state.uncertain_motion is not None
                    and 0 <= received - state.uncertain_motion <= self.MAX_EVENT_AGE):
                uncertain.append(identity)
        if len(recent) > 1:
            return {
                'status': 'ambiguous',
                'identities': [identity for identity, _state, _age in recent],
                'reason': 'multiple pointer devices moved within the correlation window',
            }
        if len(recent) == 1:
            identity, state, age = recent[0]
            if any(other != identity for other in uncertain):
                return {
                    'status': 'ambiguous',
                    'identities': list(dict.fromkeys([identity, *uncertain])),
                    'reason': 'another pointer device lost input events in the correlation window',
                }
            return {
                'status': 'identified',
                'identity': identity,
                'path': state.path,
                'name': state.device.name,
                'age': age,
                'enabled': identity in self.selected_identities,
                'confidence': 'high',
            }
        if uncertain:
            return {
                'status': 'ambiguous',
                'identities': list(dict.fromkeys(uncertain)),
                'reason': 'pointer input was lost in the correlation window',
            }
        return {'status': 'unknown', 'reason': 'no recent pointer input event'}

    def describe(self, attribution):
        if attribution['status'] == 'identified':
            return (f"{attribution['name']} at {attribution['path']!r} "
                    f"(resolved {attribution['identity']!r}, "
                    f"{attribution['confidence']} confidence, "
                    f"{attribution['age'] * 1000:.0f} ms before report)")
        if attribution['status'] == 'ambiguous':
            return 'ambiguous (' + attribution['reason'] + ')'
        return 'unknown (' + attribution['reason'] + ')'

    def source(self):
        return self.describe(self.attribute())

    def close(self):
        for state in self.devices.values():
            state.device.close()
        self.devices.clear()


class PointerSourceDevice:
    def __init__(self, device, path, identity):
        self.device = device
        self.path = path
        self.identity = identity
        self.last_motion = None
        self.dropped = False
        self.uncertain_motion = None
        self.absolute = {}


# Keep the old internal names available to external diagnostics/tests.
SunshinePointer = PointerSourceTracker


class SunshinePointerDevice(PointerSourceDevice):
    def __init__(self, device):
        path = str(getattr(device, 'path', '/dev/input/unknown'))
        super().__init__(device, path, str(Path(path).resolve()))


def is_firefox_accessible_process(pid, read_exe):
    executable = read_exe(pid)
    if is_firefox_executable(executable):
        return True
    if Path(executable).name != 'xdg-dbus-proxy':
        return False

    # Flatpak's accessibility bus reports the proxy's PID. On cgroup v2,
    # Flatpak puts its proxy and the browser in the same per-instance scope.
    for line in Path(f'/proc/{pid}/cgroup').read_text().splitlines():
        prefix = '0::/'
        if not line.startswith(prefix):
            continue
        scope = Path(line[len(prefix):])
        if not re.fullmatch(r'app-flatpak-org\.mozilla\.firefox-\d+\.scope', scope.name):
            continue
        members = (Path('/sys/fs/cgroup') / scope / 'cgroup.procs').read_text().split()
        for member in members:
            try:
                if is_firefox_executable(read_exe(int(member))):
                    return True
            except (FileNotFoundError, ProcessLookupError):
                continue  # A sandbox process can exit during enumeration.
    return False


FIREFOX_WINDOW_IDENTITIES = {
    'firefox', 'firefox-esr', 'mozilla-firefox', 'mozilla firefox',
    'org.mozilla.firefox',
    'firefox-developer-edition', 'org.mozilla.firefoxdeveloperedition',
    'firefox developer edition',
}


def firefox_window_identity(row):
    identities = {browser_key(value) for value in (row.get('desktop'), row.get('class'))
                  if isinstance(value, str) and value.strip()}
    identified = bool(identities & FIREFOX_WINDOW_IDENTITIES)
    if identified and metadata_browser(row.get('desktop', ''), row.get('class', '')):
        raise ValueError('Ambiguous browser window identity')
    return identified, bool(identities)


class FirefoxWindowSnapshot(str):
    def __new__(cls, rows, unknown_outputs=()):
        value = super().__new__(cls, json.dumps(rows))
        value.unknown_outputs = frozenset(unknown_outputs)
        return value


def firefox_window_snapshot(payload, read_exe=None):
    """Resolve KWin PIDs on the host; never infer browser identity from titles."""
    if read_exe is None:
        read_exe = lambda pid: str(Path(f"/proc/{pid}/exe").readlink())
    rows = json.loads(payload)
    if not isinstance(rows, list):
        raise ValueError("Invalid desktop snapshot")
    result = []
    unknown_outputs = []
    for row in rows:
        if (not isinstance(row, dict) or type(row.get("pid")) is not int
                or row["pid"] <= 0 or not isinstance(row.get("title"), str)
                or not isinstance(row.get("output"), str)
                or any(key in row and not isinstance(row[key], str)
                       for key in ("desktop", "class"))):
            raise ValueError("Invalid window identity")
        identified, metadata_available = firefox_window_identity(row)
        if metadata_available and not identified:
            continue
        if identified:
            verified = True
        else:
            try:
                verified = is_firefox_executable(read_exe(row["pid"]))
            except (FileNotFoundError, ProcessLookupError):
                continue
            except OSError:
                unknown_outputs.append(row["output"])
                continue
        if not verified:
            continue
        window = {"title": row["title"], "output": row["output"]}
        if "size" in row:
            window.update(pid=row["pid"], size=row["size"])
        result.append(window)
    return FirefoxWindowSnapshot(result, unknown_outputs)


class Mapping:
    def __init__(self, ttl):
        self.ttl = ttl
        self.reports = {}
        self.snapshot_stamp = None
        self.snapshot_counts = Counter()
        self.snapshot_error = None
        self.windows = []
        self.unknown_outputs = frozenset()

    def report(self, output, title, now):
        if self.snapshot_stamp is not None:
            return  # Old bridges cannot contaminate an atomic snapshot.
        self.reports[(title, output)] = now
        self.reports = {k: t for k, t in self.reports.items()
                        if now - t <= self.ttl}

    def snapshot(self, payload, now, unknown_outputs=()):
        try:
            rows = json.loads(payload)
            if not isinstance(rows, list) or any(
                not isinstance(row, dict)
                or not isinstance(row.get('title'), str)
                or not isinstance(row.get('output'), str)
                for row in rows
            ):
                raise ValueError('Invalid Firefox snapshot')
        except (ValueError, TypeError) as error:
            self.snapshot_error = str(error)
            return False
        self.reports = {(row['title'], row['output']): now for row in rows}
        self.snapshot_counts = Counter(row['title'] for row in rows)
        self.windows = rows
        self.unknown_outputs = frozenset(unknown_outputs)
        self.snapshot_stamp = now
        self.snapshot_error = None
        return True

    def identity_is_uncertain(self, outputs):
        return any(output in outputs or output in ('', 'ingen', 'unknown')
                   for output in self.unknown_outputs)

    def health(self, now, required=False):
        if self.snapshot_error:
            return 'Invalid Firefox snapshot'
        if self.snapshot_stamp is None:
            return 'Waiting for Firefox snapshot from the live bridge' if required else None
        if now - self.snapshot_stamp > self.ttl:
            return 'Firefox bridge updates have stopped'
        return None

    def output(self, title, counts, now):
        # Never fall back to current focus, active tab title or substring match.
        if self.health(now):
            return None
        if self.snapshot_stamp is not None and self.snapshot_counts[title] != 1:
            return None
        if not title or counts[title] != 1:
            return None
        candidates = {output for (name, output), stamp in self.reports.items()
                      if name == title and now - stamp <= self.ttl}
        if len(candidates) != 1:
            return None
        output = next(iter(candidates))
        return None if output in ('ingen', 'unknown', '') else output

    @staticmethod
    def _normalized_firefox_caption(title):
        for suffix in (
                ' — Mozilla Firefox', ' - Mozilla Firefox',
                ' — Firefox', ' - Firefox', ' — Mozilla Firefox ESR',
                ' - Mozilla Firefox ESR'):
            if title.endswith(suffix):
                return title[:-len(suffix)].rstrip()
        return title

    def browser_window_output(self, active_title, now):
        if not active_title or self.health(now):
            return None
        expected = active_title.strip()
        matches = [
            output for (title, output), stamp in self.reports.items()
            if now - stamp <= self.ttl
            and self._normalized_firefox_caption(title) == expected
        ]
        if len(matches) != 1:
            return None
        output = matches[0]
        return None if output in ('ingen', 'unknown', '') else output


def audio_state(frames, mapping, now, target_output=TARGET):
    counts = Counter(frame['title'] for frame in frames)
    audible_tv, uncertain = False, False
    for frame in frames:
        if frame['audio']:
            output = mapping.output(frame['title'], counts, now)
            audible_tv |= output == target_output
            uncertain |= output is None
    return audible_tv, uncertain


class FirefoxMediaProvider:
    def decode_scan(self, output, errors, returncode):
        return decode_scan(output, errors, returncode)

    def audio_state(self, frames, mapping, now, target_output=TARGET):
        return audio_state(frames, mapping, now, target_output)


class MatchDiagnostics:
    """Read-only diagnostics; caller must supply fresh, valid scans and snapshots.

    Never changes mapping, activity or timeout state.
    """
    def __init__(self):
        self.started = None
        self.signature = None
        self.last_log = float('-inf')

    def update(self, frames, mapping, now, scan_stamp):
        kwin = sorted((title, output) for (title, output), stamp in mapping.reports.items()
                      if now - stamp <= mapping.ttl)
        atspi = sorted((frame['title'], frame['audio']) for frame in frames)
        missing = sorted({title for title, _ in kwin} - {title for title, _ in atspi})
        if not missing:
            if self.started is None:
                return []
            duration = now - self.started
            self.started = self.signature = None
            return [f'MATCH-DIAG: matching restored after {duration:.1f} s']
        first = self.started is None
        if first:
            self.started = now
        signature = (kwin, atspi)
        # Print first discrepancy, then changed details at most every 5 seconds,
        # or a reminder after 30 seconds for an unchanged persistent mismatch.
        if not first and (now - self.last_log < 5 or
                          (signature == self.signature and now - self.last_log < 30)):
            return []
        self.signature, self.last_log = signature, now
        def age(stamp):
            return 'unknown' if stamp is None else f'{now - stamp:.1f} s'
        details = {
            'mangler_i_AT_SPI': missing,
            'bare_i_AT_SPI': sorted({title for title, _ in atspi} -
                                   {title for title, _ in kwin}),
            'KWin': [{'tittel': title, 'skjerm': output} for title, output in kwin],
            'AT_SPI': [{'tittel': title, 'lyd': audio} for title, audio in atspi],
        }
        return [f'MATCH-DIAG: mismatch for {now - self.started:.1f} s; '
                f'KWin report age {age(mapping.snapshot_stamp)}; '
                f'AT-SPI result age {age(scan_stamp)}',
                'MATCH-DIAG: ' + json.dumps(details, ensure_ascii=False)]


def decode_scan(output, errors, returncode):
    """stderr is diagnostic text, not the scanner's structured result."""
    result = json.loads(output)
    if returncode or result.get('ok') is not True:
        raise RuntimeError(result.get('error', 'AT-SPI scan failed'))
    frames = result.get('frames')
    if not isinstance(frames, list) or any(
        not isinstance(frame, dict)
        or not isinstance(frame.get('title'), str)
        or not isinstance(frame.get('audio'), bool)
        for frame in frames
    ):
        raise RuntimeError('Invalid AT-SPI result')
    if errors.strip() and not frames:
        raise RuntimeError('AT-SPI warning and no readable Firefox frames')
    return frames


def scan_atspi(mute_labels, read_exe=None):
    """Separate process so broken AT-SPI cannot freeze evdev/D-Bus handling."""
    import pyatspi
    if read_exe is None:
        read_exe = lambda pid: str(Path(f'/proc/{pid}/exe').readlink())
    desktop = pyatspi.Registry.getDesktop(0)
    frames = []
    visited = 0

    def walk(node, inside_tab=False):
        nonlocal visited
        visited += 1
        if visited > 12000:
            raise RuntimeError('AT-SPI tree is too large; incomplete scan')
        if node is None:
            raise RuntimeError('AT-SPI returned an empty node')
        if node.getState().contains(pyatspi.STATE_DEFUNCT):
            raise RuntimeError('AT-SPI node disappeared during scan')
        role = node.getRoleName()
        # Do not mistake webpage buttons named Mute tab for browser tab audio.
        if role in ('document web', 'document frame', 'internal frame'):
            return 0, False
        in_tab = inside_tab or role == 'page tab'
        count = int(role == 'page tab')
        audio = (in_tab and role in ('push button', 'button')
                 and node.name in mute_labels)
        for index in range(node.childCount):
            tabs, sounding = walk(node.getChildAtIndex(index), in_tab)
            count += tabs
            audio |= sounding
        return count, audio

    for index in range(desktop.childCount):
        app = desktop.getChildAtIndex(index)
        if app is None:
            raise RuntimeError('AT-SPI application is missing')
        pid = app.get_process_id()
        if type(pid) is not int or pid <= 0:
            raise RuntimeError('AT-SPI application process identity is unavailable')
        identity = app.name
        if isinstance(identity, str) and identity.strip():
            if browser_key(identity) not in FIREFOX_WINDOW_IDENTITIES:
                continue
        else:
            try:
                if not is_firefox_accessible_process(pid, read_exe):
                    continue
            except (FileNotFoundError, ProcessLookupError):
                continue
        found = False
        for child_index in range(app.childCount):
            frame = app.getChildAtIndex(child_index)
            if frame.getRoleName() != 'frame':
                continue
            found = True
            title = frame.name or ''
            # Firefox exports its WebRTC indicator as a frame without tabs.
            # Identify only this browser-owned auxiliary window; unknown
            # tabless frames must still fail the scan.
            attributes = dict(item.split(":", 1) for item in frame.getAttributes()
                              if ":" in item)
            if (attributes.get("id") == "webrtcIndicator"
                    and attributes.get("tag") == "html"):
                continue
            tabs, sounding = walk(frame)
            if tabs == 0:
                raise RuntimeError('Firefox frame has no readable page tabs: ' + title)
            frames.append({'title': title, 'audio': bool(sounding)})
        if not found:
            raise RuntimeError('Firefox found, but no accessible frames')
    return frames


def run(args, *, activity_provider_factory=None, media_provider=None,
        cec_backend_factory=None):
    event_log = []
    console_log = globals()['log']

    def log(message):
        event_log.append({
            'time': time.strftime('%Y-%m-%d %H:%M:%S'),
            'message': str(message),
        })
        del event_log[:-200]
        console_log(message)

    try:
        import dbus
        import dbus.service
        from dbus.mainloop.glib import DBusGMainLoop
        from gi.repository import GLib
        from evdev import InputDevice, ecodes
    except ImportError as error:
        log('Missing Python dependency: ' + str(error))
        log('Host Python requires dbus-python, PyGObject/GLib, evdev and pyatspi.')
        return 2

    DBusGMainLoop(set_as_default=True)
    target_output = getattr(args, 'target', TARGET)
    timer = Timer(time.monotonic(), timeout=getattr(args, 'timeout_seconds', DEFAULT_TIMEOUT))
    kde_settings = KdeTimeout() if args.kde_timeout else None
    if kde_settings is not None:
        kde_settings.fallback_timeout = getattr(args, 'timeout_seconds', DEFAULT_TIMEOUT)
    if cec_backend_factory is None:
        cec_backend_factory = lambda port: CecPower(port, logger=log)
    power: CecBackend | None = (
        cec_backend_factory(args.cec_port) if args.cec else None)
    if media_provider is None:
        media_provider = FirefoxMediaProvider()
    mapping = Mapping(args.mapping_ttl)
    webextension_media = FirefoxWebExtensionProvider()
    firefox_pip = FirefoxPiPScan()
    chromium_media = ChromiumMedia()
    match_diagnostics = MatchDiagnostics()
    selector = selectors.DefaultSelector()
    devices = {}
    pointer_sources = PointerSourceTracker(InputDevice, ecodes)
    pointer_suppression_log = PointerSuppressionLog(log)
    debug_pointer_suppressions = getattr(
        args, 'debug_pointer_suppressions', False)
    configured_pointer_identities = None
    focus = None
    worker = None
    worker_labels = None
    scan_generation = worker_generation = 0
    worker_started = next_scan = 0.0
    frames = []
    scan_stamp = None
    scan_error = 'Waiting for the first AT-SPI scan'
    previous_status = None
    previous_unknown_status = []
    previous_allowed_fallbacks = []
    warning_reported = False
    previous_playback = False
    status_snapshot = {
        'service': 'starting',
        'cec_enabled': power is not None,
        'target_output': target_output,
        'adapter': args.cec_port if power else None,
        'power_state': 'unknown',
        'pending_action': None,
        'cec_fault': None,
        'plasma_timeout_read': False,
        'plasma_timeout_seconds': None,
        'plasma_timeout_fallback': False,
        'fail_safe_reason': 'monitor poll has not completed',
        'monitoring_error': None,
        'playback_active': False,
        'scan_status': scan_error,
    }
    config_path = (Path(args.config).expanduser()
                   if getattr(args, 'config', None) else default_config_path())
    inhibition_history = InhibitionHistory(config_path.parent / 'observed-inhibitors.json')
    runtime_config = validate_config({
        'schema_version': 1,
        'target_output': target_output,
        'timeout_seconds': getattr(args, 'timeout_seconds', int(DEFAULT_TIMEOUT)),
        'mapping_ttl_seconds': getattr(args, 'mapping_ttl', 15.0),
        'devices': DEFAULT_CONFIG['devices'] if args.device is None else args.device,
        'consider_input_devices': getattr(args, 'consider_input_devices', True),
        'mouse_output': getattr(args, 'mouse_output', None),
        'mouse_outputs': getattr(args, 'mouse_outputs', None),
        'mute_labels': DEFAULT_CONFIG['mute_labels'] if args.mute_label is None else args.mute_label,
        'firefox_audio_blocks_standby': getattr(
            args, 'firefox_audio_blocks_standby',
            DEFAULT_CONFIG['firefox_audio_blocks_standby']),
        'chromium_audio_blocks_standby': getattr(args, 'chromium_audio_blocks_standby', []),
        'firefox_video_blocks_standby': getattr(args, 'firefox_video_blocks_standby', False),
        'chromium_video_blocks_standby': getattr(args, 'chromium_video_blocks_standby', []),
        'idle_inhibition_apps': getattr(args, 'idle_inhibition_apps', []),
        'idle_inhibition_exceptions': getattr(args, 'idle_inhibition_exceptions', []),
        'force_inhibition_apps': getattr(args, 'force_inhibition_apps', []),
        'allow_standby_on_unknown_app_status': getattr(
            args, 'allow_standby_on_unknown_app_status', False),
        'cec_enabled': bool(args.cec),
        'cec_port': args.cec_port,
        'kde_timeout': bool(args.kde_timeout),
        'require_snapshot': bool(args.require_snapshot or args.cec),
        'axis_deadzone_percent': args.axis_deadzone_percent,
        'rz_deadzone_percent': args.rz_deadzone_percent,
        'device_axis_deadzones': getattr(args, 'device_axis_deadzones', {}),
        'keep_display_connected': getattr(args, 'keep_display_connected', []),
        'keep_display_connected_managed': getattr(
            args, 'keep_display_connected_managed', []),
    })
    startup_error = None
    equipment_snapshot = {
        'outputs': [], 'adapters': [], 'inputs': [],
        'errors': ['Host equipment discovery has not completed.'],
    }
    equipment_worker = None
    equipment_output = None
    equipment_started = equipment_next = 0.0
    keep_display_manager = KernelArgumentManager()
    app_windows = []
    app_windows_stamp = None

    def poll_equipment():
        nonlocal equipment_worker, equipment_output, equipment_started, equipment_next, equipment_snapshot
        now = time.monotonic()
        if equipment_worker is not None:
            if equipment_worker.poll() is not None or now - equipment_started > 8:
                try:
                    if equipment_worker.poll() is None:
                        equipment_worker.kill()
                        raise TimeoutError('Host equipment discovery timed out')
                    equipment_output.seek(0)
                    output = equipment_output.read()
                    if equipment_worker.returncode:
                        raise ValueError(output.strip() or 'Equipment helper failed')
                    inventory = json.loads(output)
                    if not isinstance(inventory, dict) or any(
                            not isinstance(inventory.get(key), list)
                            for key in ('outputs', 'adapters', 'inputs', 'errors')):
                        raise ValueError('Invalid equipment inventory')
                    equipment_snapshot = inventory
                except (OSError, ValueError, TimeoutError) as error:
                    log('Equipment discovery failed: ' + str(error))
                    equipment_snapshot = {
                        'outputs': [], 'adapters': [], 'inputs': [],
                        'errors': ['Host equipment discovery failed: ' + str(error)],
                    }
                finally:
                    equipment_worker.communicate()
                    equipment_output.close()
                    equipment_output = None
                    equipment_worker = None
                    equipment_next = now + 10
        if equipment_worker is None and now >= equipment_next:
            try:
                # A file avoids pipe-buffer stalls on hosts with many input devices.
                equipment_output = tempfile.TemporaryFile(mode='w+t')
                equipment_worker = subprocess.Popen(
                    [sys.executable, str(Path(__file__).with_name('equipment.py'))],
                    stdout=equipment_output, stderr=subprocess.STDOUT, text=True)
                equipment_started = now
            except OSError as error:
                if equipment_output is not None:
                    equipment_output.close()
                    equipment_output = None
                log('Could not launch equipment discovery: ' + str(error))
                equipment_snapshot = {
                    'outputs': [], 'adapters': [], 'inputs': [],
                    'errors': ['Could not launch host equipment discovery: ' + str(error)],
                }
                equipment_next = now + 10
        return True

    def activity(source, *, allow_wake=True):
        if startup_error:
            return
        now = time.monotonic()
        message = timer.activity(now, allow_wake=allow_wake)
        if power and allow_wake:
            power.activity(wake_requested=bool(message), source=source)
        elif message:
            log(message)

    def configure_pointer_sources():
        nonlocal configured_pointer_identities
        identities = frozenset(
            state['identity'] for state in devices.values()
            if state.get('pointer', False))
        pointer_sources.configure(identities)
        if identities != configured_pointer_identities:
            pointer_suppression_log.clear()
            configured_pointer_identities = identities

    def kwin_pointer_eligible(report_kind, report, destination):
        debug_suppression = (
            debug_pointer_suppressions and report_kind == 'pointer crossing')

        def suppress(reason, source, identity=None, group_reason=None, stable_source=None):
            if debug_suppression:
                pointer_suppression_log.suppress(
                    report_kind, destination, reason, identity, stable_source or source,
                    f'Wakeup suppressed: KWin {report_kind} {report}; '
                    f'{reason}; {source}',
                    group_reason=group_reason)

        if not pointer_sources.selected_identities:
            reason = 'no mouse devices selected'
            source = 'pointer source: not evaluated'
            suppress(reason, source)
            return False, reason, source
        attribution = pointer_sources.attribute()
        source = 'pointer source: ' + pointer_sources.describe(attribution)
        if attribution['status'] != 'identified':
            reason = ('pointer source ambiguous' if attribution['status'] == 'ambiguous'
                      else 'pointer source unknown')
            identity = (
                tuple(sorted(str(value) for value in attribution.get('identities', ())))
                if attribution['status'] == 'ambiguous' else None)
            suppress(reason, source, identity)
            return False, reason, source
        if not attribution['enabled']:
            reason = 'originating input device excluded (' + attribution['name'] + ')'
            stable_source = (
                f"pointer source: {attribution['name']} at {attribution['path']!r} "
                f"(resolved {attribution['identity']!r}, "
                f"{attribution['confidence']} confidence)")
            suppress(
                reason, source, attribution['identity'],
                group_reason='originating input device excluded',
                stable_source=stable_source)
            return False, reason, source
        return True, 'permitted by selected input device', source

    def power_status():
        state_machine = getattr(power, 'state_machine', None)
        state = getattr(state_machine, 'state', None)
        power_state = getattr(state, 'value', 'unknown')
        return {
            'power_state': power_state if isinstance(power_state, str) else 'unknown',
            'pending_action': power.pending if power else None,
            'cec_fault': power.fault if power else None,
        }

    def apply_live_settings(config):
        nonlocal selector, devices, activity_provider, runtime_config, startup_error
        nonlocal power, kde_settings, target_output, worker, frames, scan_stamp, scan_error, next_scan
        nonlocal previous_status, previous_playback
        nonlocal scan_generation
        replacing_power = (config['cec_enabled'] != (power is not None)
                           or (power is not None and config['cec_port'] != runtime_config['cec_port']))
        if replacing_power and power is not None and (
                power.process is not None or power.pending is not None or power.may_be_off):
            raise RuntimeError(
                'Cannot change or disable the CEC adapter during a power operation '
                'or while TV wake recovery is required. Turn the TV on successfully, then retry.')
        staged_selector = selectors.DefaultSelector()
        staged_devices = {}
        opened = []
        staged_kde = kde_settings
        staged_power = power
        cleanup_errors = []

        def retire(resource, description):
            try:
                resource.close()
            except (OSError, subprocess.SubprocessError) as error:
                message = description + ': ' + str(error)
                cleanup_errors.append(message)
                log('Resource cleanup failed: ' + message)

        try:
            staged_provider = activity_provider_factory(
                ecodes, config['axis_deadzone_percent'], config['rz_deadzone_percent'],
                config['device_axis_deadzones'])
            reseed = any(config[key] != runtime_config[key] for key in (
                'axis_deadzone_percent', 'rz_deadzone_percent', 'device_axis_deadzones'))
            current = {state['identity']: state for state in devices.values()}
            selected_identities = set()
            selected_paths = [] if config['consider_input_devices'] else list(config['devices'])
            for path in dict.fromkeys(config['devices'] if config['consider_input_devices'] else []):
                identity = str(Path(path).resolve())
                if identity in selected_identities:
                    continue
                selected_identities.add(identity)
                selected_paths.append(path)
                state = current.get(identity)
                if state is None:
                    device = InputDevice(path)
                    opened.append(device)
                    state = {'path': path, 'identity': identity, 'device': device,
                             'axes': staged_provider.seed(device, path),
                             'pointer': is_pointer_device(device, ecodes),
                             'dropped': False}
                elif reseed or state['path'] != path:
                    state = {**state, 'axes': staged_provider.seed(state['device'], path)}
                if state['path'] != path:
                    state = {**state, 'path': path}
                staged_selector.register(state['device'], selectors.EVENT_READ)
                staged_devices[state['device'].fd] = state
            if replacing_power:
                staged_power = cec_backend_factory(config['cec_port']) if config['cec_enabled'] else None
                if staged_power is not None and not startup_error:
                    staged_power.validate_port()
            if config['kde_timeout'] and kde_settings is None:
                staged_kde = KdeTimeout()
                staged_kde.fallback_timeout = config['timeout_seconds']
            elif not config['kde_timeout']:
                staged_kde = None
            config = {**config, 'devices': selected_paths}
            saved = save_config(config_path, {'schema_version': 1, **config})
        except Exception:
            retire(staged_selector, 'Uncommitted input selector')
            for device in opened:
                retire(device, 'Uncommitted input device')
            if staged_power is not None and staged_power is not power:
                retire(staged_power, 'Uncommitted CEC adapter')
            if staged_kde is not None and staged_kde is not kde_settings:
                retire(staged_kde, 'Uncommitted KDE timeout reader')
            raise

        old_selector, old_devices = selector, devices
        selector, devices, activity_provider = staged_selector, staged_devices, staged_provider
        old_power, power = power, staged_power
        old_config = runtime_config
        runtime_config = saved
        configure_pointer_sources()
        target_output = saved['target_output']
        args.mute_label = saved['mute_labels']
        args.require_snapshot = saved['require_snapshot']
        mapping.ttl = saved['mapping_ttl_seconds']
        old_kde, kde_settings = kde_settings, staged_kde
        if old_kde is not None and old_kde is not kde_settings:
            retire(old_kde, 'Old KDE timeout reader')
        if (saved['mute_labels'] != old_config['mute_labels'] or startup_error
                or saved['firefox_audio_blocks_standby']
                != old_config['firefox_audio_blocks_standby']):
            if (saved['firefox_audio_blocks_standby']
                    != old_config['firefox_audio_blocks_standby']):
                scan_generation += 1
            frames, scan_stamp = [], None
            scan_error = ('Waiting for a scan with the updated mute-tab labels'
                          if saved['mute_labels'] != old_config['mute_labels']
                          else 'Waiting for the first AT-SPI scan')
            next_scan = 0
        if saved['target_output'] != old_config['target_output']:
            for state in devices.values():
                for axis in state['axes'].values():
                    axis.reset()
            previous_playback = False
        startup_error = None
        previous_status = None
        timer.set_timeout(saved['timeout_seconds'], time.monotonic())
        if kde_settings is not None:
            kde_settings.value = 'unread'
            kde_settings.next_read = 0
        if power is not None and power.pending == 'off':
            power.pending = None
            timer.cancel_standby(time.monotonic())
        status_snapshot.update({
            'service': 'running', 'cec_enabled': power is not None,
            'target_output': target_output, 'adapter': saved['cec_port'] if power else None,
            'fail_safe_reason': 'Settings applied; waiting for a fresh monitoring poll',
            'monitoring_error': None,
            'scan_status': scan_error, 'input_permission_help': None,
            'settings_error': None, 'pending_action': power.pending if power else None,
            'cec_fault': power.fault if power else None,
            'power_state': 'unknown' if replacing_power else status_snapshot['power_state'],
        })
        if replacing_power and power is not None:
            power.refresh()
        retire(old_selector, 'Old input selector')
        if old_power is not None and old_power is not power:
            retire(old_power, 'Old CEC adapter')
        for fd, state in old_devices.items():
            if fd not in devices:
                retire(state['device'], 'Removed input device')
        if cleanup_errors:
            status_snapshot['settings_error'] = '; '.join(cleanup_errors)
        log('Settings saved and applied live; service not restarted.')
        return saved

    browser_setup_lock = threading.Lock()
    keep_display_operation_lock = threading.Lock()
    keep_display_data_lock = threading.Lock()

    def keep_display_status():
        displays = []
        for output in equipment_snapshot.get('outputs', []):
            if not isinstance(output, dict) or not isinstance(output.get('path'), str):
                continue
            connector = output.get('connector')
            displays.append({
                'output': output['path'],
                'label': output.get('label', output['path']),
                'connector': connector if isinstance(connector, str) else '',
                'connector_error': str(output.get('connector_error', '')),
            })
        for connector in runtime_config['keep_display_connected']:
            if not any(item['connector'] == connector for item in displays):
                displays.append({
                    'output': connector, 'label': connector + ' (not detected)',
                    'connector': connector,
                    'connector_error': '',
                })
        capability = keep_display_manager.backend.capability()
        snapshot = None
        if capability.supported:
            try:
                snapshot = keep_display_manager.status_snapshot()
            except DisplayConnectionError as error:
                snapshot = error
        if snapshot is not None and not isinstance(snapshot, DisplayConnectionError):
            for arguments in (snapshot.active, snapshot.pending):
                if arguments is None:
                    continue
                for entry in video_arguments(arguments):
                    connector = entry['connector']
                    if not any(item['connector'] == connector for item in displays):
                        displays.append({
                            'output': connector,
                            'label': connector + ' (not detected)',
                            'connector': connector,
                            'connector_error': '',
                        })
        desired = set(runtime_config['keep_display_connected'])
        managed = set(runtime_config['keep_display_connected_managed'])
        states = []
        for display in displays:
            connector = display['connector']
            if not connector:
                state = {
                    'state': 'unavailable', 'active': False, 'pending': False,
                    'active_known': False, 'pending_known': False,
                    'external': False, 'restart_required': None, 'mutable': False,
                    'capability_message': capability.message,
                    'message': display['connector_error']
                    or 'The DRM connector could not be identified safely.',
                }
            elif isinstance(snapshot, DisplayConnectionError):
                state = {
                    'connector': connector, 'state': 'unknown',
                    'active': False, 'pending': False,
                    'active_known': False, 'pending_known': False,
                    'external': False, 'restart_required': None, 'mutable': False,
                    'capability_message': capability.message,
                    'message': str(snapshot),
                }
            else:
                state = keep_display_manager.inspect(
                    connector, connector in desired, connector in managed,
                    snapshot=snapshot)
            states.append({**display, **state})
        return states

    def set_keep_display_connected(payload):
        if (not isinstance(payload, dict)
                or not {'display', 'enabled'} <= set(payload)
                or not set(payload) <= {'display', 'enabled', 'remove_external'}):
            raise ValueError('Invalid display connection request')
        display = payload['display']
        enabled = payload['enabled']
        remove_external = payload.get('remove_external', False)
        if (not isinstance(display, str) or not display.strip()
                or type(enabled) is not bool or type(remove_external) is not bool):
            raise ValueError('Invalid display connection request')
        if enabled and remove_external:
            raise ValueError(
                'External removal confirmation is only valid when disabling')
        output = next((
            item for item in equipment_snapshot.get('outputs', [])
            if isinstance(item, dict)
            and (item.get('path') == display or item.get('connector') == display)
        ), None)
        if output and isinstance(output.get('connector'), str):
            connector = validate_connector(output['connector'])
        elif output and output.get('connector_error'):
            raise RuntimeError(str(output['connector_error']))
        else:
            connector = identify_connector(display)
        was_managed = connector in runtime_config['keep_display_connected_managed']
        change = keep_display_manager.change(
            connector, enabled, was_managed, remove_external)
        desired = set(runtime_config['keep_display_connected'])
        owned = set(runtime_config['keep_display_connected_managed'])
        if enabled:
            desired.add(connector)
        else:
            desired.discard(connector)
        if change['managed']:
            owned.add(connector)
        else:
            owned.discard(connector)
        try:
            updated = save_config(config_path, {
                'schema_version': SCHEMA_VERSION,
                **runtime_config,
                'keep_display_connected': sorted(desired),
                'keep_display_connected_managed': sorted(owned),
            })
        except (OSError, ValueError) as error:
            if change['operation']:
                raise RuntimeError(
                    'Kernel arguments changed, but topCEC could not record ownership: '
                    f'{error}. Recheck the display state before retrying.') from error
            raise
        runtime_config.clear()
        runtime_config.update(updated)
        log('Display connector setting saved: '
            + connector + (' enabled' if enabled else ' disabled'))
        return updated

    window_snapshot_diagnostics = {}

    def report_window_snapshot_error(source, error):
        message = str(error)
        if window_snapshot_diagnostics.get(source) != message:
            window_snapshot_diagnostics[source] = message
            log(source + ': ' + message)

    class Receiver(dbus.service.Object):
        @dbus.service.method('net.local.CecActivity', in_signature='s', out_signature='')
        def Report(self, message):
            nonlocal focus, app_windows, app_windows_stamp
            message = str(message)
            if message.startswith('Fokus: '):
                new_focus = message[len('Fokus: '):].strip()
                if new_focus != focus:
                    focus = new_focus
                    # No comparison across focus boundaries.
                    for state in devices.values():
                        for axis in state['axes'].values():
                            axis.reset()
            elif message.startswith('Mouse-crossing: '):
                displays = message[len('Mouse-crossing: '):].partition(' | ')[0]
                origin, _, output = displays.partition(' -> ')
                if (origin not in ('unknown', 'ingen', '', output)
                        and output not in ('unknown', 'ingen', '')
                        and output in mouse_outputs(runtime_config)):
                    source = (f'KWin activity.js reportCursor() on {output!r} '
                              f'via Report({message!r})')
                    permitted, reason, pointer_source = kwin_pointer_eligible(
                        'pointer crossing', message[len('Mouse-crossing: '):], output)
                    if permitted:
                        activity(source + '; ' + pointer_source + '; ' + reason)
            elif message.startswith('Mouse-activity: '):
                output = message[len('Mouse-activity: '):].strip()
                if output in mouse_outputs(runtime_config) and output not in ('unknown', 'ingen', ''):
                    permitted, reason, pointer_source = kwin_pointer_eligible(
                        'pointer activity on', output, output)
                    if permitted:
                        activity(f'KWin cursor activity on {output!r}; '
                                 f'{pointer_source}; {reason}', allow_wake=False)
            elif (message == 'TV-aktivitet: mus'
                  and TARGET in mouse_outputs(runtime_config)):
                # Older bridges identify only the original default TV output.
                permitted, reason, pointer_source = kwin_pointer_eligible(
                    'legacy pointer activity on', TARGET, TARGET)
                if permitted:
                    activity(f'KWin cursor activity on {TARGET!r}; '
                             f'{pointer_source}; {reason}', allow_wake=False)
            elif message.startswith("Desktop-snapshot: "):
                first = mapping.snapshot_stamp is None
                raw_snapshot = message[len("Desktop-snapshot: "):]
                if not chromium_media.update_windows(raw_snapshot, time.monotonic()):
                    report_window_snapshot_error(
                        'Browser window snapshot unavailable', chromium_media.error)
                else:
                    window_snapshot_diagnostics.pop(
                        'Browser window snapshot unavailable', None)
                try:
                    app_windows = decode_windows(raw_snapshot)
                    app_windows_stamp = time.monotonic()
                except (ValueError, TypeError) as error:
                    app_windows_stamp = None
                    log('App window snapshot unavailable: ' + str(error))
                try:
                    payload = firefox_window_snapshot(raw_snapshot)
                except (ValueError, TypeError, OSError) as error:
                    mapping.snapshot_error = "Window processes could not be verified: " + str(error)
                    report_window_snapshot_error(
                        'Firefox window snapshot unavailable', mapping.snapshot_error)
                else:
                    window_snapshot_diagnostics.pop(
                        'Firefox window snapshot unavailable', None)
                    if mapping.snapshot(
                            payload, time.monotonic(),
                            getattr(payload, 'unknown_outputs', ())) and first:
                        log("Firefox live bridge connected; process identity verified")
            elif message.startswith('Firefox-snapshot: '):
                first = mapping.snapshot_stamp is None
                if mapping.snapshot(message[len('Firefox-snapshot: '):], time.monotonic()):
                    if first:
                        log('Firefox live bridge connected; receiving complete window reports')
            elif message.startswith('Firefox-media-snapshot: '):
                if not webextension_media.update(
                        message[len('Firefox-media-snapshot: '):], time.monotonic()):
                    log('Invalid Firefox WebExtension snapshot; using AT-SPI fallback')
            elif message.startswith('Firefox-vindu: '):
                payload = message[len('Firefox-vindu: '):]
                if ' | ' in payload:
                    output, title = payload.split(' | ', 1)
                    if title:
                        mapping.report(output.strip(), title, time.monotonic())

        @dbus.service.method('net.local.CecActivity', in_signature='', out_signature='s')
        def GetStatus(self):
            now = time.monotonic()
            policy_apps = merge_application_records(
                equipment_snapshot.get('apps') or [],
                list(inhibition_history.applications.values()),
                plasma_inhibitions.resolved_apps())
            report_ttl = runtime_config['mapping_ttl_seconds']
            extension_reports = {
                'firefox': (webextension_media.stamp is not None
                            and now - webextension_media.stamp <= report_ttl),
                **{
                    browser: any(
                        kind == browser and now - stamp <= report_ttl
                        for (kind, _instance), (_windows, stamp)
                        in chromium_media.snapshots.items())
                    for browser in BROWSERS
                },
            }
            return json.dumps({
                **status_snapshot, 'configuration_saved': config_path.is_file(),
                'settings_apply': 'live', 'process_id': os.getpid(),
                'browser_extension_reports': extension_reports,
                'event_log': list(event_log),
                'installed_apps': equipment_snapshot.get('apps'),
                'installed_apps_error': equipment_snapshot.get(
                    'apps_error', 'Installed app discovery has not completed'),
                'fullscreen_apps': fullscreen_apps(
                    app_windows, policy_apps)
                    if app_windows_stamp is not None
                    and now - app_windows_stamp <= mapping.ttl else [],
                'observed_apps': [
                    *observed_apps(
                        inhibition_history.names, policy_apps, plasma_inhibitions.requests),
                    *fallback_policy_apps([
                        *runtime_config['idle_inhibition_apps'],
                        *runtime_config['idle_inhibition_exceptions'],
                        *runtime_config['force_inhibition_apps'],
                        *(fallback_inhibition_id(request)
                          for request in plasma_inhibitions.requests
                          if is_screen_inhibition(request)
                          and fallback_inhibition_id(request) is not None),
                    ]),
                ],
                'active_inhibitor_apps': [
                    *observed_apps(
                        [request['app'] for request in plasma_inhibitions.requests
                         if is_screen_inhibition(request) and request['app'].strip()
                         and plasma_inhibitions.health(time.monotonic()) is None],
                        policy_apps),
                    *fallback_policy_apps(
                        fallback_inhibition_id(request)
                        for request in plasma_inhibitions.requests
                        if is_screen_inhibition(request)
                        and fallback_inhibition_id(request) is not None
                        and plasma_inhibitions.health(time.monotonic()) is None),
                ],
                'inhibition_history_error': inhibition_history.error,
            }, sort_keys=True)

        @dbus.service.method('net.local.CecActivity', in_signature='', out_signature='s')
        def GetConfig(self):
            return json.dumps({'schema_version': 1, **runtime_config}, sort_keys=True)

        @dbus.service.method('net.local.CecActivity', in_signature='', out_signature='s')
        def GetEquipment(self):
            return json.dumps(equipment_snapshot, sort_keys=True)

        @dbus.service.method('net.local.CecActivity', in_signature='', out_signature='s',
                             async_callbacks=('reply', 'fail'))
        def GetKeepDisplayStatus(self, reply, fail):
            def work():
                try:
                    # Status requests wait for a mutation reserved by this service.
                    keep_display_operation_lock.acquire()
                    keep_display_operation_lock.release()
                    with keep_display_data_lock:
                        result = json.dumps(keep_display_status())
                except (DisplayConnectionError, OSError, RuntimeError, ValueError) as error:
                    GLib.idle_add(lambda: (
                        fail(dbus.DBusException('Display connector status failed: '
                                                + str(error))), False)[1])
                else:
                    GLib.idle_add(lambda: (reply(result), False)[1])

            try:
                threading.Thread(target=work, daemon=True).start()
            except RuntimeError as error:
                fail(dbus.DBusException(
                    'Could not start display connector status read: ' + str(error)))

        @dbus.service.method('net.local.CecActivity', in_signature='s', out_signature='s',
                             async_callbacks=('reply', 'fail'))
        def SetKeepDisplayConnected(self, serialized_request, reply, fail):
            if not keep_display_operation_lock.acquire(blocking=False):
                fail(dbus.DBusException(
                    'A display connector configuration operation is already in progress.'))
                return

            def work():
                try:
                    with keep_display_data_lock:
                        request = json.loads(str(serialized_request))
                        config = set_keep_display_connected(request)
                        result = json.dumps({
                            'accepted': True,
                            'config': {'schema_version': SCHEMA_VERSION, **config},
                            'states': keep_display_status(),
                        }, sort_keys=True)
                except (DisplayConnectionError, OSError, RuntimeError, TypeError,
                        ValueError, json.JSONDecodeError) as error:
                    message = str(error)
                    log('Display connector setting failed: ' + message)
                    GLib.idle_add(lambda: (fail(dbus.DBusException(message)), False)[1])
                else:
                    GLib.idle_add(lambda: (reply(result), False)[1])
                finally:
                    keep_display_operation_lock.release()

            try:
                threading.Thread(target=work, daemon=True).start()
            except RuntimeError as error:
                keep_display_operation_lock.release()
                fail(dbus.DBusException(
                    'Could not start display connector configuration: ' + str(error)))

        @dbus.service.method('net.local.CecActivity', in_signature='s', out_signature='s',
                             async_callbacks=('reply', 'fail'))
        def SetupBrowser(self, payload, reply, fail):
            if not browser_setup_lock.acquire(blocking=False):
                fail(dbus.DBusException('Another browser setup is already in progress.'))
                return
            payload = str(payload)
            def work():
                try:
                    result = json.dumps(browser_setup(json.loads(payload)))
                except (ValueError, TypeError, RuntimeError) as error:
                    message = str(error)
                    log('Browser setup failed: ' + message)
                    GLib.idle_add(lambda: (fail(dbus.DBusException(message)), False)[1])
                else:
                    GLib.idle_add(lambda: (reply(result), False)[1])
                finally:
                    browser_setup_lock.release()
            try:
                threading.Thread(target=work, daemon=True).start()
            except RuntimeError as error:
                browser_setup_lock.release()
                fail(dbus.DBusException('Could not start browser setup: ' + str(error)))

        @dbus.service.method('net.local.CecActivity', in_signature='s', out_signature='s')
        def ApplySettings(self, serialized_config):
            try:
                requested = json.loads(str(serialized_config))
                if isinstance(requested, dict):
                    requested.setdefault('idle_inhibition_exceptions',
                                         runtime_config['idle_inhibition_exceptions'])
                config = validate_config(requested)
                if config.get('cec_enabled'):
                    config['require_snapshot'] = True
                saved = apply_live_settings(config)
            except (ValueError, TypeError, OSError, RuntimeError) as error:
                status_snapshot['settings_error'] = str(error)
                if isinstance(error, OSError) and error.filename in config['devices']:
                    status_snapshot['input_permission_help'] = input_permission_help(error)
                log('Live settings rejected; previous configuration retained: ' + str(error))
                raise dbus.DBusException(
                    'Settings not applied; previous configuration retained: ' + str(error))
            return json.dumps({
                'accepted': True,
                'applied_live': True,
                'config': {'schema_version': SCHEMA_VERSION, **saved},
            }, sort_keys=True)

        @dbus.service.method('net.local.CecActivity', in_signature='s', out_signature='s')
        def RequestPower(self, action):
            try:
                if startup_error:
                    raise RuntimeError(
                        'Monitor is configuration-only: ' + startup_error)
                request_manual_power(power, str(action),
                                     status_snapshot.get('fail_safe_reason'))
            except (RuntimeError, ValueError) as error:
                raise dbus.DBusException(str(error))
            return json.dumps({'accepted': True, 'action': str(action)})

    class BrowserReceiver(dbus.service.Object):
        @dbus.service.method('net.local.topcec.BrowserMedia', in_signature='s', out_signature='')
        def Report(self, payload):
            try:
                chromium_media.update(str(payload), time.monotonic())
            except (ValueError, TypeError, json.JSONDecodeError) as error:
                log('Invalid browser extension snapshot: ' + str(error))
                raise dbus.DBusException('Invalid browser extension snapshot: ' + str(error))

    bus = dbus.SessionBus()
    plasma_inhibitions = PlasmaInhibitions(bus, dbus)
    try:
        name = dbus.service.BusName('net.local.CecActivity', bus=bus,
                                   do_not_queue=True)
        receiver = Receiver(bus, '/net/local/CecActivity')
        media_bus = dbus.SessionBus(private=True)
        media_name = dbus.service.BusName('net.local.topcec.BrowserMedia', bus=media_bus,
                                         do_not_queue=True)
        media_receiver = BrowserReceiver(media_bus, '/net/local/topcec/BrowserMedia')
    except dbus.DBusException as error:
        log('Cannot own the D-Bus name. Stop the existing monitor first: ' + str(error))
        return 2

    if activity_provider_factory is None:
        activity_provider_factory = EvdevActivityProvider
    activity_provider: ActivityProviderContract = activity_provider_factory(
        ecodes, args.axis_deadzone_percent, args.rz_deadzone_percent,
        runtime_config['device_axis_deadzones'])

    try:
        for path in dict.fromkeys(runtime_config['devices'] if runtime_config['consider_input_devices'] else []):
            device = InputDevice(path)
            try:
                axes = activity_provider.seed(device, path)
                selector.register(device, selectors.EVENT_READ)
            except Exception:
                device.close()
                raise
            devices[device.fd] = {'path': path, 'identity': str(Path(path).resolve()),
                                  'device': device, 'axes': axes,
                                  'pointer': is_pointer_device(device, ecodes),
                                  'dropped': False}
    except OSError as error:
        startup_error = 'Cannot read input: ' + str(error)
        log(startup_error + '; configuration-only mode. No CEC commands will be sent.')
        for state in devices.values():
            state['device'].close()
        devices.clear()
        selector.close()
        selector = selectors.DefaultSelector()
        status_snapshot.update({
            'service': 'configuration-only',
            'cec_enabled': False,
            'fail_safe_reason': startup_error,
            'monitoring_error': startup_error,
            'scan_status': 'Monitoring has not started',
            'input_permission_help': input_permission_help(error),
        })

    configure_pointer_sources()
    if power is not None and not startup_error:
        power.refresh()
    loop = GLib.MainLoop()
    def poll():
        nonlocal worker, worker_started, next_scan, frames, scan_stamp
        nonlocal worker_labels, worker_generation
        nonlocal scan_error, previous_status, warning_reported, previous_playback
        nonlocal previous_unknown_status, previous_allowed_fallbacks
        nonlocal startup_error, selector
        plasma_inhibitions.set_applications(equipment_snapshot.get('apps') or [])
        plasma_inhibitions.poll(time.monotonic())
        diagnostics = plasma_inhibitions.identity_diagnostics()
        for message in diagnostics if isinstance(diagnostics, list) else []:
            log(message)
        inhibition_history.observe(plasma_inhibitions.requests, time.monotonic())
        if power and not startup_error:
            pointer_sources.poll(time.monotonic())
        if startup_error:
            try:
                if power is not None and (power.process is not None or power.pending == 'on'):
                    power.poll()
            except (OSError, subprocess.SubprocessError) as error:
                message = 'Paused monitor recovery failed: ' + str(error)
                if status_snapshot.get('settings_error') != message:
                    log(message)
                status_snapshot['settings_error'] = message
        try:
            for key, _ in selector.select(timeout=0):
                device = key.fileobj
                state = devices[device.fd]
                try:
                    events = device.read()
                    for event in events:
                        if event.type == ecodes.EV_SYN and event.code == ecodes.SYN_DROPPED:
                            state['dropped'] = True
                            continue
                        if state['dropped']:
                            if event.type == ecodes.EV_SYN and event.code == ecodes.SYN_REPORT:
                                # Discard queued pre-resync data: the ioctl below
                                # reads current state, potentially newer than it.
                                for _discard in events:
                                    pass
                                while True:
                                    try:
                                        for _discard in device.read():
                                            pass
                                    except BlockingIOError:
                                        break
                                state['axes'] = activity_provider.seed(device, state['path'])
                                state['dropped'] = False
                                break
                            continue
                        source = activity_provider.event_activity(
                            state, event, focus == target_output)
                        if source:
                            details = (source if event.type == ecodes.EV_KEY else
                                       f'event type={event.type} code={event.code} '
                                       f'value={event.value} ({source})')
                            activity(
                                f'evdev {getattr(device, "name", None)!r} at '
                                f'{state["path"]!r} (resolved {state["identity"]!r}): '
                                f'{details}')
                except BlockingIOError:
                    pass
            now = time.monotonic()
            if worker is not None and (
                    not runtime_config['firefox_audio_blocks_standby']
                    or worker_generation != scan_generation):
                if worker.poll() is None:
                    worker.kill()
                worker.communicate()
                worker = None
            if worker is not None:
                if worker.poll() is not None:
                    output, errors = worker.communicate()
                    try:
                        if worker_labels == args.mute_label:
                            frames = media_provider.decode_scan(output, errors, worker.returncode)
                            scan_stamp = now
                            scan_error = None
                    except Exception as error:
                        scan_error = str(error)
                    if worker_labels == args.mute_label and errors.strip() and not warning_reported:
                        log('AT-SPI scanner diagnostic: ' + errors.strip()[:800])
                        warning_reported = True
                    worker = None
                    next_scan = now + SCAN_INTERVAL if worker_labels == args.mute_label else now
                elif now - worker_started >= SCAN_TIMEOUT:
                    worker.kill()
                    worker.communicate()
                    worker = None
                    scan_error = 'AT-SPI did not respond within 5 seconds'
                    next_scan = now + SCAN_INTERVAL
            if (runtime_config['firefox_audio_blocks_standby']
                    and worker is None and now >= next_scan):
                command = [sys.executable, str(Path(__file__).resolve()), '--atspi-scan']
                for label in args.mute_label:
                    command += ['--mute-label', label]
                worker = subprocess.Popen(command, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True)
                worker_started = now
                worker_labels = list(args.mute_label)
                worker_generation = scan_generation
            reason = None
            unknown_app_statuses = []
            audible = False
            uncertain_audio = False
            firefox_audio_error = None
            allow_unknown_app_status = (
                runtime_config['allow_standby_on_unknown_app_status'])
            media_outputs = mouse_outputs(runtime_config)
            native_audio_states = [
                webextension_media.audio_state(mapping, now, output, mapping.ttl)
                for output in media_outputs
            ] if runtime_config['firefox_audio_blocks_standby'] else []
            if native_audio_states and all(state is not None for state in native_audio_states):
                audible = any(state[0] for state in native_audio_states)
                uncertain_audio = any(state[1] for state in native_audio_states)
                if uncertain_audio:
                    firefox_audio_error = (
                        'Firefox WebExtension reports audio, but its active window '
                        'cannot be uniquely matched to a KWin display')
                    unknown_app_statuses.append(firefox_audio_error)
                    if not allow_unknown_app_status:
                        reason = firefox_audio_error
            elif runtime_config['firefox_audio_blocks_standby'] and media_outputs:
                reason = scan_error
                if scan_stamp is None or now - scan_stamp > SCAN_MAX_AGE:
                    reason = reason or 'AT-SPI result is missing or stale'
                if reason is None:
                    if mapping.health(now, required=True) is None:
                        for message in match_diagnostics.update(
                                frames, mapping, now, scan_stamp):
                            log(message)
                    audio_states = [
                        media_provider.audio_state(frames, mapping, now, output)
                        for output in media_outputs
                    ]
                    audible = any(state[0] for state in audio_states)
                    uncertain_audio = any(state[1] for state in audio_states)
                    if uncertain_audio:
                        reason = (
                            'Firefox audio is active, but window mapping is '
                            'unknown, ambiguous or stale')
                    recent_titles = {
                        title for (title, _), stamp in mapping.reports.items()
                        if now - stamp <= mapping.ttl}
                    scanned_titles = {frame['title'] for frame in frames}
                    if recent_titles - scanned_titles:
                        reason = 'KWin windows are missing from AT-SPI; waiting for a match'
                    if not frames and mapping.reports:
                        reason = 'KWin reported Firefox, but AT-SPI found no frames'
                firefox_audio_error = reason
                if firefox_audio_error:
                    unknown_app_statuses.append(firefox_audio_error)
                    if allow_unknown_app_status:
                        reason = None
            mapping_error = mapping.health(now, args.require_snapshot)
            if (runtime_config['firefox_audio_blocks_standby']
                    or runtime_config['firefox_video_blocks_standby']):
                if mapping.identity_is_uncertain(media_outputs):
                    mapping_error = mapping_error or (
                        'Firefox window identity is unavailable on a monitored display')
            if mapping_error:
                unknown_app_statuses.append(mapping_error)
            if not allow_unknown_app_status:
                reason = reason or mapping_error
            if runtime_config['firefox_audio_blocks_standby'] and media_outputs:
                firefox_audio_error = firefox_audio_error or mapping_error
            inhibition_error = plasma_inhibitions.health(now)
            policy_apps = merge_application_records(
                equipment_snapshot.get('apps') or [],
                list(inhibition_history.applications.values()),
                plasma_inhibitions.resolved_apps())
            blocking_apps, allowed_fallback_apps = evaluate_inhibitions(
                plasma_inhibitions.requests if inhibition_error is None else [],
                runtime_config['idle_inhibition_exceptions'],
                policy_apps, app_windows,
                app_windows_stamp is not None
                and now - app_windows_stamp <= mapping.ttl,
                media_outputs, runtime_config['force_inhibition_apps'])
            blocking_apps.extend(forced_inhibitions(
                runtime_config['force_inhibition_apps'], policy_apps,
                app_windows, app_windows_stamp is not None
                and now - app_windows_stamp <= mapping.ttl, media_outputs))
            unknown_blocking_apps = [
                item for item in blocking_apps
                if item.get('identityUnknown') or item.get('locationUnknown')
            ]
            unknown_app_statuses.extend(
                f"{item['app']}: {item['reason']} (display or identity unknown)"
                for item in unknown_blocking_apps)
            if allow_unknown_app_status:
                blocking_apps = [
                    item for item in blocking_apps
                    if (item.get('forcePolicy')
                        or (not item.get('identityUnknown')
                            and not item.get('locationUnknown')))]
            video_enabled = runtime_config['firefox_video_blocks_standby'] and media_outputs
            pip_windows = []
            if video_enabled and mapping.health(now, required=True) is None:
                if (len(mapping.windows) > len(webextension_media.windows or [])
                        or any(window['title'] == PIP_CAPTION for window in mapping.windows)):
                    pip_windows = mapping.windows
            pip_players = firefox_pip.poll(now, pip_windows)
            if video_enabled:
                video_states = [
                    webextension_media.video_state(
                        mapping, now, output, mapping.ttl, pip_players)
                    for output in media_outputs
                ]
                if any(state is None for state in video_states):
                    message = 'Firefox video extension is unavailable or stale'
                    unknown_app_statuses.append(message)
                    if not allow_unknown_app_status:
                        reason = reason or message
                if any(state is not None and state[1] for state in video_states):
                    message = 'Firefox video state or display is unknown'
                    unknown_app_statuses.append(message)
                    if not allow_unknown_app_status:
                        reason = reason or message
                if any(state is not None and state[0] for state in video_states):
                    blocking_apps.append({
                        'app': 'Mozilla Firefox', 'reason': 'Video',
                        'mediaPlayback': True,
                        'identityUnknown': False, 'locationUnknown': False})
            browser_errors = {}
            browser_video_errors = {}
            for browser in runtime_config['chromium_audio_blocks_standby']:
                if not media_outputs:
                    continue
                playing, error = chromium_media.state(
                    browser, media_outputs, now, mapping.ttl)
                if error:
                    browser_errors[browser] = error
                    message = BROWSERS[browser][0] + ' audio: ' + error
                    unknown_app_statuses.append(message)
                    if not allow_unknown_app_status:
                        reason = reason or message
                elif playing:
                    blocking_apps.append({
                        'app': BROWSERS[browser][0], 'reason': 'Audio',
                        'mediaPlayback': True,
                        'identityUnknown': False, 'locationUnknown': False})
            for browser in runtime_config['chromium_video_blocks_standby']:
                if not media_outputs:
                    continue
                playing, error = chromium_media.state(
                    browser, media_outputs, now, mapping.ttl, video=True)
                if error:
                    browser_video_errors[browser] = error
                    message = BROWSERS[browser][0] + ' video: ' + error
                    unknown_app_statuses.append(message)
                    if not allow_unknown_app_status:
                        reason = reason or message
                elif playing:
                    blocking_apps.append({
                        'app': BROWSERS[browser][0], 'reason': 'Video',
                        'mediaPlayback': True,
                        'identityUnknown': False, 'locationUnknown': False})
            if media_outputs and inhibition_error:
                unknown_app_statuses.append(inhibition_error)
                if not allow_unknown_app_status:
                    reason = reason or inhibition_error
            if blocking_apps:
                reason = reason or ('App standby block: '
                                    + blocking_apps[0]['app'] + ' — '
                                    + blocking_apps[0]['reason'])
            reason = reason or startup_error
            if kde_settings:
                settings_error = kde_settings.poll(timer, now)
                if settings_error and getattr(kde_settings, 'fallback_active', False) is not True:
                    reason = reason or settings_error
                if timer.timeout is None and power and power.pending == 'off':
                    power.pending = None
                    timer.cancel_standby(now)
            if power and not startup_error:
                if reason and power.pending == 'off':
                    power.pending = None
                    timer.cancel_standby(now)
                power.poll()
                reason = reason or power.fault
                if power.process is not None:
                    reason = reason or 'Waiting for CEC power status from TV'
            if focus is None:
                reason = reason or 'Waiting for a focus report from KWin'
            if any(state['dropped'] for state in devices.values()):
                reason = reason or 'Waiting for input resynchronization'
            confirmed_audible = audible and not (
                allow_unknown_app_status and uncertain_audio)
            if confirmed_audible:
                activity('Firefox audio on a selected display')
            # Logging state is separate from activity and fail-safe decisions.
            # Unknown monitoring state must not be reported as playback stopping.
            if reason is None and confirmed_audible != previous_playback:
                log('Firefox playback on a selected display '
                    + ('started' if confirmed_audible else 'stopped'))
                previous_playback = confirmed_audible
            if reason != previous_status:
                log('FAIL-SAFE: ' + reason + '; standby blocked' if reason else
                    'FAIL-SAFE cleared; monitoring restored')
                previous_status = reason
            unique_unknown_statuses = list(dict.fromkeys(unknown_app_statuses))
            fallback_allow_messages = list(dict.fromkeys(
                item['app'] + ' — ' + item['reason']
                for item in allowed_fallback_apps))
            if fallback_allow_messages != previous_allowed_fallbacks:
                for message in fallback_allow_messages:
                    log('App standby allowed by fallback policy: ' + message)
                previous_allowed_fallbacks = fallback_allow_messages
            if unique_unknown_statuses != previous_unknown_status:
                if unique_unknown_statuses:
                    outcome = ('allowed by setting'
                               if allow_unknown_app_status else 'blocking standby')
                    log('App/browser status unknown (' + outcome + '): '
                        + '; '.join(unique_unknown_statuses))
                elif previous_unknown_status:
                    log('App/browser status restored')
                previous_unknown_status = unique_unknown_statuses
            message = timer.tick(now, uncertain=bool(reason))
            if message and not startup_error:
                if power:
                    power.request('off')
                else:
                    log(message)
            status_snapshot.update({
                'service': 'configuration-only' if startup_error else 'running',
                'cec_enabled': power is not None and not startup_error,
                **power_status(),
                'monitoring_error': startup_error,
                'plasma_timeout_read': bool(
                    kde_settings and kde_settings.value != 'unread'),
                'plasma_timeout_seconds': (
                    kde_settings.value
                    if kde_settings and type(kde_settings.value) is int else None),
                'plasma_timeout_fallback': bool(
                    kde_settings and
                    getattr(kde_settings, 'fallback_active', False) is True),
                'fail_safe_reason': reason,
                'playback_active': confirmed_audible,
                'firefox_audio_error': firefox_audio_error,
                'chromium_audio_errors': browser_errors,
                'chromium_video_errors': browser_video_errors,
                'blocking_apps': blocking_apps,
                'allowed_inhibitor_apps': allowed_fallback_apps,
                'unknown_app_statuses': unique_unknown_statuses,
                'unknown_app_status_allows_standby': (
                    allow_unknown_app_status and bool(unique_unknown_statuses)),
                'inhibitions_error': inhibition_error,
                'scan_status': (scan_error if runtime_config['firefox_audio_blocks_standby']
                                else 'Firefox audio detection disabled'),
            })
        except Exception as error:
            # An input disconnect or callback failure must never become silence.
            log('Monitor stopped fail-safe: ' + repr(error))
            startup_error = 'Monitoring input failed: ' + str(error)
            selector.close()
            selector = selectors.DefaultSelector()
            for state in devices.values():
                state['device'].close()
            devices.clear()
            if power is not None and power.pending == 'off':
                power.pending = None
                timer.cancel_standby(time.monotonic())
            status_snapshot.update({
                'service': 'configuration-only', 'cec_enabled': False,
                'fail_safe_reason': startup_error, 'scan_status': 'Monitoring paused',
                'monitoring_error': startup_error,
                'input_permission_help': input_permission_help(error) if isinstance(error, OSError) else None,
            })
            return True
        return True

    timeout_description = (
        'KDE-managed display timeout (AC power)' if kde_settings else
        'automatic standby disabled' if timer.timeout is None else
        f'{timer.timeout:g}-second inactivity timeout')
    if startup_error:
        log('Configuration remains available over D-Bus; save corrected settings '
            'in the GUI to resume monitoring without a restart.')
    else:
        log(('LIVE CEC; ' if power else 'SIMULATION; ') + timeout_description + '.')
        if not power:
            log('No CEC commands will be sent. Press Ctrl+C to stop.')
        log('Requires an existing KWin bridge. Firefox must expose configured mute-tab labels for AT-SPI fallback.')
    try:
        GLib.timeout_add(100, poll)
        GLib.timeout_add(500, poll_equipment)
        loop.run()
    except KeyboardInterrupt:
        pass
    finally:
        firefox_pip.close()
        pointer_sources.close()
        if equipment_worker is not None:
            if equipment_worker.poll() is None:
                equipment_worker.kill()
            equipment_worker.communicate()
            equipment_output.close()
        if worker is not None:
            if worker.poll() is None:
                worker.kill()
            worker.communicate()
        for state in devices.values():
            state['device'].close()
        selector.close()
        # Keep D-Bus objects referenced for the entire loop lifetime.
        del receiver, name, media_receiver, media_name
        media_bus.close()
        if kde_settings:
            kde_settings.close()
        if power and (not startup_error or power.process is not None or power.may_be_off):
            power.close()
        log('Monitor stopped.' if power else 'Simulation stopped. No CEC commands sent.')
    return 0


def self_test():
    import unittest
    from types import SimpleNamespace

    test_output = 'DP-3'

    class Checks(unittest.TestCase):
        def permission_guidance(self, *, device_gid=50, mode=stat.S_IFCHR | 0o660,
                                members=(), process_groups=(), primary_gid=100,
                                group_exists=True):
            from unittest.mock import patch

            group = SimpleNamespace(gr_gid=50, gr_mem=members)
            user = SimpleNamespace(pw_name='test-user', pw_gid=primary_gid)
            with patch.object(os, 'stat', return_value=SimpleNamespace(
                    st_gid=device_gid, st_mode=mode)), \
                    patch.object(grp, 'getgrnam', return_value=group,
                                 side_effect=None if group_exists else KeyError('input')), \
                    patch.object(pwd, 'getpwuid', return_value=user), \
                    patch.object(os, 'getgroups', return_value=list(process_groups)), \
                    patch.object(os, 'getgid', return_value=primary_gid), \
                    patch.dict(globals(), {'log': lambda message: None}):
                return input_permission_help(PermissionError(
                    13, 'Permission denied', '/dev/input/event10'))

        def test_input_group_command_requires_verified_device_permissions(self):
            result = self.permission_guidance()
            self.assertEqual(result['path'], '/dev/input/event10')
            self.assertEqual(result['command'], 'sudo usermod -aG input -- test-user')
            self.assertIn('keyboard and other input events', result['message'])
            self.assertIn('Fully log out and log back in', result['message'])
            self.assertIn('user manager persists', result['message'])
            self.assertIn('intended input device', result['message'])
            self.assertIn('host terminal', result['message'])
            for arguments in (
                    {'group_exists': False}, {'device_gid': 70},
                    {'mode': stat.S_IFCHR | 0o600},
                    {'mode': stat.S_IFREG | 0o660}):
                with self.subTest(arguments=arguments):
                    self.assertEqual(
                        self.permission_guidance(**arguments)['command'], '')

        def test_vendor_only_group_command(self):
            import tempfile
            with tempfile.TemporaryDirectory() as directory:
                local = Path(directory) / 'group'
                vendor = Path(directory) / 'vendor'
                local.write_text('root:x:0:\n')
                vendor.write_text('input:x:50:\n')
                command, atomic = input_group_command(
                    'test-user', 50, local, vendor)
                self.assertTrue(atomic)
                script = shlex.split(command)
                self.assertEqual(script[:3], ['sudo', 'sh', '-c'])
                self.assertIn("if ! grep -q '^input:' /etc/group", script[3])
                self.assertIn('usermod -aG input -- test-user', script[3])
                local.write_text('input:x:50:test-user\n')
                self.assertEqual(input_group_command('test-user', 50, local, vendor),
                                 ('sudo usermod -aG input -- test-user', False))
                local.write_text('root:x:0:\n')
                self.assertFalse(input_group_command('test-user', 51, local, vendor)[1])

        def test_input_group_membership_and_session_are_distinguished(self):
            result = self.permission_guidance(members=['test-user'])
            self.assertEqual(result['command'], '')
            self.assertIn('already belongs to input', result['message'])
            self.assertIn('log out and log back in', result['message'])
            result = self.permission_guidance(process_groups=[50])
            self.assertEqual(result['command'], '')
            self.assertIn('already has the input group', result['message'])
            self.assertIn('ACLs', result['message'])
            result = self.permission_guidance(primary_gid=50)
            self.assertEqual(result['command'], '')
            self.assertIn('already has the input group', result['message'])

        def test_uninspectable_or_missing_input_does_not_suggest_group_changes(self):
            from unittest.mock import patch

            with patch.object(os, 'stat', side_effect=OSError('unavailable')), \
                    patch.dict(globals(), {'log': lambda message: None}):
                result = input_permission_help(PermissionError(
                    13, 'Permission denied', '/dev/input/event10'))
            self.assertEqual(result['command'], '')
            self.assertIn('selected input path', result['message'])
            result = input_permission_help(FileNotFoundError(
                2, 'No such file', '/dev/input/event10'))
            self.assertEqual(result['command'], '')

        def test_configurable_timeout(self):
            timer = Timer(0, timeout=600)
            self.assertIsNone(timer.tick(60))
            self.assertIsNone(timer.tick(599))
            self.assertIn('600', timer.tick(600))
            timer.activity(601)
            timer.timeout = None
            self.assertIsNone(timer.tick(100000))
            self.assertFalse(timer.expired)

        def test_timer(self):
            timer = Timer(0, timeout=60)
            self.assertIsNone(timer.tick(59.9))
            self.assertIn('TV in standby', timer.tick(60))
            self.assertIsNone(timer.tick(61))
            self.assertIn('TV on', timer.activity(62))
            self.assertIsNone(timer.activity(63))

        def test_fail_safe(self):
            timer = Timer(0, timeout=60)
            self.assertIsNone(timer.tick(100, True))
            self.assertIsNone(timer.tick(159))
            self.assertIn('TV in standby', timer.tick(160))
            self.assertIsNone(timer.tick(170, True))
            self.assertTrue(timer.expired)  # Uncertainty alone never wakes TV.

        def test_axes(self):
            a = Axis(SimpleNamespace(min=0, max=65535, fuzz=2, value=30000),
                     deadzone_percent=0.15)
            self.assertFalse(a.update(30001, True))
            self.assertFalse(a.update(50000, False))
            self.assertFalse(a.update(50001, True))
            self.assertFalse(a.update(-100000, True))
            self.assertFalse(a.update(50002, True))
            self.assertTrue(a.update(50100, True))
            a.update(50150, True)
            a.reset()
            self.assertFalse(a.update(50151, True))
            # Low-range hat axes still work; axes/devices never share state.
            b = Axis(SimpleNamespace(min=-1, max=1, fuzz=0, value=0))
            self.assertTrue(b.update(1, True))
            self.assertEqual(a.current, 50151)

        def test_scan_warning(self):
            frames = [{'title': 'Firefox', 'audio': True}]
            output = json.dumps({'ok': True, 'frames': frames})
            self.assertEqual(decode_scan(output, 'dbind-WARNING: stale socket', 0), frames)
            with self.assertRaises(RuntimeError):
                decode_scan(json.dumps({'ok': True, 'frames': []}), 'warning', 0)
            with self.assertRaises(RuntimeError):
                decode_scan(json.dumps({'ok': False, 'error': 'unreadable'}), '', 1)
            with self.assertRaises(RuntimeError):
                decode_scan(json.dumps({'ok': True, 'frames': [{}]}), '', 0)
            with self.assertRaises(ValueError):
                decode_scan('invalid JSON', '', 0)

        def test_atspi_frames(self):
            from unittest.mock import patch

            class Node:
                def __init__(self, role, name='', children=(), attributes=()):
                    self.role, self.name, self.children = role, name, children
                    self.childCount = len(children)
                    self.attributes = attributes

                def getAttributes(self):
                    return self.attributes

                def getRoleName(self):
                    return self.role

                def getChildAtIndex(self, index):
                    return self.children[index]

                def getState(self):
                    return SimpleNamespace(contains=lambda state: False)

                def get_process_id(self):
                    return 10

            class UnresponsiveApp:
                def get_process_id(self):
                    return 20

                @property
                def name(self):
                    return 'Unrelated'

            quiet = Node('frame', 'PSLive — Mozilla Firefox', [
                Node('page tab', 'PSLive'),
                Node('document web', children=[Node('button', 'Mute tab')])])
            sounding = Node('frame', 'Advanced Preferences — Mozilla Firefox', [
                Node('page tab', 'Advanced Preferences'),
                Node('page tab', 'Background YouTube', [Node('button', 'Mute tab')])])
            indicator = Node('frame', 'Localized sharing indicator',
                             attributes=["id:webrtcIndicator", "tag:html"])
            app = Node('application', 'Firefox', [quiet, indicator, sounding])
            desktop = Node('desktop', children=[UnresponsiveApp(), app])
            fake = SimpleNamespace(STATE_DEFUNCT=99,
                                   Registry=SimpleNamespace(getDesktop=lambda n: desktop))
            executable = lambda pid: {10: '/usr/lib/firefox/firefox',
                                      20: '/usr/bin/unrelated'}[pid]
            with patch.dict(sys.modules, {'pyatspi': fake}):
                result = scan_atspi(['Mute tab'], executable)
                for attributes in ((), ["id:main-window", "tag:html"],
                                   ["id:webrtcIndicator", "tag:button"]):
                    indicator.attributes = attributes
                    with self.assertRaises(RuntimeError):
                        scan_atspi(['Mute tab'], executable)
                indicator.attributes = ["id:webrtcIndicator", "tag:html"]
                self.assertEqual(
                    scan_atspi(['Mute tab'],
                               lambda pid: (_ for _ in ()).throw(OSError('denied'))),
                    result)
            class AmbiguousApp(UnresponsiveApp):
                @property
                def name(self):
                    return ''
            desktop.children = [AmbiguousApp(), app]
            with patch.dict(sys.modules, {'pyatspi': fake}):
                with self.assertRaises(OSError):
                    scan_atspi(['Mute tab'],
                               lambda pid: (_ for _ in ()).throw(OSError('denied')))
            self.assertEqual(result, [
                {'title': quiet.name, 'audio': False},
                {'title': sounding.name, 'audio': True}])

        def test_flatpak_firefox_atspi_proxy(self):
            from unittest.mock import patch

            firefox_scope = 'app.slice/app-flatpak-org.mozilla.firefox-123.scope'
            other_scope = 'app.slice/app-flatpak-org.example.Other-123.scope'
            files = {
                '/proc/10/cgroup': f'0::/{firefox_scope}\n',
                '/proc/20/cgroup': f'0::/{other_scope}\n',
                f'/sys/fs/cgroup/{firefox_scope}/cgroup.procs': '10\n30\n40\n',
            }
            executables = {10: '/usr/bin/xdg-dbus-proxy', 20: '/usr/bin/xdg-dbus-proxy',
                           40: '/app/lib/firefox/firefox-bin'}

            def executable(pid):
                if pid not in executables:
                    raise FileNotFoundError(pid)
                return executables[pid]

            with patch.object(Path, 'read_text', lambda path: files[str(path)]):
                self.assertTrue(is_firefox_accessible_process(10, executable))
                self.assertFalse(is_firefox_accessible_process(20, executable))
                del executables[40]
                self.assertFalse(is_firefox_accessible_process(10, executable))

        def test_process_window_identity(self):
            rows = [{"pid": 10, "title": "Web App", "output": test_output},
                    {"pid": 20, "title": "Firefox fake title", "output": test_output,
                     "desktop": "example", "class": "example"}]
            paths = {10: "/app/lib/firefox/firefox-bin", 20: "/app/chromium/chrome"}
            self.assertEqual(json.loads(firefox_window_snapshot(json.dumps(rows), paths.__getitem__)),
                             [{"title": "Web App", "output": test_output}])
            def inaccessible(pid):
                raise ProcessLookupError("process disappeared")
            self.assertEqual(json.loads(firefox_window_snapshot(
                json.dumps([rows[0]]), inaccessible)), [])
            def denied(pid):
                raise PermissionError("denied")
            ambiguous = firefox_window_snapshot(json.dumps([rows[0]]), denied)
            self.assertEqual(json.loads(ambiguous), [])
            self.assertEqual(ambiguous.unknown_outputs, {test_output})
            ambiguous_mapping = Mapping(15)
            self.assertTrue(ambiguous_mapping.snapshot(
                ambiguous, 10, ambiguous.unknown_outputs))
            self.assertTrue(ambiguous_mapping.identity_is_uncertain([test_output]))
            self.assertFalse(ambiguous_mapping.identity_is_uncertain(['other']))
            browser_rows = [
                {"pid": 10, "title": "Verified by metadata", "output": test_output,
                 "desktop": "org.mozilla.firefox", "class": "firefox"},
                {"pid": 20, "title": "Authentication", "output": test_output,
                 "desktop": "org.example.authentication", "class": "authentication"},
                {"pid": 30, "title": "Unidentified", "output": test_output},
            ]
            mixed = firefox_window_snapshot(json.dumps(browser_rows), denied)
            self.assertEqual(json.loads(mixed),
                [{"title": "Verified by metadata", "output": test_output}])
            self.assertEqual(mixed.unknown_outputs, {test_output})
            for pid in (0, -1, True, "10", None):
                rows[0]["pid"] = pid
                with self.assertRaises(ValueError):
                    firefox_window_snapshot(json.dumps(rows), paths.__getitem__)

        def test_snapshots(self):
            m = Mapping(15)
            self.assertIsNotNone(m.health(0, True))
            self.assertTrue(m.snapshot(json.dumps([{'title': 'A', 'output': test_output}]), 0))
            self.assertEqual(m.output('A', Counter({'A': 1}), 1), test_output)
            # Rename removes the old title immediately, not after a TTL.
            m.snapshot(json.dumps([{'title': 'B', 'output': test_output}]), 2)
            self.assertNotIn(('A', test_output), m.reports)
            # A move replaces the previous output instead of creating ambiguity.
            m.snapshot(json.dumps([{'title': 'B', 'output': 'HDMI-A-1'}]), 3)
            self.assertEqual(m.output('B', Counter({'B': 1}), 4), 'HDMI-A-1')
            m.report(test_output, 'B', 4)
            self.assertEqual(len(m.reports), 1)
            rows = [{'title': 'B', 'output': test_output}] * 2
            m.snapshot(json.dumps(rows), 5)
            self.assertIsNone(m.output('B', Counter({'B': 1}), 6))
            self.assertFalse(m.snapshot('[{}]', 7))
            self.assertIsNotNone(m.health(7))
            self.assertTrue(m.snapshot('[]', 8))
            self.assertEqual(m.reports, {})
            self.assertIsNone(m.health(9, True))
            self.assertIsNotNone(m.health(24, True))

        def test_axis_deadzone(self):
            wheel = Axis(SimpleNamespace(min=0, max=65535, fuzz=0, value=32768))
            self.assertEqual(wheel.threshold, 1311)
            for value in [32700, 32800, 33000, 32500, 32768] * 100:
                self.assertFalse(wheel.update(value, True))
            self.assertTrue(wheel.update(34200, True))
            pedal = Axis(SimpleNamespace(min=0, max=255, fuzz=0, value=255))
            self.assertEqual(pedal.threshold, 6)
            for value in [254, 253, 255, 250, 252, 255] * 100:
                self.assertFalse(pedal.update(value, True))
            self.assertTrue(pedal.update(240, True))
            # Off-screen changes always refresh the baseline, without activity.
            self.assertFalse(pedal.update(100, False))
            self.assertFalse(pedal.update(102, True))
            pedal.reset()
            self.assertFalse(pedal.update(103, True))
            noisy = Axis(SimpleNamespace(min=0, max=255, fuzz=5, value=255))
            self.assertEqual(noisy.threshold, 11)

        def test_rz_rest_noise(self):
            # Exercise several startup baselines across the observed rest band.
            for initial in (246, 249, 255):
                axis = Axis(SimpleNamespace(min=0, max=255, fuzz=0, value=initial),
                            deadzone_percent=5.0)
                self.assertEqual(axis.threshold, 13)
                for value in [255, 249, 248, 247, 246, 255] * 100:
                    self.assertFalse(axis.update(value, True))
                self.assertTrue(axis.update(220, True))
                self.assertTrue(axis.update(255, True))
                for value in [249, 246, 255] * 10:
                    self.assertFalse(axis.update(value, True))

        def test_match_diagnostics(self):
            m = Mapping(15)
            m.snapshot(json.dumps([{'title': 'New title', 'output': test_output}]), 10)
            frames = [{'title': 'Old title', 'audio': True}]
            diag = MatchDiagnostics()
            lines = diag.update(frames, m, 11, 10.5)
            details = json.loads(lines[1].split(': ', 1)[1])
            self.assertEqual(details['mangler_i_AT_SPI'], ['New title'])
            self.assertEqual(details['bare_i_AT_SPI'], ['Old title'])
            self.assertEqual(details['KWin'][0]['skjerm'], test_output)
            self.assertIn('0.5 s', lines[0])
            self.assertEqual(diag.update(frames, m, 12, 10.5), [])
            resolved = [{'title': 'New title', 'audio': True}]
            self.assertIn('2.0 s', diag.update(resolved, m, 13, 12)[0])
            self.assertEqual(diag.update(resolved, m, 14, 12), [])
            # Diagnostics must not change the matching input or its result.
            self.assertEqual(m.output('New title', Counter({'New title': 1}), 14), test_output)

        def run_monitor_steps(self, steps, diagnostics_enabled=True, config_path=None,
                              timeout=int(DEFAULT_TIMEOUT), target=test_output,
                              input_error=None, recovery_action=None,
                              input_error_after=0, equipment_result=None,
                              equipment_failure=None, equipment_updates=None,
                              input_event=None, pointer_attribution=None):
            from unittest.mock import Mock, patch

            clock = SimpleNamespace(now=0)
            context = SimpleNamespace(receiver=None, poll=None)
            workers = []
            messages = []
            timer = Timer(0, timeout=timeout)
            mapping = Mapping(15)
            diagnostics = MatchDiagnostics()
            update = Mock(wraps=diagnostics.update) if diagnostics_enabled else Mock(return_value=[])
            power = Mock(fault=None, process=None, pending=None, may_be_off=False)

            class Object:
                def __init__(self, *args):
                    if args[1] == '/net/local/CecActivity':
                        context.receiver = self

            def timeout_add(interval, callback):
                if interval == 100:
                    context.poll = callback
                else:
                    context.equipment_poll = callback

            def main_loop():
                if equipment_updates:
                    for inventory in equipment_updates:
                        worker_count = len(workers)
                        context.equipment_poll()
                        self.assertEqual(len(workers), worker_count + 1)
                        workers[-1].poll.return_value = 0
                        context.equipment_poll()
                        self.assertEqual(json.loads(context.receiver.GetEquipment()), inventory)
                        context.equipment_poll()
                        self.assertEqual(len(workers), worker_count + 1)
                        clock.now += 10
                if equipment_result is not None or equipment_failure:
                    self.assertIn('not completed', json.loads(
                        context.receiver.GetEquipment())['errors'][0])
                    context.equipment_poll()
                    equipment_process = workers[-1]
                    if equipment_failure == 'timeout':
                        clock.now = 9
                    else:
                        equipment_process.poll.return_value = 0
                    if equipment_failure == 'exit':
                        equipment_process.returncode = 1
                    context.equipment_poll()
                    if equipment_failure:
                        self.assertTrue(json.loads(
                            context.receiver.GetEquipment())['errors'])
                    else:
                        self.assertEqual(json.loads(
                            context.receiver.GetEquipment()), equipment_result)
                    worker_count = len(workers)
                    context.equipment_poll()
                    self.assertEqual(len(workers), worker_count)
                if recovery_action:
                    modules['evdev'].InputDevice.side_effect = None
                    recovery_action(context.receiver)
                if input_error:
                    self.assertIsNotNone(context.poll)
                    if not recovery_action:
                        self.assertTrue(context.poll())
                    return
                for step in steps:
                    now, snapshot, scan, *optional = step
                    clock.now = now
                    if snapshot is not None:
                        context.receiver.Report('Firefox-snapshot: ' + snapshot)
                    if optional and optional[0] is not None:
                        context.receiver.Report(
                            'Firefox-media-snapshot: ' + optional[0])
                    if len(optional) > 1 and optional[1] is not None:
                        context.receiver.Report('Fokus: ' + optional[1])
                    if len(optional) > 2:
                        for message in optional[2]:
                            context.receiver.Report(message)
                    if scan is not None:
                        output, errors, returncode = scan
                        workers[-1].poll.return_value = returncode
                        workers[-1].returncode = returncode
                        workers[-1].communicate.return_value = (output, errors)
                    self.assertTrue(context.poll())

            def start_worker(*args, **kwargs):
                if equipment_updates and str(args[0][-1]).endswith('/equipment.py'):
                    kwargs['stdout'].write(json.dumps(equipment_updates[len(workers)]))
                    kwargs['stdout'].flush()
                if (equipment_result is not None or equipment_failure) and str(args[0][-1]).endswith('/equipment.py'):
                    kwargs['stdout'].write(
                        'invalid' if equipment_failure else json.dumps(equipment_result))
                    kwargs['stdout'].flush()
                worker = Mock(returncode=0)
                worker.poll.return_value = None
                worker.communicate.return_value = ('', '')
                workers.append(worker)
                return worker

            session_bus = Mock()
            service = SimpleNamespace(
                Object=Object, BusName=Mock(),
                method=lambda *args, **kwargs: lambda method: method)
            plasma_properties = Mock()
            plasma_properties.Get.side_effect = (
                lambda *args, reply_handler, **kwargs: reply_handler([]))
            dbus = SimpleNamespace(
                service=service, SessionBus=Mock(return_value=session_bus),
                Interface=Mock(return_value=plasma_properties), DBusException=RuntimeError)
            loop = Mock()
            loop.run.side_effect = main_loop
            glib = SimpleNamespace(MainLoop=lambda: loop, timeout_add=timeout_add)
            device = Mock(fd=10)
            device.name = 'Test keyboard'
            device.capabilities.return_value = (
                {2: [0, 1], 1: [0x110]} if pointer_attribution else {})
            selector = Mock()
            selector.select.return_value = []
            if input_event is not None:
                selector.select.side_effect = [[(SimpleNamespace(fileobj=device), 1)]]
                device.read.return_value = iter([input_event])
            pointer_sources = Mock()
            pointer_sources.selected_identities = set()
            pointer_sources.configure.side_effect = (
                lambda identities: setattr(
                    pointer_sources, 'selected_identities', set(identities)))
            pointer_sources.attribute.return_value = pointer_attribution or {
                'status': 'unknown', 'reason': 'no recent pointer input event'}
            pointer_sources.describe.side_effect = lambda attribution: (
                (f"{attribution['name']} at {attribution['path']!r} "
                 f"(resolved {attribution['identity']!r}, "
                 f"{attribution['confidence']} confidence, "
                 f"{attribution['age'] * 1000:.0f} ms before report)")
                if attribution['status'] == 'identified'
                else attribution['status'] + ' (' + attribution['reason'] + ')')
            modules = {
                'dbus': dbus, 'dbus.service': service,
                'dbus.mainloop': SimpleNamespace(),
                'dbus.mainloop.glib': SimpleNamespace(DBusGMainLoop=Mock()),
                'gi': SimpleNamespace(), 'gi.repository': SimpleNamespace(GLib=glib),
                'evdev': SimpleNamespace(InputDevice=Mock(return_value=device),
                                         ecodes=SimpleNamespace(EV_ABS=3, EV_KEY=1,
                                                                EV_SYN=0, SYN_DROPPED=3,
                                                                ABS_RZ=2, ABS_MT_SLOT=47,
                                                                ABS={})),
            }
            if input_error:
                modules['evdev'].InputDevice.side_effect = (
                    [device] * input_error_after + [input_error])
            args = SimpleNamespace(kde_timeout=False, cec=True, cec_port='unused',
                                   mapping_ttl=15, require_snapshot=True, device=['unused'],
                                   firefox_audio_blocks_standby=True,
                                   mute_label=['Mute tab'], axis_deadzone_percent=2.0,
                                   rz_deadzone_percent=5.0,
                                   timeout_seconds=timeout,
                                   target=target,
                                   config=str(config_path) if config_path else None)
            if input_error_after:
                args.device = ['first-input', 'unreadable-input']
            if config_path and config_path.exists():
                stored = load_config(config_path)
                args.device = stored['devices']
                args.target = stored['target_output']
            with patch.dict(sys.modules, modules), \
                    patch.dict(globals(), {
                        'Timer': Mock(return_value=timer), 'CecPower': Mock(return_value=power),
                        'Mapping': Mock(return_value=mapping),
                        'MatchDiagnostics': Mock(return_value=diagnostics),
                        'PointerSourceTracker': Mock(return_value=pointer_sources),
                        'input_permission_help': Mock(return_value={
                            'message': 'Host input permission guidance', 'command': ''}),
                        'log': messages.append}), \
                    patch.object(diagnostics, 'update', update), \
                    patch.object(time, 'monotonic', lambda: clock.now), \
                    patch.object(selectors, 'DefaultSelector',
                                 side_effect=[selector] + [Mock(select=Mock(return_value=[])) for _ in range(10)]), \
                    patch.object(subprocess, 'run', return_value=SimpleNamespace(
                        returncode=0, stdout='', stderr='')) as command_run, \
                    patch.object(subprocess, 'Popen', side_effect=start_worker):
                self.assertEqual(run(args), 0)
            return SimpleNamespace(
                messages=[message for message in messages if message.startswith('MATCH-DIAG:')],
                all_messages=messages, diagnostics=diagnostics, update=update,
                timer=vars(timer), mapping=vars(mapping), power_calls=power.mock_calls,
                receiver=context.receiver, power=power, command_run=command_run,
                device=device, selector=selector, workers=workers,
                status=json.loads(context.receiver.GetStatus()))

        def test_equipment_api_is_cached_and_available_after_input_failure(self):
            inventory = {
                'outputs': [{'path': 'DP-2', 'label': 'DP-2'}],
                'adapters': [], 'inputs': [], 'errors': [],
            }
            result = self.run_monitor_steps(
                [], input_error=PermissionError(13, 'Permission denied'),
                equipment_result=inventory)
            self.assertEqual(json.loads(result.receiver.GetEquipment()), inventory)
            result.power.poll.assert_not_called()
            result.power.request.assert_not_called()

        def test_equipment_failures_are_reported_without_disabling_configuration(self):
            for failure in ('invalid', 'exit', 'timeout'):
                with self.subTest(failure=failure):
                    result = self.run_monitor_steps(
                        [], input_error=PermissionError(13, 'Permission denied'),
                        equipment_failure=failure)
                    inventory = json.loads(result.receiver.GetEquipment())
                    self.assertEqual(inventory['outputs'], [])
                    self.assertIn('failed', inventory['errors'][0])
                    self.assertEqual(result.status['service'], 'configuration-only')
                    self.assertTrue(json.loads(result.receiver.GetConfig()))
                    if failure == 'timeout':
                        result.workers[0].kill.assert_called_once()

        def test_equipment_cache_refreshes_for_plug_unplug_and_replug(self):
            connected = {
                'outputs': [{'path': 'DP-2', 'label': 'DP-2'}],
                'adapters': [{'path': '/dev/serial/by-id/CEC', 'label': 'CEC'}],
                'inputs': [{'path': '/dev/input/by-id/keyboard', 'label': 'Keyboard'}],
                'errors': [],
            }
            empty = {'outputs': [], 'adapters': [], 'inputs': [], 'errors': []}
            result = self.run_monitor_steps(
                [], input_error=PermissionError(13, 'Permission denied'),
                equipment_updates=[connected, empty, connected])
            self.assertEqual(len(result.workers), 4)
            self.assertEqual(json.loads(result.receiver.GetEquipment()), connected)
            result.power.poll.assert_not_called()
            result.power.request.assert_not_called()

        def test_input_startup_failure_keeps_configuration_api_without_cec(self):
            import tempfile

            for error in (
                    PermissionError(13, 'Permission denied', '/dev/input/event10'),
                    FileNotFoundError(2, 'No such file', '/dev/input/event10')):
                with self.subTest(error=error), tempfile.TemporaryDirectory() as directory:
                    path = Path(directory) / 'config.json'

                    def configure(receiver):
                        status = json.loads(receiver.GetStatus())
                        self.assertEqual(status['service'], 'configuration-only')
                        self.assertFalse(status['cec_enabled'])
                        self.assertIn(str(error), status['fail_safe_reason'])
                        self.assertEqual(status['input_permission_help']['message'],
                                         'Host input permission guidance')
                        initial = json.loads(receiver.GetConfig())
                        self.assertFalse(status['configuration_saved'])
                        self.assertTrue(initial['cec_enabled'])
                        for action in ('on', 'off'):
                            with self.assertRaisesRegex(RuntimeError, 'configuration-only'):
                                receiver.RequestPower(action)
                        receiver.Report('Mouse-activity: ' + test_output)
                        config = {
                            **initial, 'target_output': 'DP-1',
                            'devices': ['/dev/input/by-id/selected-keyboard'],
                        }
                        result = json.loads(receiver.ApplySettings(json.dumps(config)))
                        self.assertTrue(result['accepted'])
                        self.assertTrue(json.loads(receiver.GetStatus())['configuration_saved'])
                        self.assertEqual(
                            json.loads(receiver.GetConfig())['devices'],
                            config['devices'])

                    result = self.run_monitor_steps(
                        [], config_path=path, input_error=error,
                        recovery_action=configure)
                    result.power.request.assert_not_called()
                    result.power.activity.assert_not_called()
                    result.power.poll.assert_not_called()
                    result.power.close.assert_called_once()
                    result.command_run.assert_not_called()
                    self.assertEqual(
                        json.loads(path.read_text())['target_output'], 'DP-1')
                    restarted = self.run_monitor_steps(
                        [], config_path=path, input_error=error)
                    self.assertTrue(restarted.status['configuration_saved'])
                    self.assertEqual(restarted.status['service'], 'configuration-only')
                    self.assertEqual(restarted.status['monitoring_error'],
                                     'Cannot read input: ' + str(error))
                    self.assertIn('firefox_audio_error', restarted.status)
                    self.assertIn('blocking_apps', restarted.status)
                    self.assertEqual(
                        json.loads(restarted.receiver.GetConfig())['devices'],
                        ['/dev/input/by-id/selected-keyboard'])

        def test_configuration_only_reports_blockers_without_cec_control(self):
            from unittest.mock import Mock, patch

            blocker = {
                'app': 'Player', 'reason': 'Audio',
                'identityUnknown': False, 'locationUnknown': False,
            }
            with patch.dict(globals(), {
                    'evaluate_inhibitions': Mock(return_value=([blocker], []))}):
                result = self.run_monitor_steps(
                    [], input_error=PermissionError(13, 'Permission denied'))

            self.assertEqual(result.status['service'], 'configuration-only')
            self.assertEqual(result.status['blocking_apps'], [blocker])
            self.assertTrue(result.status['monitoring_error'])
            result.power.poll.assert_not_called()
            result.power.request.assert_not_called()

        def test_partial_input_initialization_is_closed_before_configuration_only(self):
            result = self.run_monitor_steps(
                [], input_error=PermissionError(13, 'Permission denied'),
                input_error_after=1)
            self.assertEqual(result.status['service'], 'configuration-only')
            result.device.close.assert_called_once()
            result.selector.close.assert_called_once()
            self.assertEqual(len(result.workers), 1)
            result.power.poll.assert_not_called()
            result.power.close.assert_not_called()

        def test_mouse_reports_follow_configured_target_not_default_display(self):
            for report, expected in (
                    ('Mouse-crossing: HDMI-A-2 -> DP-1 | cursor (-0.5, 200) -> (0, 200)', 1),
                    ('Mouse-crossing: DP-1 -> HDMI-A-2', 0),
                    ('Mouse-crossing: unknown -> DP-1', 0),
                    ('Mouse-crossing: DP-1 -> DP-1', 0),
                    ('Mouse-activity: DP-1', 0),
                    ('TV-aktivitet: mus', 0)):
                with self.subTest(report=report):
                    result = self.run_monitor_steps([
                        (0, None, None, None, None, [report])], target='DP-1',
                        pointer_attribution={
                            'status': 'identified',
                            'identity': str(Path('unused').resolve()),
                            'path': 'unused', 'name': 'Test mouse',
                            'age': 0.001, 'confidence': 'high',
                            'enabled': True,
                        } if report.startswith('Mouse-crossing:') else None)
                    self.assertEqual(result.power.activity.call_count, expected)
                    if expected:
                        result.power.activity.assert_called_once_with(
                            wake_requested=False,
                            source=(f"KWin activity.js reportCursor() on 'DP-1' "
                                    f"via Report({report!r}); pointer source: Test mouse "
                                    f"at 'unused' (resolved "
                                    f"{str(Path('unused').resolve())!r}, high confidence, "
                                    "1 ms before report); permitted by selected input device"))
            legacy = self.run_monitor_steps([
                (0, None, None, None, None, ['TV-aktivitet: mus'])])
            legacy.power.activity.assert_not_called()

        def test_evdev_activity_preserves_device_and_event_details(self):
            result = self.run_monitor_steps(
                [(0, None, None, None, test_output)],
                input_event=SimpleNamespace(type=1, code=28, value=1))
            result.power.activity.assert_called_once_with(
                wake_requested=False,
                source=("evdev 'Test keyboard' at 'unused' "
                        f"(resolved {str(Path('unused').resolve())!r}): "
                        "keyboard/wheel"))

        def test_runtime_startup_messages_reflect_configured_timeout(self):
            custom = self.run_monitor_steps([(0, None, None)], timeout=600)
            self.assertIn('LIVE CEC; 600-second inactivity timeout.',
                          custom.all_messages)
            disabled = self.run_monitor_steps([(0, None, None)], timeout=None)
            self.assertIn('LIVE CEC; automatic standby disabled.',
                          disabled.all_messages)
            self.assertEqual(
                Mapping(15).health(0, required=True),
                'Waiting for Firefox snapshot from the live bridge')
            self.assertIn('Waiting for the first AT-SPI scan',
                          custom.status['fail_safe_reason'])

        def test_runtime_match_diagnostics(self):
            snapshot = json.dumps([{'title': 'New title', 'output': test_output}])
            mismatch = (json.dumps({'ok': True, 'frames': [
                {'title': 'Old title', 'audio': False}]}), '', 0)
            match = (json.dumps({'ok': True, 'frames': [
                {'title': 'New title', 'audio': False}]}), '', 0)
            steps = [(0, snapshot, None)]
            for now in range(1, 36):
                steps.append((now, snapshot, (match if now >= 34 else mismatch)
                              if now % 3 == 1 else None))
            result = self.run_monitor_steps(steps)
            self.assertEqual(len(result.messages), 5)
            self.assertIn('mismatch for 0.0 s', result.messages[0])
            self.assertIn('mismatch for 30.0 s', result.messages[2])
            self.assertIn('matching restored after 33.0 s', result.messages[4])
            self.assertIsNone(result.diagnostics.started)
            self.assertIsNone(result.diagnostics.signature)
            self.assertTrue(any('KWin windows are missing from AT-SPI' in message
                                for message in result.all_messages))
            baseline = self.run_monitor_steps(steps, diagnostics_enabled=False)
            self.assertEqual(result.timer, baseline.timer)
            self.assertEqual(result.mapping, baseline.mapping)
            self.assertEqual(result.power_calls, baseline.power_calls)
            self.assertEqual([message for message in result.all_messages
                              if not message.startswith('MATCH-DIAG:')], baseline.all_messages)

        def test_mismatch_keeps_standby_blocked_until_matching_recovers(self):
            snapshot = json.dumps([{'title': 'New title', 'output': test_output}])
            mismatch = (json.dumps({'ok': True, 'frames': [
                {'title': 'Old title', 'audio': False}]}), '', 0)
            steps = [(0, snapshot, None, None, test_output)]
            for now in range(1, 12):
                steps.append((now, snapshot, mismatch if now % 3 == 1 else None))
            pending = self.run_monitor_steps(steps, timeout=1)
            self.assertIn('missing from AT-SPI', pending.status['fail_safe_reason'])
            self.assertIn('missing from AT-SPI', pending.status['firefox_audio_error'])
            self.assertFalse(any(call.args == ('off',) for call in pending.power_calls))
            with self.assertRaisesRegex(RuntimeError, 'Standby blocked'):
                pending.receiver.RequestPower('off')
            match = (json.dumps({'ok': True, 'frames': [
                {'title': 'New title', 'audio': False}]}), '', 0)
            recovered = self.run_monitor_steps(steps + [
                (12, snapshot, None), (13, snapshot, match)])
            self.assertIsNone(recovered.status['fail_safe_reason'])

        def test_runtime_invalid_scans_preserve_match_diagnostics(self):
            snapshot = json.dumps([{'title': 'New title', 'output': test_output}])
            mismatch = (json.dumps({'ok': True, 'frames': []}), '', 0)
            match = (json.dumps({'ok': True, 'frames': [
                {'title': 'New title', 'audio': False}]}), '', 0)
            invalid_scans = [
                ('invalid JSON', '', 0),
                (json.dumps({'ok': False, 'error': 'unreadable'}), '', 1),
                (json.dumps({'ok': True, 'frames': [{}]}), '', 0),
                (json.dumps({'ok': True, 'frames': []}), 'warning', 0),
            ]
            for invalid in invalid_scans:
                with self.subTest(scan=invalid):
                    result = self.run_monitor_steps([
                        (0, snapshot, None), (1, None, mismatch),
                        (3, None, None), (4, '[]', invalid),
                        (5, None, None)])
                    self.assertEqual(len(result.messages), 2)
                    self.assertEqual(result.diagnostics.started, 1)
                    self.assertEqual(result.update.call_count, 2)
                    recovered = self.run_monitor_steps([
                        (0, snapshot, None), (1, None, mismatch),
                        (3, None, None), (4, '[]', invalid),
                        (6, None, None), (7, snapshot, match)])
                    self.assertIn('matching restored', recovered.messages[-1])

        def test_runtime_stale_observations_preserve_match_diagnostics(self):
            snapshot = json.dumps([{'title': 'New title', 'output': test_output}])
            mismatch = (json.dumps({'ok': True, 'frames': []}), '', 0)
            cases = {
                'no scan': [(0, snapshot, None)],
                'no snapshot': [(0, None, None), (1, None, mismatch)],
                'failed snapshot': [(0, snapshot, None), (1, None, mismatch),
                                    (2, '[{}]', None)],
                'stale snapshot': [(0, snapshot, None), (1, None, mismatch),
                                   (16, None, mismatch)],
                'stale scan': [(0, snapshot, None), (1, None, mismatch),
                               (9, None, None), (10, '[]', None)],
                'timed out scan': [(0, snapshot, None), (1, None, mismatch),
                                   (3, None, None), (8, '[]', None)],
            }
            calls = {'no scan': 0, 'no snapshot': 0, 'failed snapshot': 1,
                     'stale snapshot': 1, 'stale scan': 2, 'timed out scan': 2}
            for name, steps in cases.items():
                with self.subTest(case=name):
                    result = self.run_monitor_steps(steps)
                    expected = 0 if name in ('no scan', 'no snapshot') else 2
                    self.assertEqual(len(result.messages), expected)
                    self.assertEqual(result.diagnostics.started,
                                     None if expected == 0 else 1)
                    self.assertEqual(result.update.call_count, calls[name])

        def test_dbus_status_and_manual_control_api(self):
            snapshot = json.dumps([{'title': 'Firefox', 'output': test_output}])
            result = self.run_monitor_steps([(0, snapshot, None)])
            status = json.loads(result.receiver.GetStatus())
            self.assertEqual(status['service'], 'running')
            self.assertTrue(status['cec_enabled'])
            self.assertIsNotNone(status['fail_safe_reason'])
            with self.assertRaisesRegex(RuntimeError, 'Standby blocked'):
                result.receiver.RequestPower('off')
            result.receiver.RequestPower('on')
            result.power.request.assert_called_once_with(
                'on', source='D-Bus net.local.CecActivity.RequestPower("on")')

        def test_firefox_scan_timeout_is_exposed_as_unknown_audio_status(self):
            result = self.run_monitor_steps([(0, '[]', None), (6, '[]', None)])
            self.assertFalse(result.status['playback_active'])
            self.assertIn('AT-SPI did not respond', result.status['firefox_audio_error'])
            self.assertIn('AT-SPI did not respond', result.status['fail_safe_reason'])

        def test_dbus_config_api_validates_persists_and_applies_live(self):
            import tempfile
            from pathlib import Path
            from unittest.mock import patch

            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'config.json'
                def apply(receiver):
                    initial = json.loads(receiver.GetConfig())
                    self.assertEqual(initial['schema_version'], 1)
                    self.assertTrue(initial['cec_enabled'])
                    with self.assertRaisesRegex(RuntimeError, 'Unsupported configuration'):
                        receiver.ApplySettings(json.dumps({'schema_version': 2}))
                    request = {**initial, 'target_output': 'DP-1', 'require_snapshot': False}
                    response = json.loads(
                        receiver.ApplySettings(json.dumps(request)))
                    self.assertTrue(response['accepted'])
                    self.assertTrue(response['applied_live'])
                    self.assertEqual(response['config'], json.loads(path.read_text()))
                result = self.run_monitor_steps(
                    [(0, None, None)], config_path=path, recovery_action=apply)
                saved = json.loads(path.read_text(encoding='utf-8'))
                self.assertEqual(saved['target_output'], 'DP-1')
                self.assertTrue(saved['require_snapshot'])
                self.assertEqual(
                    json.loads(result.receiver.GetConfig())['target_output'], 'DP-1')
                result.command_run.assert_not_called()

        def test_webextension_audio_uses_active_window_display_without_atspi(self):
            window_map = json.dumps([
                {'title': 'TV video — Mozilla Firefox', 'output': test_output},
            ])
            media = json.dumps({
                'version': 1,
                'windows': [{
                    'window_id': 3,
                    'active_title': 'TV video',
                    'tabs': [{'audible': True, 'muted': False}],
                }],
            })
            result = self.run_monitor_steps([
                (0, window_map, None, media, test_output)])
            self.assertTrue(result.status['playback_active'])
            self.assertIsNone(result.status['fail_safe_reason'])
            self.assertIsNone(result.status['firefox_audio_error'])
            self.assertTrue(any(
                call.kwargs.get('wake_requested') is False
                for call in result.power.activity.call_args_list))

        def test_matching(self):
            m = Mapping(15)
            frames = [{'title': 'Preferences — Mozilla Firefox', 'audio': True}]
            self.assertEqual(audio_state(frames, m, 0, test_output), (False, True))
            m.report(test_output, frames[0]['title'], 0)
            self.assertEqual(audio_state(frames, m, 1, test_output), (True, False))
            self.assertEqual(audio_state(frames * 2, m, 1, test_output), (False, True))
            m.report('HDMI-A-1', frames[0]['title'], 1)
            self.assertEqual(audio_state(frames, m, 2, test_output), (False, True))
            self.assertEqual(audio_state(frames, m, 17, test_output), (False, True))
            m.report('HDMI-A-1', frames[0]['title'], 18)
            self.assertEqual(audio_state(frames, m, 18, test_output), (False, False))
            frames[0]['audio'] = False
            self.assertEqual(audio_state(frames, m, 99, test_output), (False, False))

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Checks)
    return 0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--config', help='JSON configuration file with a versioned schema')
    parser.add_argument('--target', help='Display output controlling the TV')
    parser.add_argument('--timeout-seconds', type=int,
                        help='Seconds of inactivity before standby; null in configuration disables it')
    parser.add_argument('--rz-deadzone-percent', type=float, default=None,
                        help='ABS_RZ deadzone percentage (default: 0)')
    parser.add_argument('--axis-deadzone-percent', type=float, default=None,
                        help='Minimum axis movement as a percentage of its range (default: 0)')
    parser.add_argument('--kde-timeout', action=argparse.BooleanOptionalAction, default=None,
                        help='Follow KDE display timeout for AC power')
    parser.add_argument('--cec', action=argparse.BooleanOptionalAction, default=None,
                        help='Send real CEC standby/on commands')
    parser.add_argument('--cec-port')
    parser.add_argument('--device', action='append', help='Input device path; may be repeated')
    parser.add_argument('--mapping-ttl', type=float, default=None,
                        help='Seconds before a window report becomes stale (default: 15)')
    parser.add_argument('--mute-label', action='append', default=None,
                        help='Exact Firefox AT-SPI button label (default: Mute tab)')
    parser.add_argument('--require-snapshot', action=argparse.BooleanOptionalAction, default=None,
                        help='Block standby without fresh Firefox live-bridge reports')
    parser.add_argument(
        '--debug-pointer-suppressions', action='store_true',
        help='Log rate-limited rejected KWin display-crossing details')
    parser.add_argument('--self-test', action='store_true')
    parser.add_argument('--atspi-scan', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--atspi-pip-scan', nargs='+', type=int, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.atspi_pip_scan:
        try:
            print(json.dumps(scan_firefox_pip(args.atspi_pip_scan)))
            return 0
        except Exception:
            return 1
    try:
        config = load_config(args.config) if args.config else {
            'schema_version': 1, **DEFAULT_CONFIG}
        config = merge_cli(config, args)
    except ValueError as error:
        parser.error(str(error))
    args.target = config['target_output']
    args.timeout_seconds = config['timeout_seconds']
    args.mapping_ttl = config['mapping_ttl_seconds']
    args.device = config['devices']
    args.consider_input_devices = config['consider_input_devices']
    args.mouse_output = config['mouse_output']
    args.mouse_outputs = config['mouse_outputs']
    args.firefox_audio_blocks_standby = config['firefox_audio_blocks_standby']
    args.chromium_audio_blocks_standby = config['chromium_audio_blocks_standby']
    args.firefox_video_blocks_standby = config['firefox_video_blocks_standby']
    args.chromium_video_blocks_standby = config['chromium_video_blocks_standby']
    args.idle_inhibition_apps = config['idle_inhibition_apps']
    args.idle_inhibition_exceptions = config['idle_inhibition_exceptions']
    args.force_inhibition_apps = config['force_inhibition_apps']
    args.allow_standby_on_unknown_app_status = config[
        'allow_standby_on_unknown_app_status']
    args.keep_display_connected = config['keep_display_connected']
    args.keep_display_connected_managed = config[
        'keep_display_connected_managed']
    args.mute_label = config['mute_labels']
    args.cec = config['cec_enabled']
    args.cec_port = config['cec_port']
    args.kde_timeout = config['kde_timeout']
    args.require_snapshot = config['require_snapshot']
    args.axis_deadzone_percent = config['axis_deadzone_percent']
    args.rz_deadzone_percent = config['rz_deadzone_percent']
    args.device_axis_deadzones = config['device_axis_deadzones']
    if args.cec:
        args.require_snapshot = True
    if not math.isfinite(args.rz_deadzone_percent) or not 0 <= args.rz_deadzone_percent <= 25:
        parser.error('--rz-deadzone-percent must be from 0 to 25')
    if not math.isfinite(args.axis_deadzone_percent) or not 0 <= args.axis_deadzone_percent <= 25:
        parser.error('--axis-deadzone-percent must be from 0 to 25')
    if not math.isfinite(args.mapping_ttl) or args.mapping_ttl <= 0:
        parser.error('--mapping-ttl must be positive and finite')
    if args.self_test:
        return self_test()
    if args.atspi_scan:
        # Use the shared AT-SPI bus. A Flatpak app's private peer socket
        # lives inside its mount namespace and is unreachable from the host.
        os.environ['ATSPI_DISABLE_P2P'] = '1'
        try:
            print(json.dumps({'ok': True, 'frames': scan_atspi(args.mute_label)}))
            return 0
        except Exception as error:
            print(json.dumps({'ok': False, 'error': repr(error)}))
            return 1
    try:
        return run(args)
    except Exception as error:
        log('Could not start monitor: ' + repr(error))
        return 2


if __name__ == '__main__':
    sys.exit(main())
