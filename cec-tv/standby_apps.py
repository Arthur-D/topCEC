# SPDX-License-Identifier: GPL-3.0-or-later
"""Plasma idle-inhibition observation and per-display matching.

PowerDevil's aggregate inhibition entries contain an application string but no
requester sender, PID, or window identity. Unnamed entries therefore use a
versioned policy key containing the source, inhibition type, and exact reason.
Equal reasons do not otherwise identify equal applications.
"""
import base64
import json
import os
from pathlib import Path
import re
import tempfile
import time

from chromium_media import BROWSERS, executable_browser
from inhibitor_identity import DbusInhibitorIdentity

SERVICE = 'org.kde.Solid.PowerManagement.PolicyAgent'
PATH = '/org/kde/Solid/PowerManagement/PolicyAgent'
PROPERTIES = 'org.freedesktop.DBus.Properties'
MAX_AGE = 8.0
INTERVAL = 2.0
FALLBACK_POLICY_PREFIX = 'topcec-inhibition-v1:'
INHIBITION_SOURCE = 'powerdevil'


def app_key(value):
    value = value.strip().casefold()
    return value[:-8] if value.endswith('.desktop') else value


def inhibitor_display_name(name):
    path = name.strip()
    browser = executable_browser(path) if path.startswith('/') else None
    return BROWSERS[browser][0] if browser in BROWSERS else name


def fallback_inhibition_id(request):
    """Return a collision-resistant policy ID for an unnamed inhibition."""
    if (not isinstance(request, dict)
            or not isinstance(request.get('app'), str)
            or request['app'].strip()
            or not all(isinstance(request.get(key), str)
                       for key in ('kind', 'reason'))):
        return None
    payload = {
        'source': INHIBITION_SOURCE,
        'type': request['kind'],
        'reason': request['reason'],
    }
    encoded = base64.urlsafe_b64encode(
        json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
    ).decode('ascii').rstrip('=')
    return FALLBACK_POLICY_PREFIX + encoded


def fallback_inhibition_details(policy_id):
    if not isinstance(policy_id, str) or not policy_id.startswith(FALLBACK_POLICY_PREFIX):
        return None
    encoded = policy_id[len(FALLBACK_POLICY_PREFIX):]
    try:
        padding = '=' * (-len(encoded) % 4)
        payload = json.loads(base64.b64decode(
            encoded + padding, altchars=b'-_', validate=True).decode('utf-8'))
    except (TypeError, ValueError, UnicodeError, json.JSONDecodeError):
        return None
    if (not isinstance(payload, dict)
            or set(payload) != {'source', 'type', 'reason'}
            or payload.get('source') != INHIBITION_SOURCE
            or not all(isinstance(payload.get(key), str) for key in ('type', 'reason'))
            or fallback_inhibition_id({
                'app': '', 'kind': payload['type'], 'reason': payload['reason'],
            }) != policy_id):
        return None
    return payload


def fallback_inhibition_name(policy_id):
    details = fallback_inhibition_details(policy_id)
    if details is None:
        return None
    return 'Unknown application'


def fallback_policy_apps(policy_ids):
    result = {}
    for policy_id in policy_ids:
        name = fallback_inhibition_name(policy_id)
        if name is not None:
            details = fallback_inhibition_details(policy_id)
            result[policy_id] = {
                'id': policy_id,
                'name': name,
                'fallback': True,
                'inhibition_source': details['source'],
                'inhibition_type': details['type'],
                'inhibition_reason': details['reason'],
            }
    return list(result.values())


def is_screen_inhibition(request):
    # PowerDevil uses logind-style types, including combinations like sleep:idle.
    return 'idle' in request['kind'].split(':')


def window_aliases(identity, details):
    aliases = {identity}
    if details.get('window_class'):
        aliases.add(app_key(details['window_class']))
    if details.get('steam_id'):
        aliases.add('steam_app_' + details['steam_id'])
    return aliases


def fullscreen_apps(windows, apps):
    result = {}
    for window in windows:
        if not window.get('fullscreen'):
            continue
        keys = {app_key(window[key]) for key in ('desktop', 'class') if window[key].strip()}
        if not keys:
            continue
        steam_keys = {key for key in keys if re.fullmatch(r'steam_app_[0-9]+', key)}
        matches = [app for app in apps if steam_keys
                   & window_aliases(app_key(app['id']), app)]
        if not matches and not steam_keys:
            matches = [app for app in apps
                       if keys & window_aliases(app_key(app['id']), app)]
        if len(matches) == 1:
            app = dict(matches[0])
        else:
            identity = (next(iter(steam_keys)) if len(steam_keys) == 1
                        else window['desktop'].strip() or window['class'].strip())
            app = {'id': identity, 'name': identity}
        result[app['id']] = app
    return list(result.values())


