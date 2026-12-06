# SPDX-License-Identifier: GPL-3.0-or-later
"""Correlate D-Bus inhibition requests with stable application identities.

PowerDevil exposes only aggregate inhibition rows.  This module uses D-Bus
traffic observation to retain the caller identity until ``AddInhibition``'s
reply returns the cookie that can be matched to an aggregate row.  Identity is
never inferred from an inhibition reason or from event timing alone.
"""
import configparser
from collections import defaultdict, deque
import os
from pathlib import Path
import re
import time

DBUS_SERVICE = 'org.freedesktop.DBus'
DBUS_PATH = '/org/freedesktop/DBus'
DBUS_INTERFACE = 'org.freedesktop.DBus'
DBUS_MONITOR_INTERFACE = 'org.freedesktop.DBus.Monitoring'
POWERDEVIL_INTERFACE = 'org.kde.Solid.PowerManagement.PolicyAgent'
PORTAL_INTERFACE = 'org.freedesktop.portal.Inhibit'
PORTAL_IMPL_INTERFACE = 'org.freedesktop.impl.portal.Inhibit'
SCREENSAVER_INTERFACE = 'org.freedesktop.ScreenSaver'
PORTAL_SERVICE = 'org.freedesktop.portal.Desktop'
PORTAL_KDE_SERVICE = 'org.freedesktop.impl.portal.desktop.kde'
PORTAL_REQUEST_INTERFACE = 'org.freedesktop.portal.Request'
REQUEST_PATH_PREFIX = '/org/freedesktop/portal/desktop/request/'
REQUEST_LIFETIME = 30.0
COOKIE_LIFETIME = 24.0
MAX_CONNECTION_RECORDS = 128
MAX_COOKIE_RECORDS = 256
MAX_DIAGNOSTICS = 8

PORTAL_IDLE = 8
POWERDEVIL_IDLE = 4


def portal_sender_from_path(path):
    """Return the encoded original sender from a desktop portal request path."""
    if not isinstance(path, str) or not path.startswith(REQUEST_PATH_PREFIX):
        return None
    remainder = path[len(REQUEST_PATH_PREFIX):]
    token, separator, suffix = remainder.partition('/')
    if not separator or not suffix or not re.fullmatch(r'[0-9]+_[0-9]+', token):
        return None
    bus_number, identifier = token.split('_', 1)
    return ':' + bus_number + '.' + identifier


def steam_app_id_from_cgroup(cgroup):
    """Extract a stable Steam application ID from a systemd scope."""
    if not isinstance(cgroup, str):
        return None
    matches = re.findall(
        r'(?:^|[/.:])app-steam-app([0-9]+)-[0-9]+\.scope(?:$|[\s/:])',
        cgroup)
    return matches[-1] if matches else None


def _option_value(options, name):
    try:
        value = options.get(name, '')
    except AttributeError:
        return ''
    try:
        return str(value)
    except (TypeError, ValueError):
        return ''


def _vdf_string(text, key):
    if not isinstance(text, str):
        return None
    match = re.search(
        r'(?m)^\s*"' + re.escape(key) + r'"\s+"((?:[^"\\]|\\.)*)"\s*$',
        text)
    if not match:
        return None
    return re.sub(r'\\(["\\])', r'\1', match.group(1)).strip() or None


