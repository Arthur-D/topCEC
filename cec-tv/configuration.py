# SPDX-License-Identifier: GPL-3.0-or-later
"""Versioned JSON configuration for the topCEC monitor."""
import json
import math
import os
from pathlib import Path
import tempfile

from display_connection import validate_connector

SCHEMA_VERSION = 1
CHROMIUM_BROWSERS = ('chromium', 'chrome', 'brave', 'edge', 'vivaldi')
DEFAULT_CONFIG = {
    'target_output': '',
    'timeout_seconds': 300,
    'mapping_ttl_seconds': 15.0,
    'devices': [],
    'consider_input_devices': True,
    'mouse_output': None,
    'mouse_outputs': None,
    'mute_labels': ['Mute tab'],
    'firefox_audio_blocks_standby': False,
    'chromium_audio_blocks_standby': [],
    'firefox_video_blocks_standby': False,
    'chromium_video_blocks_standby': [],
    'idle_inhibition_apps': [],
    'idle_inhibition_exceptions': [],
    'force_inhibition_apps': [],
    'allow_standby_on_unknown_app_status': False,
    'cec_enabled': False,
    'cec_port': '',
    'kde_timeout': True,
    'require_snapshot': False,
    'axis_deadzone_percent': 0.0,
    'rz_deadzone_percent': 0.0,
    'device_axis_deadzones': {},
    'keep_display_connected': [],
    'keep_display_connected_managed': [],
}


def default_config_path():
    config_home = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config'))
    return config_home / 'topcec' / 'config.json'