def observed_apps(names, apps, requests=()):
    result = {}
    for name in names:
        key = app_key(name)
        matches = [app for app in apps
                   if key in (app_key(app['id']), app_key(app['name']))]
        groups = {app.get('launcher_group') for app in matches}
        if len(matches) == 1:
            app = dict(matches[0])
        else:
            app = {'id': name, 'name': inhibitor_display_name(name)}
            if len(groups) == 1 and None not in groups:
                app['launcher_group'] = groups.pop()
        result[app['id']] = app
    for request in requests:
        if not isinstance(request, dict) or not isinstance(request.get('app'), str):
            continue
        record = result.get(request['app'])
        if record is None:
            matching = next((item for item in result.values()
                             if app_key(item['id']) == app_key(request['app'])), None)
            record = matching
        if record is not None and isinstance(request.get('reason'), str):
            record['inhibition_reason'] = request['reason']
    return list(result.values())


def merge_application_records(*groups):
    result = {}
    for apps in groups:
        if not isinstance(apps, (list, tuple)):
            continue
        for app in apps:
            if not isinstance(app, dict) or not isinstance(app.get('id'), str):
                continue
            existing = result.get(app['id'], {})
            result[app['id']] = {**existing, **app}
    return list(result.values())


class InhibitionHistory:
    def __init__(self, path):
        self.path = Path(path)
        self.applications_path = self.path.with_name(
            self.path.stem + '-applications.json')
        self.names = set()
        self.applications = {}
        self.error = None
        self.dirty = False
        self.applications_dirty = False
        self.next_retry = 0.0
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if (not isinstance(data, list)
                    or any(not isinstance(name, str) or not name.strip() for name in data)):
                raise ValueError('Expected a list of app names')
            self.names = set(data)
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError, ValueError) as error:
            self.error = ('Cannot read inhibitor history: ' + str(error)
                          + '; correct the file and restart the host service.')
        try:
            applications = json.loads(self.applications_path.read_text(encoding='utf-8'))
            if not isinstance(applications, dict):
                raise ValueError('Invalid stored inhibitor applications')
            for identity, app in applications.items():
                if (not isinstance(identity, str)
                        or not isinstance(app, dict)
                        or app.get('id') != identity
                        or not isinstance(app.get('name'), str)):
                    raise ValueError('Invalid stored inhibitor application')
                self.applications[identity] = {
                    key: value for key, value in app.items()
                    if key in ('id', 'name', 'icon', 'steam_id', 'window_class',
                               'launcher_group')
                    and isinstance(value, str)
                }
        except FileNotFoundError:
            pass
        except (OSError, UnicodeError, ValueError) as error:
            self.error = ('Cannot read inhibitor application history: ' + str(error)
                          + '; correct the file and restart the host service.')

    def observe(self, requests, now=None):
        now = time.monotonic() if now is None else now
        names = {request['app'].strip() for request in requests
                 if is_screen_inhibition(request) and request['app'].strip()}
        if not names.issubset(self.names):
            self.names.update(names)
            self.dirty = True
        for request in requests:
            identity = request.get('resolved_identity') if isinstance(request, dict) else None
            if (not isinstance(identity, dict)
                    or not isinstance(identity.get('id'), str)
                    or not isinstance(identity.get('name'), str)):
                continue
            saved = {
                key: value for key, value in identity.items()
                if key in ('id', 'name', 'icon', 'steam_id', 'window_class',
                           'launcher_group')
                and isinstance(value, str)
            }
            if saved != self.applications.get(saved['id']):
                self.applications[saved['id']] = saved
                self.dirty = True
                self.applications_dirty = True
        if (not self.dirty or now < self.next_retry
                or self.error and self.error.startswith('Cannot read')):
            return
        temporary_paths = []

        def save(path, value):
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, temporary = tempfile.mkstemp(
                prefix=path.name + '.', dir=path.parent)
            temporary_paths.append(temporary)
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                json.dump(value, stream, ensure_ascii=False, sort_keys=True)
                stream.write('\n')
            os.replace(temporary, path)
            temporary_paths.remove(temporary)

        try:
            save(self.path, sorted(self.names))
            if self.applications_dirty:
                save(self.applications_path, self.applications)
            self.dirty = False
            self.applications_dirty = False
            self.error = None
        except OSError as error:
            self.error = 'Cannot save inhibitor history: ' + str(error)
            self.next_retry = now + 10
        finally:
            for temporary in temporary_paths:
                if os.path.exists(temporary):
                    os.unlink(temporary)