class ProcessIdentityResolver:
    """Resolve one D-Bus unique name from bus credentials and process metadata."""

    def __init__(self, bus, dbus=None, clock=time.monotonic, proc_root='/proc'):
        self.bus = bus
        self.dbus_exception = dbus.DBusException if dbus is not None else OSError
        self.clock = clock
        self.proc_root = Path(proc_root)
        self.cache = {}

    def _credentials_pid(self, sender):
        if not self.bus or not sender.startswith(':'):
            return None
        try:
            credentials = self.bus.call_blocking(
                DBUS_SERVICE, DBUS_PATH, DBUS_INTERFACE,
                'GetConnectionCredentials', 's', [sender], timeout=0.5)
            process_id = credentials.get('ProcessID')
            if process_id is not None:
                return int(process_id)
        except (AttributeError, TypeError, ValueError, OSError, self.dbus_exception):
            pass
        try:
            process_id = self.bus.call_blocking(
                DBUS_SERVICE, DBUS_PATH, DBUS_INTERFACE,
                'GetConnectionUnixProcessID', 's', [sender], timeout=0.5)
            return int(process_id)
        except (AttributeError, TypeError, ValueError, OSError, self.dbus_exception):
            return None

    @staticmethod
    def _stat_start_time(text):
        match = re.match(r'^\s*[0-9]+\s+\(.*\)\s+(.*)$', text)
        if not match:
            return None
        fields = match.group(1).split()
        if len(fields) <= 19:
            return None
        try:
            return int(fields[19])
        except ValueError:
            return None

    def _read_process(self, pid):
        process = self.proc_root / str(pid)
        try:
            stat_text = (process / 'stat').read_text(encoding='ascii')
            started = self._stat_start_time(stat_text)
        except (OSError, UnicodeError):
            return None
        if started is None:
            return None

        result = {'pid': int(pid), 'start_time': started}
        try:
            result['comm'] = (process / 'comm').read_text(
                encoding='utf-8', errors='replace').strip()
        except OSError:
            result['comm'] = ''
        try:
            result['exe'] = os.readlink(process / 'exe')
        except OSError:
            result['exe'] = ''
        try:
            result['cmdline'] = (process / 'cmdline').read_bytes().replace(
                b'\0', b' ').decode('utf-8', errors='replace').strip()
        except OSError:
            result['cmdline'] = ''
        try:
            result['cgroup'] = (process / 'cgroup').read_text(
                encoding='utf-8', errors='replace').strip()
        except OSError:
            result['cgroup'] = ''

        try:
            flatpak = configparser.ConfigParser(interpolation=None)
            flatpak.read(process / 'root' / '.flatpak-info', encoding='utf-8')
            result['flatpak_id'] = flatpak.get('Application', 'name', fallback='')
        except (OSError, UnicodeError, configparser.Error):
            result['flatpak_id'] = ''
        return result

    def still_same_process(self, metadata):
        if not metadata or not metadata.get('pid') or not metadata.get('start_time'):
            return False
        try:
            stat_text = (self.proc_root / str(metadata['pid']) / 'stat').read_text(
                encoding='ascii')
        except (OSError, UnicodeError):
            return False
        return self._stat_start_time(stat_text) == metadata['start_time']

    def resolve(self, sender):
        if not isinstance(sender, str):
            return None
        cached = self.cache.get(sender)
        if cached is not None and self.still_same_process(cached):
            return cached
        pid = self._credentials_pid(sender)
        if pid is None:
            return None
        process = self._read_process(pid)
        if process is not None:
            self.cache[sender] = process
            if len(self.cache) > MAX_CONNECTION_RECORDS:
                for old in list(self.cache)[:-MAX_CONNECTION_RECORDS]:
                    self.cache.pop(old, None)
        return process

    def disconnect(self, sender):
        self.cache.pop(sender, None)


