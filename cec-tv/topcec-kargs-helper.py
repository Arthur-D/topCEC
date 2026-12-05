#!/usr/bin/python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Narrow privileged helper for topCEC's rpm-ostree kernel argument."""
import os
import re
import subprocess
import sys


CONNECTOR = re.compile(r'[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)*-\d+')
RPM_OSTREE = '/usr/bin/rpm-ostree'


def main():
    if len(sys.argv) != 3 or sys.argv[1] not in ('append', 'delete'):
        raise ValueError('Usage: topcec-kargs-helper append|delete CONNECTOR')
    operation, connector = sys.argv[1:]
    if not CONNECTOR.fullmatch(connector):
        raise ValueError('Invalid DRM connector name')
    if not os.path.isfile('/run/ostree-booted'):
        raise RuntimeError('The host is not booted through ostree')
    if not os.access(RPM_OSTREE, os.X_OK):
        raise RuntimeError('rpm-ostree is unavailable')
    argument = f'--{operation}=video={connector}:e'
    return subprocess.run(
        [RPM_OSTREE, 'kargs', argument], check=False).returncode


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError) as error:
        print('topCEC kernel argument helper: ' + str(error), file=sys.stderr)
        sys.exit(2)