def forced_inhibitions(enabled, apps, windows, windows_fresh, outputs):
    if not enabled or not outputs:
        return []
    if not windows_fresh:
        return [{'app': 'Selected apps', 'reason': 'Window status unavailable',
                 'locationUnknown': True, 'identityUnknown': False}]
    installed = {app_key(app['id']): app for app in apps}
    result = []
    for app in enabled:
        identity = app_key(app)
        details = installed.get(identity, {})
        aliases = window_aliases(identity, details)
        matches = [window for window in windows
                   if aliases & {app_key(window['desktop']), app_key(window['class'])}]
        relevant = [window for window in matches
                    if window['output'] in outputs or window['output'] in ('', 'ingen', 'unknown')]
        if relevant:
            result.append({'app': details.get('name', app), 'reason': 'Force inhibit (window open)',
                           'locationUnknown': any(window['output'] in ('', 'ingen', 'unknown')
                                                  for window in relevant),
                           'identityUnknown': False})
    if any(not window['desktop'].strip() and not window['class'].strip()
           and window['output'] in (*outputs, '', 'ingen', 'unknown') for window in windows):
        result.append({'app': 'Selected apps', 'reason': 'Window identity unavailable',
                       'locationUnknown': True, 'identityUnknown': True})
    return result


def decode_windows(payload):
    rows = json.loads(payload)
    if not isinstance(rows, list) or len(rows) > 4096:
        raise ValueError('Invalid app window snapshot')
    result = []
    for row in rows:
        if (not isinstance(row, dict)
                or not all(isinstance(row.get(key), str)
                           for key in ('desktop', 'class', 'output'))
                or ('fullscreen' in row and not isinstance(row['fullscreen'], bool))):
            raise ValueError('Invalid app window identity')
        result.append({key: row[key] for key in ('desktop', 'class', 'output', 'fullscreen')
                       if key in row})
    return result


def evaluate_inhibitions(inhibitions, exceptions, apps, windows, windows_fresh, outputs,
                         force_policies=()):
    """Classify screen-idle requests as blocking or explicitly allowed."""
    outputs = {outputs} if isinstance(outputs, str) else set(outputs)
    if not outputs:
        return [], []
    raw_exceptions = set(exceptions)
    exceptions = {app_key(item) for item in exceptions}
    force_policies = set(force_policies)
    aliases = {}
    identities = {}
    for app in apps:
        identity = app_key(app['id'])
        identities[identity] = app
        aliases.setdefault(app_key(app['name']), set()).add(identity)
    selected, allowed = [], []
    for request in inhibitions:
        if (not isinstance(request, dict)
                or not all(isinstance(request.get(key), str)
                           for key in ('kind', 'app', 'reason'))
                or ('mode' in request and not isinstance(request['mode'], str))
                or not is_screen_inhibition(request)):
            continue
        fallback_id = fallback_inhibition_id(request)
        forced = fallback_id in force_policies if fallback_id else False
        if fallback_id and fallback_id in raw_exceptions and not forced:
            item = {
                'app': 'Unknown application',
                'reason': request['reason'] or 'Unspecified reason',
                'policyId': fallback_id,
                'fallback': True,
                'occurrences': 1,
            }
            existing = next((row for row in allowed
                             if row.get('policyId') == fallback_id), None)
            if existing:
                existing['occurrences'] += 1
            else:
                allowed.append(item)
            continue
        identity = app_key(request['app'])
        if fallback_id:
            candidates = {fallback_id}
        elif identity in identities:
            candidates = {identity}
        else:
            candidates = aliases.get(identity, {identity})
        if identity.startswith('/') and not fallback_id:
            browser = executable_browser(identity)
            if browser in BROWSERS:
                browser_apps = identities.keys() & set(BROWSERS[browser][1])
                if len(browser_apps) == 1:
                    candidates = browser_apps
        if not fallback_id and (candidates <= exceptions or identity in exceptions):
            continue
        ambiguous = len(candidates) != 1
        window_keys = set()
        for candidate in candidates:
            window_keys.update(window_aliases(candidate, identities.get(candidate, {})))
        app_windows = [
            row for row in windows
            if window_keys & {app_key(row['desktop']), app_key(row['class'])}
        ]
        unknown = (ambiguous or not windows_fresh or not app_windows
                   or any(row['output'] in ('', 'ingen', 'unknown') for row in app_windows))
        if not unknown and not any(row['output'] in outputs for row in app_windows):
            continue
        resolved_identity = request.get('resolved_identity')
        resolved_name = (resolved_identity.get('name')
                         if isinstance(resolved_identity, dict) else None)
        item = {
            'app': ('Unknown application' if fallback_id
                    else resolved_name or inhibitor_display_name(request['app'])),
            'reason': request['reason'],
            'locationUnknown': unknown,
            'identityUnknown': (
                bool(fallback_id) or ambiguous
                or (not candidates & identities.keys() and not app_windows)),
        }
        if fallback_id:
            item.update({
                'policyId': fallback_id,
                'fallback': True,
                'forcePolicy': forced,
                'occurrences': 1,
            })
            existing = next((row for row in selected
                             if row.get('policyId') == fallback_id), None)
            if existing:
                existing['occurrences'] += 1
                existing['forcePolicy'] = existing.get('forcePolicy', False) or forced
                continue
        selected.append(item)
    return selected, allowed