class ApplicationIdentityResolver:
    """Convert process metadata to a persistent policy identity and display data."""

    def __init__(self, home=None, steam_roots=()):
        self.home = Path(home) if home is not None else Path.home()
        self.steam_roots = tuple(Path(path) for path in steam_roots)
        self.installed_apps = []
        self.metadata_cache = {}
        self.steam_cache = {}

    def set_installed_apps(self, apps):
        if not isinstance(apps, list):
            return
        records = [app for app in apps if isinstance(app, dict)]
        if records != self.installed_apps:
            self.installed_apps = records
            self.metadata_cache.clear()

    @staticmethod
    def _unique(records, predicate):
        matches = [record for record in records if predicate(record)]
        return matches[0] if len(matches) == 1 else None

    def _steam_libraries(self, process):
        libraries = []
        executable = process.get('exe', '')
        parts = Path(executable).parts
        for index in range(len(parts) - 1):
            if parts[index] == 'steamapps' and parts[index + 1] == 'common':
                libraries.append(Path(*parts[:index + 1]))
                break
        roots = list(self.steam_roots)
        roots.extend([
            self.home / '.local/share/Steam',
            self.home / '.steam/steam',
            self.home / '.var/app/com.valvesoftware.Steam/.local/share/Steam',
        ])
        for root in roots:
            steamapps = root if root.name == 'steamapps' else root / 'steamapps'
            libraries.append(steamapps)
            try:
                folders = (steamapps / 'libraryfolders.vdf').read_text(
                    encoding='utf-8', errors='replace')
            except OSError:
                continue
            for location in re.findall(r'(?m)^\s*"path"\s+"((?:[^"\\]|\\.)*)"', folders):
                location = re.sub(r'\\(["\\])', r'\1', location)
                libraries.append(Path(location) / 'steamapps')

        result = []
        for path in libraries:
            try:
                resolved = str(path.resolve(strict=False))
            except OSError:
                resolved = str(path)
            if resolved not in result:
                result.append(resolved)
        return [Path(path) for path in result]

    def _steam_data(self, steam_id, process):
        cache_key = (steam_id, process.get('exe', ''))
        if cache_key in self.steam_cache:
            return self.steam_cache[cache_key]
        result = {'id': 'steam:' + steam_id, 'name': 'Steam application ' + steam_id,
                  'steam_id': steam_id, 'icon': 'applications-games',
                  'identity_source': 'process systemd Steam scope'}
        for steamapps in self._steam_libraries(process):
            manifest = steamapps / ('appmanifest_' + steam_id + '.acf')
            try:
                text = manifest.read_text(encoding='utf-8', errors='replace')
            except OSError:
                continue
            manifest_id = _vdf_string(text, 'appid')
            if manifest_id != steam_id:
                continue
            name = _vdf_string(text, 'name')
            if name:
                result['name'] = name
            steam_root = steamapps.parent
            icon = self._steam_icon(steam_root, steamapps, steam_id)
            if icon:
                result['icon'] = str(icon)
            break
        self.steam_cache[cache_key] = result
        if len(self.steam_cache) > 256:
            self.steam_cache.pop(next(iter(self.steam_cache)))
        return dict(result)

    @staticmethod
    def _steam_icon(steam_root, steamapps, steam_id):
        candidates = [
            steam_root / 'appcache/librarycache' / (steam_id + '_icon.jpg'),
            steam_root / 'appcache/librarycache' / (steam_id + '_icon.png'),
            steam_root / 'appcache/librarycache' / steam_id / 'icon.png',
            steam_root / 'appcache/librarycache' / steam_id / 'library_600x900.jpg',
            steamapps / 'cache/librarycache' / (steam_id + '_icon.jpg'),
            steamapps / 'cache/librarycache' / (steam_id + '_icon.png'),
        ]
        for path in candidates:
            try:
                if path.is_file():
                    return path
            except OSError:
                continue
        return None

    @staticmethod
    def _record(record, source):
        return {
            **record,
            'identity_source': source,
            'icon': record.get('icon') or 'application-x-executable',
        }

    def resolve(self, process):
        if not isinstance(process, dict):
            return None
        cache_key = (
            process.get('pid'), process.get('start_time'), process.get('exe'),
            process.get('flatpak_id'), process.get('cgroup'),
        )
        if cache_key in self.metadata_cache:
            return dict(self.metadata_cache[cache_key])

        flatpak_id = process.get('flatpak_id', '')
        record = None
        source = ''
        if flatpak_id:
            record = self._unique(
                self.installed_apps,
                lambda app: str(app.get('flatpak_id') or '').casefold()
                == flatpak_id.casefold() or app.get('id', '').casefold()
                == (flatpak_id + '.desktop').casefold())
            if record:
                source = 'verified Flatpak ID and desktop entry'

        steam_id = steam_app_id_from_cgroup(process.get('cgroup', ''))
        if record is None and steam_id:
            desktop = self._unique(
                self.installed_apps, lambda app: app.get('steam_id') == steam_id)
            if desktop is not None:
                record = desktop
                source = 'systemd Steam scope and desktop entry'
            else:
                record = self._steam_data(steam_id, process)
                source = record['identity_source']

        executable = process.get('exe', '')
        if record is None and executable:
            record = self._unique(
                self.installed_apps,
                lambda app: str(app.get('executable') or '') == executable)
            if record is not None:
                source = 'verified process executable and desktop entry'
        if record is None and executable:
            basename = Path(executable).name
            record = self._unique(
                self.installed_apps,
                lambda app: str(app.get('executable_name') or '').casefold()
                == basename.casefold())
            if record is not None:
                source = 'unique process executable and desktop entry'
        if record is None and executable:
            record = {
                'id': 'executable:' + executable,
                'name': process.get('comm') or Path(executable).name,
                'icon': 'application-x-executable',
            }
            source = 'verified process executable'
        if record is None:
            return None

        result = self._record(record, source)
        self.metadata_cache[cache_key] = dict(result)
        return dict(result)


