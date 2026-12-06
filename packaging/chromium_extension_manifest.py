#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""List and validate JavaScript files packaged for the Chromium extension."""
import argparse
import json
from pathlib import Path


def extension_files(manifest_path):
    manifest_path = Path(manifest_path)
    with manifest_path.open(encoding='utf-8') as stream:
        manifest = json.load(stream)

    references = []
    background = manifest.get('background')
    if not isinstance(background, dict):
        raise ValueError('manifest background must be an object')
    service_worker = background.get('service_worker')
    if service_worker is not None:
        references.append(service_worker)
    background_scripts = background.get('scripts', [])
    if not isinstance(background_scripts, list):
        raise ValueError('manifest background scripts must be an array')
    references.extend(background_scripts)
    content_scripts = manifest.get('content_scripts', [])
    if not isinstance(content_scripts, list):
        raise ValueError('manifest content_scripts must be an array')
    for script in content_scripts:
        if not isinstance(script, dict) or not isinstance(script.get('js', []), list):
            raise ValueError('manifest content script entries must contain js arrays')
        references.extend(script.get('js', []))

    names = ['manifest.json']
    for reference in references:
        if (not isinstance(reference, str) or '\n' in reference or '\r' in reference
                or Path(reference).suffix != '.js'):
            raise ValueError(f'invalid Chromium JavaScript reference: {reference!r}')
        path = Path(reference)
        if path.is_absolute() or '..' in path.parts or '.' in path.parts:
            raise ValueError(f'Chromium JavaScript reference is not relative: {reference!r}')
        if reference not in names:
            names.append(reference)
        if not (manifest_path.parent / path).is_file():
            raise ValueError(f'Chromium JavaScript file does not exist: {reference}')
    return names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    args = parser.parse_args()
    try:
        for name in extension_files(args.manifest):
            print(args.manifest.parent / name)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
