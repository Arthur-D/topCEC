# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only host equipment inventory; never opens devices or sends CEC commands."""
import json
import os
from pathlib import Path
import re
import shlex
import struct
import subprocess
from tempfile import NamedTemporaryFile

from display_connection import identify_connector

def _entries(directory):
    try:
        return sorted(Path(directory).iterdir())
    except FileNotFoundError:
        return []

def _input_axes(target):
    from evdev import ecodes

    text = (Path('/sys/class/input') / target.name / 'device/capabilities/abs').read_text(
        encoding='ascii').strip()
    words = text.split()
    if not words:
        raise ValueError('Empty absolute-axis capability bitmap')
    bits = 0
    for word in words:
        if not re.fullmatch(r'[0-9a-fA-F]+', word):
            raise ValueError('Invalid absolute-axis capability bitmap')
        bits = (bits << (8 * struct.calcsize('L'))) | int(word, 16)
    axes = []
    for code in range(ecodes.ABS_MT_SLOT):
        if bits & (1 << code):
            name = ecodes.ABS.get(code, f'ABS_{code:02X}')
            if isinstance(name, list):
                name = name[0]
            axes.append({'code': code, 'name': name})
    return axes


def discover_equipment():
    result = {'outputs': [], 'adapters': [], 'inputs': [], 'errors': []}
    try:
        command = subprocess.run(
            ['kscreen-doctor', '-o'], capture_output=True, text=True, timeout=5)
        if command.returncode:
            raise OSError(command.stderr.strip() or 'kscreen-doctor failed')
        output = re.sub(r'\x1b\[[0-9;]*m', '', command.stdout)
        for block in re.split(r'(?=^Output:)', output, flags=re.MULTILINE):
            match = re.match(r'\s*Output:\s+\d+\s+([^\s]+)', block)
            if match and not re.search(r'\bdisconnected\b', block):
                name = match.group(1)
                display = {
                    'path': name,
                    'label': name + (' (disabled)' if re.search(r'\bdisabled\b', block) else ''),
                }
                try:
                    display['connector'] = identify_connector(name)
                except (OSError, RuntimeError, ValueError) as error:
                    display['connector_error'] = str(error)
                result['outputs'].append(display)
    except (OSError, subprocess.TimeoutExpired) as error:
        result['errors'].append('Display discovery: ' + str(error))

    try:
        for path in _entries('/dev/serial/by-id'):
            # Only identify CEC-named serial adapters, not unrelated serial devices.
            if 'cec' in path.name.lower() and path.exists():
                result['adapters'].append({'path': str(path), 'label': path.name})
    except OSError as error:
        result['errors'].append('CEC adapter discovery: ' + str(error))

    try:
        devices = {}
        for directory in ('/dev/input/by-id', '/dev/input/by-path'):
            for path in _entries(directory):
                if 'event' in path.name and path.exists():
                    devices.setdefault(path.resolve(), []).append(path)
        for path in _entries('/dev/input'):
            if re.fullmatch(r'event\d+', path.name):
                if path.exists():
                    devices.setdefault(path.resolve(), []).append(path)
        for target, paths in devices.items():
            path = paths[0]
            name_file = Path('/sys/class/input') / target.name / 'device/name'
            try:
                name = name_file.read_text(encoding='utf-8', errors='replace').strip()
            except OSError as error:
                name = target.name
                result['errors'].append('Input name discovery: ' + str(error))
            try:
                axes = _input_axes(target)
            except (OSError, ValueError, ImportError) as error:
                axes = None
                result['errors'].append(f'Input axis discovery ({target.name}): {error}')
            result['inputs'].append({
                'path': str(path), 'label': f'{name} - {path}',
                'aliases': list(dict.fromkeys(
                    str(alias) for alias in [*paths[1:], target] if alias != path)),
                'axes': axes,
            })
    except OSError as error:
        result['errors'].append('Input device discovery: ' + str(error))
    return result