class DbusInhibitorIdentity:
    """Bounded request/cookie state populated from observed session-bus traffic."""

    def __init__(self, bus, dbus, clock=time.monotonic, resolver=None,
                 app_resolver=None):
        self.bus = bus
        self.dbus = dbus
        self.clock = clock
        self.resolver = resolver or ProcessIdentityResolver(bus, dbus=dbus, clock=clock)
        self.apps = app_resolver or ApplicationIdentityResolver()
        self.available = False
        self.error = None
        self.original_requests = defaultdict(list)
        self.pending_requests = defaultdict(list)
        self.calls = {}
        self.cookies = {}
        self.diagnostics = deque(maxlen=MAX_DIAGNOSTICS)
        self.diagnostic_keys = set()
        self.owners = {}
        self.last_prune = 0.0
        self.monitor_bus = None
        self._start_monitoring()

    def _start_monitoring(self):
        for name in (
                PORTAL_SERVICE, PORTAL_KDE_SERVICE, SCREENSAVER_INTERFACE,
                POWERDEVIL_INTERFACE):
            try:
                self.owners[name] = str(self.bus.call_blocking(
                    DBUS_SERVICE, DBUS_PATH, DBUS_INTERFACE,
                    'GetNameOwner', 's', [name], timeout=0.25))
            except (AttributeError, TypeError, ValueError, OSError,
                    self.dbus.DBusException):
                pass
        rules = [
            "type='method_call',interface='" + PORTAL_INTERFACE + "',member='Inhibit'",
            "type='method_call',interface='" + PORTAL_IMPL_INTERFACE + "',member='Inhibit'",
            "type='method_call',interface='" + SCREENSAVER_INTERFACE + "',member='Inhibit'",
            "type='method_call',interface='" + POWERDEVIL_INTERFACE
            + "',member='AddInhibition'",
            "type='method_call',interface='" + POWERDEVIL_INTERFACE
            + "',member='ReleaseInhibition'",
            "type='method_return',sender='" + POWERDEVIL_INTERFACE + "'",
            "type='error',sender='" + POWERDEVIL_INTERFACE + "'",
            "type='signal',interface='" + DBUS_INTERFACE
            + "',member='NameOwnerChanged'",
            "type='signal',interface='" + PORTAL_REQUEST_INTERFACE
            + "',member='Closed'",
        ]
        monitor = None
        try:
            monitor = self.dbus.SessionBus(private=True)
            self.monitor_bus = monitor
            monitor.set_exit_on_disconnect(False)
            monitor.call_on_disconnection(self._monitor_disconnected)
            monitor.add_message_filter(self._message)
            monitor.call_blocking(
                DBUS_SERVICE, DBUS_PATH, DBUS_MONITOR_INTERFACE,
                'BecomeMonitor', 'asu', (rules, 0), timeout=1.0)
        except (AttributeError, OSError, TypeError, ValueError,
                self.dbus.DBusException) as error:
            self.error = 'D-Bus request monitoring unavailable: ' + str(error)
            self._diagnostic(self.error + '; using fallback policy')
            self.monitor_bus = None
            if monitor is not None:
                try:
                    monitor.remove_message_filter(self._message)
                except (AttributeError, OSError, self.dbus.DBusException):
                    pass
                try:
                    monitor.close()
                except (AttributeError, OSError, self.dbus.DBusException):
                    pass
            return
        self.available = True

    def _monitor_disconnected(self, connection):
        if connection is not self.monitor_bus:
            return
        self.available = False
        self.error = 'D-Bus request monitoring disconnected'
        self._diagnostic(self.error + '; using fallback policy')

    def _diagnostic(self, message, key=None):
        key = key or message
        if key in self.diagnostic_keys:
            return
        self.diagnostic_keys.add(key)
        if len(self.diagnostic_keys) > 256:
            self.diagnostic_keys.pop()
        self.diagnostics.append(message)

    def drain_diagnostics(self):
        messages = list(self.diagnostics)
        self.diagnostics.clear()
        return messages

    @staticmethod
    def _number(value):
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def _kind(flags, portal=False):
        flags = DbusInhibitorIdentity._number(flags)
        if flags is None:
            return ''
        if portal:
            return 'idle' if flags & PORTAL_IDLE else ''
        return 'idle' if flags & POWERDEVIL_IDLE else ''

    def _identity(self, sender):
        process = self.resolver.resolve(sender)
        if process is None:
            self._diagnostic(
                'Inhibitor identity unresolved: original D-Bus sender process metadata '
                'is unavailable; using fallback policy',
                ('process', sender))
            return None
        if not self.resolver.still_same_process(process):
            self._diagnostic(
                'Inhibitor identity unresolved: original D-Bus sender process exited or '
                'its PID was reused; using fallback policy',
                ('pid-reuse', sender, process.get('pid'), process.get('start_time')))
            return None
        identity = self.apps.resolve(process)
        if identity is None:
            self._diagnostic(
                'Inhibitor identity unresolved: process has no reliable application '
                'identity; using fallback policy',
                ('identity', process.get('exe'), process.get('comm')))
            return None
        return identity, process

    def _owner(self, destination):
        if not isinstance(destination, str) or not destination:
            return None
        if destination.startswith(':'):
            return destination
        return self.owners.get(destination)

    def _append_bounded(self, mapping, key, record):
        rows = mapping.setdefault(key, [])
        rows.append(record)
        if sum(len(values) for values in mapping.values()) > MAX_CONNECTION_RECORDS:
            oldest = min(
                ((value[0].get('time', 0), name) for name, value in mapping.items()
                 if value),
                default=(0, key))
            mapping[oldest[1]].pop(0)
            if not mapping[oldest[1]]:
                mapping.pop(oldest[1], None)

    def _append_cookie(self, cookie, request):
        self.cookies.setdefault(cookie, []).append(request)
        while sum(len(values) for values in self.cookies.values()) > MAX_COOKIE_RECORDS:
            oldest = min(
                ((value[0].get('created', 0), key)
                 for key, value in self.cookies.items() if value),
                default=(0, cookie))
            self.cookies[oldest[1]].pop(0)
            if not self.cookies[oldest[1]]:
                self.cookies.pop(oldest[1], None)

    def _original_portal(self, message, args):
        if len(args) < 3:
            return
        sender = str(message.get_sender() or '')
        record = {
            'sender': sender,
            'serial': self._number(message.get_serial()),
            'time': self.clock(),
            'flags': self._number(args[1]),
            'kind': self._kind(args[1], portal=True),
            'reason': _option_value(args[2], 'reason'),
            'portal_owner': self._owner(message.get_destination()),
        }
        if record['kind'] and record['portal_owner']:
            self._append_bounded(self.original_requests, sender, record)

    def _forwarded_portal(self, message, args):
        if len(args) < 5:
            return
        path = str(args[0] or '')
        original_sender = portal_sender_from_path(path)
        if original_sender is None:
            self._diagnostic(
                'Inhibitor identity unresolved: invalid portal request path; '
                'using fallback policy', ('path', path))
            return
        flags = self._number(args[3])
        reason = _option_value(args[4], 'reason')
        portal_owner = str(message.get_sender() or '')
        candidates = [
            request for request in self.original_requests.get(original_sender, [])
            if request['flags'] == flags and request['reason'] == reason
            and request.get('portal_owner') == portal_owner
            and self.clock() - request['time'] <= REQUEST_LIFETIME
        ]
        if len(candidates) != 1:
            self._diagnostic(
                'Inhibitor identity unresolved: original portal call was not uniquely '
                'observed; using fallback policy',
                ('portal-request', original_sender, reason))
            return
        request = candidates[0]
        self.original_requests[original_sender].remove(request)
        if not self.original_requests[original_sender]:
            self.original_requests.pop(original_sender, None)
        backend = self._owner(message.get_destination())
        resolved = self._identity(original_sender)
        if backend is None or resolved is None:
            return
        identity, process = resolved
        self._append_bounded(self.pending_requests, backend, {
            **request, 'path': path, 'identity': identity, 'time': self.clock(),
            'process': process,
            'kind': self._kind(flags, portal=True),
            'source': 'portal D-Bus sender and process metadata',
        })

    def _screensaver_call(self, message, args):
        if len(args) < 2:
            return
        resolved = self._identity(str(message.get_sender() or ''))
        backend = self._owner(message.get_destination())
        if resolved is None or backend is None:
            return
        identity, process = resolved
        self._append_bounded(self.pending_requests, backend, {
            'sender': str(message.get_sender() or ''),
            'serial': self._number(message.get_serial()),
            'time': self.clock(),
            'kind': 'idle',
            'reason': str(args[1] or ''),
            'identity': identity,
            'process': process,
            'source': 'ScreenSaver D-Bus sender and process metadata',
        })

    def _add_inhibition(self, message, args):
        if len(args) < 3:
            return
        sender = str(message.get_sender() or '')
        kind = self._kind(args[0])
        reason = str(args[2] or '')
        candidates = [
            request for request in self.pending_requests.get(sender, [])
            if request['kind'] == kind and request['reason'] == reason
            and self.clock() - request['time'] <= REQUEST_LIFETIME
        ]
        if len(candidates) != 1:
            if candidates:
                self._diagnostic(
                    'Inhibitor identity unresolved: multiple matching portal requests; '
                    'using fallback policy',
                    ('ambiguous-add', sender, kind, reason))
            return
        request = candidates[0]
        self.pending_requests[sender].remove(request)
        if not self.pending_requests[sender]:
            self.pending_requests.pop(sender, None)
        self.calls[(sender, self._number(message.get_serial()))] = {
            **request, 'time': self.clock(),
            'powerdevil_app': str(args[1] or ''),
            'powerdevil_requester': sender,
            'powerdevil_owner': self._owner(message.get_destination()),
        }
        if len(self.calls) > MAX_CONNECTION_RECORDS:
            self.calls.pop(next(iter(self.calls)))

    def _method_reply(self, message, args):
        key = (str(message.get_destination() or ''),
               self._number(message.get_reply_serial()))
        request = self.calls.pop(key, None)
        if request is None or not args:
            return
        cookie = self._number(args[0])
        if cookie is None:
            return
        self._append_cookie(cookie, {
            **request, 'last_seen': None, 'created': self.clock(),
        })
        identity = request['identity']
        self._diagnostic(
            'Inhibitor identity resolved: '
            + identity['name'] + '; source: ' + request['source'],
            ('resolved', cookie, identity['id']))

    def _release(self, message, args):
        if not args:
            return
        cookie = self._number(args[0])
        requester = str(message.get_sender() or '')
        requests = self.cookies.get(cookie, [])
        remaining = [
            request for request in requests
            if request.get('powerdevil_requester') != requester
        ]
        if remaining:
            self.cookies[cookie] = remaining
        else:
            self.cookies.pop(cookie, None)

    def _name_owner_changed(self, args):
        if len(args) != 3:
            return
        name = str(args[0] or '')
        old, new = str(args[1] or ''), str(args[2] or '')
        if name:
            if new:
                self.owners[name] = new
            elif self.owners.get(name) == old:
                self.owners.pop(name, None)
        if old and new != old:
            self.resolver.disconnect(old)
            for rows in self.original_requests.values():
                rows[:] = [row for row in rows if row['sender'] != old]
            self.pending_requests.pop(old, None)
            for owner, rows in list(self.pending_requests.items()):
                rows[:] = [row for row in rows
                           if row.get('portal_owner') != old]
                if not rows:
                    self.pending_requests.pop(owner, None)
            for key in [key for key in self.calls if key[0] == old]:
                self.calls.pop(key, None)
            for cookie, request in list(self.cookies.items()):
                remaining = [
                    entry for entry in request
                    if entry.get('sender') != old
                    and entry.get('portal_owner') != old
                    and not (
                        old
                        and entry.get('powerdevil_owner') == old
                    )
                ]
                if remaining:
                    self.cookies[cookie] = remaining
                else:
                    self.cookies.pop(cookie, None)

    def _closed_request(self, message):
        path = str(message.get_path() or '')
        for owner, rows in list(self.pending_requests.items()):
            rows[:] = [row for row in rows if row.get('path') != path]
            if not rows:
                self.pending_requests.pop(owner, None)
        for cookie, requests in list(self.cookies.items()):
            remaining = [
                request for request in requests
                if request.get('path') != path
            ]
            if remaining:
                self.cookies[cookie] = remaining
            else:
                self.cookies.pop(cookie, None)

    def _message(self, _connection, message):
        message_type = message.get_type()
        lowlevel = self.dbus.lowlevel
        try:
            args = message.get_args_list()
        except (AttributeError, TypeError, ValueError):
            args = []
        interface = str(message.get_interface() or '')
        member = str(message.get_member() or '')
        if message_type == lowlevel.MESSAGE_TYPE_METHOD_CALL:
            if interface == PORTAL_INTERFACE and member == 'Inhibit':
                self._original_portal(message, args)
            elif interface == PORTAL_IMPL_INTERFACE and member == 'Inhibit':
                self._forwarded_portal(message, args)
            elif interface == SCREENSAVER_INTERFACE and member == 'Inhibit':
                self._screensaver_call(message, args)
            elif interface == POWERDEVIL_INTERFACE and member == 'AddInhibition':
                self._add_inhibition(message, args)
            elif (interface == POWERDEVIL_INTERFACE
                  and member == 'ReleaseInhibition'):
                self._release(message, args)
        elif message_type in (
                lowlevel.MESSAGE_TYPE_METHOD_RETURN, lowlevel.MESSAGE_TYPE_ERROR):
            self._method_reply(message, args if
                               message_type == lowlevel.MESSAGE_TYPE_METHOD_RETURN else [])
        elif message_type == lowlevel.MESSAGE_TYPE_SIGNAL:
            if interface == DBUS_INTERFACE and member == 'NameOwnerChanged':
                self._name_owner_changed(args)
            elif interface == PORTAL_REQUEST_INTERFACE and member == 'Closed':
                self._closed_request(message)
        self.prune()
        if self.available:
            return getattr(lowlevel, 'HANDLER_RESULT_HANDLED', 1)
        return getattr(lowlevel, 'HANDLER_RESULT_NOT_YET_HANDLED', 1)

    def prune(self, now=None):
        now = self.clock() if now is None else now
        if now - self.last_prune < 2.0:
            return
        self.last_prune = now
        for mapping in (self.original_requests, self.pending_requests):
            for key, rows in list(mapping.items()):
                rows[:] = [row for row in rows
                           if now - row.get('time', now) <= REQUEST_LIFETIME]
                if not rows:
                    mapping.pop(key, None)
        for key, request in list(self.calls.items()):
            if now - request.get('time', now) > REQUEST_LIFETIME:
                self.calls.pop(key, None)
        for cookie, requests in list(self.cookies.items()):
            remaining = [
                request for request in requests
                if not (
                    request.get('last_seen') is not None
                    and now - request['last_seen'] > COOKIE_LIFETIME
                ) and not (
                    request.get('last_seen') is None
                    and now - request.get('created', now) > COOKIE_LIFETIME
                )
            ]
            if remaining:
                self.cookies[cookie] = remaining
            else:
                self.cookies.pop(cookie, None)

    def apply(self, rows, installed_apps=()):
        self.apps.set_installed_apps(installed_apps)
        now = self.clock()
        active_requests = set()
        result = []
        for row in rows:
            if not isinstance(row, dict):
                result.append(row)
                continue
            cookie = self._number(row.get('cookie'))
            app = str(row.get('app') or '')
            def matching(request):
                return (
                    request.get('kind') == row.get('kind')
                    and request.get('reason') == row.get('reason')
                    and request.get('powerdevil_app', '') == app
                )

            matches = [
                request for request in self.cookies.get(cookie, [])
                if matching(request)
            ]
            if not matches:
                matches = [
                    request for requests in self.cookies.values()
                    for request in requests
                    if matching(request)
                ]
            for request in matches:
                request['last_seen'] = now
                active_requests.add(id(request))
            matching_identity_ids = []
            for request in matches:
                identity = request.get('identity') if isinstance(request, dict) else None
                if not isinstance(identity, dict) or not isinstance(identity.get('id'), str):
                    matching_identity_ids.append(None)
                else:
                    matching_identity_ids.append(identity['id'])
            identity_request = (
                matches[0]
                if matches
                and None not in matching_identity_ids
                and len(set(matching_identity_ids)) == 1
                else None
            )
            if identity_request is not None:
                identity = identity_request['identity']
                # Re-evaluate against newly discovered desktop entries, but never
                # discard the identity captured before the process disconnected.
                process = identity_request.get('process')
                if process:
                    enriched = self.apps.resolve(process)
                    same_steam = (
                        identity.get('steam_id')
                        and identity.get('steam_id') == enriched.get('steam_id')
                    ) if enriched else False
                    if enriched and (enriched['id'] == identity['id'] or same_steam):
                        identity = enriched
                        identity_request['identity'] = identity
                if not row['app'].strip():
                    row = {
                        **row, 'app': identity['id'], 'resolved_identity': identity,
                        'identity_source': identity_request['source'],
                    }
            elif isinstance(row.get('app'), str) and not row['app'].strip():
                reason = row.get('reason') or 'Unspecified reason'
                detail = (
                    'multiple matching requests' if matches
                    else 'original request not observed'
                )
                self._diagnostic(
                    'Inhibitor identity unresolved: ' + reason
                    + '; ' + detail + '; using fallback policy',
                    ('unmatched', cookie, reason))
            result.append(row)
        for cookie, requests in list(self.cookies.items()):
            remaining = [
                request for request in requests
                if request.get('last_seen') is None or id(request) in active_requests
            ]
            if remaining:
                self.cookies[cookie] = remaining
            else:
                self.cookies.pop(cookie, None)
        self.prune(now)
        return result

    def active_apps(self, rows):
        active = {}
        for row in rows:
            identity = row.get('resolved_identity') if isinstance(row, dict) else None
            if isinstance(identity, dict):
                identity = dict(identity)
                identity['inhibition_reason'] = row.get('reason', '')
                active[identity['id']] = identity
        return list(active.values())
