"""Check profile persistence without launching Designer or accessing user settings."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
NATIVE = ROOT / 'tools/design-studio-native'


class DesignerProfileTests(unittest.TestCase):
    def test_preferences_survive_relaunch_but_tests_are_disposable(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / 'profile with spaces'
            env = dict(os.environ, TOPCEC_RESTRICTED_SANDBOX='1',
                       TOPCEC_DESIGNER_PROFILE=str(profile))
            states = []

            def launch(mode, action):
                result = subprocess.run(
                    ['sh', '-eu', '-c',
                     'mode=$1; . "$2"; printf "%s\\n" "$state"; ' + action,
                     'profile-test', mode, str(NATIVE / 'designer-state.sh')],
                    env=env, text=True, capture_output=True, check=True)
                lines = result.stdout.splitlines()
                states.append(lines[0])
                return lines[1:]

            try:
                launch('designer', 'printf saved > "$XDG_CONFIG_HOME/preference"')
                self.assertEqual(launch('designer',
                    'cat "$XDG_CONFIG_HOME/preference"'), ['saved'])
                for mode in ('self-test', 'runtime'):
                    launch(mode, 'test ! -e "$XDG_CONFIG_HOME/preference"; '
                           'test "$XDG_CONFIG_HOME" = "$state/config"')
                env.pop('TOPCEC_RESTRICTED_SANDBOX')
                launch('designer', 'test ! -e "$XDG_CONFIG_HOME/preference"')
                self.assertEqual(len(set(states)), len(states))
                self.assertEqual((profile / 'config/preference').read_text(), 'saved')
            finally:
                for state in states:
                    shutil.rmtree(state)

    def test_only_interactive_workbench_exposes_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fake = tmp / 'flatpak'
            fake.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
            fake.chmod(0o755)
            data = tmp / 'data with spaces'
            env = dict(os.environ, PATH=f'{tmp}:{os.environ["PATH"]}',
                       XDG_DATA_HOME=str(data))
            for args in ([], ['--self-test']):
                result = subprocess.run(
                    ['sh', str(NATIVE / 'launch-workbench.sh'), '--host', *args],
                    env=env, text=True, capture_output=True, check=True)
                argv = result.stdout.splitlines()
                mount = f'--filesystem={data}/topcec-design-studio-profile'
                self.assertEqual(mount in argv, not args)
                for restriction in ('--sandbox', '--unshare=network', '--nodevice=all',
                                    '--nosocket=session-bus', '--nosocket=system-bus'):
                    self.assertIn(restriction, argv)
                if not args:
                    self.assertLess(argv.index(mount), argv.index('io.qt.qtdesignstudio'))


if __name__ == '__main__':
    unittest.main()