def matching_inhibitions(inhibitions, exceptions, apps, windows, windows_fresh, outputs,
                         force_policies=()):
    """Return screen-idle requests that can affect a selected display."""
    blocking, _allowed = evaluate_inhibitions(
        inhibitions, exceptions, apps, windows, windows_fresh, outputs, force_policies)
    return blocking


class PlasmaInhibitions:
    def __init__(self, bus, dbus, clock=time.monotonic):
        self.bus = bus
        self.dbus = dbus
        self.clock = clock
        self.requests = []
        self.stamp = None
        self.error = 'Waiting for Plasma idle-inhibition status'
        self.next_poll = 0.0
        self.started = None
        self.generation = 0
        self.applications = []
        self.identity = DbusInhibitorIdentity(bus, dbus, clock=clock)

    def set_applications(self, apps):
        if isinstance(apps, list):
            self.applications = [app for app in apps if isinstance(app, dict)]

    def resolved_apps(self):
        return self.identity.active_apps(self.requests)

    def identity_diagnostics(self):
        return self.identity.drain_diagnostics()

    def poll(self, now):
        if self.started is not None and now - self.started > MAX_AGE:
            self.generation += 1
            self.started = None
            self.error = 'Plasma idle-inhibition request timed out'
        if self.started is not None or now < self.next_poll:
            return
        self.next_poll = now + INTERVAL
        self.started = now
        self.generation += 1
        generation = self.generation

        def failed(error):
            if generation != self.generation:
                return
            self.started = None
            self.error = 'Cannot read Plasma idle inhibitions: ' + str(error)

        def received(rows):
            if generation != self.generation:
                return
            try:
                result = []
                for row in rows:
                    if (len(row) != 5
                            or any(not isinstance(value, str) for value in row[:4])
                            or not isinstance(row[4], (int, str))
                            or not str(row[4]).isdigit()):
                        raise ValueError('Invalid Plasma inhibition entry')
                    result.append({'kind': str(row[0]), 'app': str(row[1]),
                                   'reason': str(row[2]), 'mode': str(row[3]),
                                   'cookie': int(row[4])})
            except (TypeError, ValueError) as error:
                failed(error)
                return
            self.requests = self.identity.apply(result, self.applications)
            self.stamp = self.clock()
            self.error = None
            self.started = None

        try:
            proxy = self.bus.get_object(SERVICE, PATH, introspect=False)
            interface = self.dbus.Interface(proxy, PROPERTIES)
            interface.Get(SERVICE, 'ActiveInhibitions', reply_handler=received,
                          error_handler=failed, timeout=MAX_AGE)
        except (self.dbus.DBusException, AttributeError) as error:
            failed(error)

    def health(self, now):
        if self.error:
            return self.error
        if self.stamp is None or now - self.stamp > MAX_AGE:
            return 'Plasma idle-inhibition status is stale'
        return None