def validate_config(value):
    if not isinstance(value, dict):
        raise ValueError('Configuration root must be a JSON object')
    version = value.get('schema_version')
    if type(version) is not int or version != SCHEMA_VERSION:
        raise ValueError(f'Unsupported configuration schema_version: {version!r}')
    unknown = set(value) - {'schema_version', *DEFAULT_CONFIG}
    if unknown:
        raise ValueError('Unknown configuration keys: ' + ', '.join(sorted(unknown)))

    config = DEFAULT_CONFIG.copy()
    config.update({key: item for key, item in value.items() if key != 'schema_version'})
    if (not isinstance(config['target_output'], str)
            or (config['target_output'] and not config['target_output'].strip())):
        raise ValueError('target_output must be a valid display name or empty')
    if config['timeout_seconds'] is not None and (
        type(config['timeout_seconds']) is not int or config['timeout_seconds'] <= 0
    ):
        raise ValueError('timeout_seconds must be a positive integer or null')
    ttl = config['mapping_ttl_seconds']
    if type(ttl) not in (int, float) or not math.isfinite(ttl) or ttl <= 0:
        raise ValueError('mapping_ttl_seconds must be a positive finite number')
    config['mapping_ttl_seconds'] = float(ttl)
    for key in ('devices', 'mute_labels'):
        values = config[key]
        if (not isinstance(values, list) or (key == 'mute_labels' and not values)
                or any(not isinstance(item, str) or not item.strip() for item in values)):
            raise ValueError(f'{key} must be a non-empty array of non-empty strings')
    for key in ('idle_inhibition_apps', 'idle_inhibition_exceptions', 'force_inhibition_apps'):
        apps = config[key]
        if (not isinstance(apps, list)
                or any(not isinstance(item, str) or not item.strip() for item in apps)
                or len(set(apps)) != len(apps)):
            raise ValueError(f'{key} must be an array of unique app IDs')
    for key in ('chromium_audio_blocks_standby', 'chromium_video_blocks_standby'):
        browsers = config[key]
        if (not isinstance(browsers, list)
                or any(not isinstance(item, str) or item not in CHROMIUM_BROWSERS for item in browsers)
                or len(set(browsers)) != len(browsers)):
            raise ValueError(f'{key} must contain unique supported browser IDs')
    for key in ('cec_enabled', 'kde_timeout', 'require_snapshot', 'consider_input_devices',
                'firefox_audio_blocks_standby', 'firefox_video_blocks_standby',
                'allow_standby_on_unknown_app_status'):
        if type(config[key]) is not bool:
            raise ValueError(f'{key} must be a boolean')
    if config['cec_enabled'] and not config['target_output'].strip():
        raise ValueError('target_output must be selected when CEC is enabled')
    if config['mouse_output'] is not None and (
            not isinstance(config['mouse_output'], str) or not config['mouse_output'].strip()):
        raise ValueError('mouse_output must be a non-empty string or null')
    outputs = config['mouse_outputs']
    if outputs is not None and (
            not isinstance(outputs, list)
            or any(not isinstance(item, str) or not item.strip() for item in outputs)
            or len(set(outputs)) != len(outputs)):
        raise ValueError('mouse_outputs must be null or an array of unique display names')
    if (not isinstance(config['cec_port'], str)
            or (config['cec_port'] and not config['cec_port'].strip())
            or (config['cec_enabled'] and not config['cec_port'].strip())):
        raise ValueError('cec_port must be selected when CEC is enabled')
    for key in ('axis_deadzone_percent', 'rz_deadzone_percent'):
        number = config[key]
        if (type(number) not in (int, float) or not math.isfinite(number)
                or not 0 <= number <= 25):
            raise ValueError(f'{key} must be a finite number from 0 to 25')
        config[key] = float(number)
    overrides = config['device_axis_deadzones']
    if not isinstance(overrides, dict):
        raise ValueError('device_axis_deadzones must be an object')
    for path, axes in overrides.items():
        if not isinstance(path, str) or not path.strip() or not isinstance(axes, dict):
            raise ValueError('device_axis_deadzones must map device paths to axis objects')
        for code, number in axes.items():
            if (not isinstance(code, str) or not code.isascii() or not code.isdecimal()
                    or str(int(code)) != code or not 0 <= int(code) < 47
                    or type(number) not in (int, float) or not math.isfinite(number)
                    or not 0 <= number <= 25):
                raise ValueError('Invalid device axis deadzone')
    for key in ('keep_display_connected', 'keep_display_connected_managed'):
        connectors = config[key]
        if (not isinstance(connectors, list)
                or any(not isinstance(connector, str) for connector in connectors)
                or len(set(connectors)) != len(connectors)):
            raise ValueError(f'{key} must be an array of unique DRM connector names')
        try:
            for connector in connectors:
                validate_connector(connector)
        except ValueError as error:
            raise ValueError(f'{key}: {error}') from error
    if not set(config['keep_display_connected_managed']) <= set(
            config['keep_display_connected']):
        raise ValueError(
            'keep_display_connected_managed must be a subset of keep_display_connected')
    return config


def mouse_outputs(config):
    if config['mouse_outputs'] is not None:
        return config['mouse_outputs']
    output = config['mouse_output'] or config['target_output']
    return [output] if output else []


def load_config(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f'Cannot load configuration {path}: {error}') from error
    return validate_config(value)


def save_config(path, value):
    config = validate_config(value)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_path = tempfile.mkstemp(
        prefix=target.name + '.', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'schema_version': SCHEMA_VERSION, **config}, stream, indent=2)
            stream.write('\n')
        os.chmod(temporary_path, 0o600)
        os.replace(temporary_path, target)
    except Exception:
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass
        raise
    return config


def merge_cli(config, args):
    for key, value in (
        ('target_output', args.target),
        ('timeout_seconds', args.timeout_seconds),
        ('mapping_ttl_seconds', args.mapping_ttl),
        ('devices', args.device),
        ('mute_labels', args.mute_label),
        ('cec_enabled', args.cec),
        ('cec_port', args.cec_port),
        ('kde_timeout', args.kde_timeout),
        ('require_snapshot', args.require_snapshot),
        ('axis_deadzone_percent', args.axis_deadzone_percent),
        ('rz_deadzone_percent', args.rz_deadzone_percent),
    ):
        if value is not None:
            config[key] = value
    return validate_config({'schema_version': SCHEMA_VERSION, **config})