def cache_flatpak_icon(launcher, icon_name, cache_dir):
    # Exports are symlinks into deployments. Copy the image on the host so
    # the GUI only needs read access to topCEC's icon directory.
    if not launcher or not re.fullmatch(r'[\w.-]+', icon_name):
        return None
    share = Path(launcher).parent.parent
    if share.parts[-2:] not in (('export', 'share'), ('exports', 'share')):
        return None
    theme = share / 'icons/hicolor'
    sizes = ('scalable', '128x128', '256x256', '64x64', '512x512',
             '48x48', '32x32', '24x24', '16x16')
    for size in sizes:
        suffix = '.svg' if size == 'scalable' else '.png'
        source = theme / size / 'apps' / (icon_name + suffix)
        try:
            with source.open('rb') as stream:
                data = stream.read(1024 * 1024 + 1)
            if not data or len(data) > 1024 * 1024:
                continue
            cache_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            target = cache_dir / source.name
            if not target.is_file() or target.read_bytes() != data:
                temporary = None
                try:
                    with NamedTemporaryFile(dir=cache_dir, delete=False) as stream:
                        temporary = Path(stream.name)
                        stream.write(data)
                    temporary.replace(target)
                finally:
                    if temporary is not None:
                        temporary.unlink(missing_ok=True)
            return str(target)
        except OSError:
            continue
    return None


def discover_apps():
    from gi.repository import Gio

    apps = {}
    launchers = {}
    cache_dir = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    cache_dir = cache_dir / 'topcec/flatpak-icons'
    for app in Gio.AppInfo.get_all():
        identity = app.get_id()
        name = app.get_display_name()
        if identity and name and identity not in apps:
            row = {'id': identity, 'name': name}
            if not app.should_show():
                row['menu_hidden'] = True
            get_window_class = getattr(app, 'get_startup_wm_class', None)
            window_class = get_window_class() if get_window_class else None
            if window_class:
                row['window_class'] = window_class
            get_icon = getattr(app, 'get_icon', None)
            icon = get_icon() if get_icon else None
            if icon is not None:
                try:
                    icon_name = icon.to_string()
                except (AttributeError, TypeError, RuntimeError):
                    icon_name = None
                if icon_name:
                    row['icon'] = str(icon_name)
            get_commandline = getattr(app, 'get_commandline', None)
            commandline = get_commandline() if get_commandline else None
            try:
                executable = shlex.split(commandline or '')[0]
            except (ValueError, IndexError):
                executable = ''
            if executable.startswith('/'):
                row['executable'] = executable
                row['executable_name'] = Path(executable).name
            steam_uri = re.search(
                r"""(?:^|[\s"'])steam://rungameid/([0-9]+)(?=$|[\s"'])""",
                commandline or '', re.IGNORECASE)
            steam_desktop = re.fullmatch(r'steam_app_([0-9]+)\.desktop', identity,
                                         re.IGNORECASE)
            if steam_uri:
                row['steam_id'] = steam_uri.group(1)
            elif steam_desktop:
                row['steam_id'] = steam_desktop.group(1)
            flatpak_id = None
            get_string = getattr(app, 'get_string', None)
            if get_string:
                flatpak_id = get_string('X-Flatpak')
            if not flatpak_id and commandline:
                flatpak = re.search(r'(?:^|\s)flatpak\s+run(?:\s+[^-\s][^\s]*)*\s'
                                    r'(?:--[^=\s]+(?:=[^\s]+)?\s+)*'
                                    r'([A-Za-z0-9_][A-Za-z0-9_.-]*)',
                                    commandline)
                flatpak_id = flatpak.group(1) if flatpak else None
            if flatpak_id:
                row['flatpak_id'] = flatpak_id
                get_filename = getattr(app, 'get_filename', None)
                if get_filename:
                    cached = cache_flatpak_icon(
                        get_filename(), row.get('icon', flatpak_id), cache_dir)
                    if cached:
                        row['icon_file'] = cached
            apps[identity] = row

            get_boolean = getattr(app, 'get_boolean', None)
            # D-Bus activation uses the desktop ID to select the app.
            if (commandline and get_string and get_boolean
                    and not get_boolean('DBusActivatable')
                    and not get_boolean('X-KDE-SubstituteUID')):
                launcher = (name, commandline, window_class, row.get('steam_id'),
                            get_string('Path') or '', get_boolean('Terminal'))
                launchers.setdefault(launcher, []).append(row)

    for rows in launchers.values():
        if len(rows) > 1:
            group = min(row['id'] for row in rows)
            for row in rows:
                row['launcher_group'] = group
    return sorted(apps.values(), key=lambda app: (app['name'].casefold(), app['id']))


if __name__ == '__main__':
    inventory = discover_equipment()
    try:
        inventory['apps'] = discover_apps()
        inventory['apps_error'] = None
    except (ImportError, OSError, RuntimeError) as error:
        inventory['apps'] = []
        inventory['apps_error'] = 'Installed app discovery failed: ' + str(error)
    print(json.dumps(inventory, sort_keys=True))
