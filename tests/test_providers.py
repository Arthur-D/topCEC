"""Hardware-free tests for monitor provider interfaces."""
# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'cec-tv'))
from monitor import (CecPower, EvdevActivityProvider, FirefoxMediaProvider,
                     PointerSourceDevice, PointerSourceTracker, is_pointer_device)
from providers import ActivityProvider, CecBackend, MediaProvider


class ProviderInterfaceChecks(unittest.TestCase):
    def test_existing_providers_satisfy_structural_interfaces(self):
        provider = EvdevActivityProvider(
            SimpleNamespace(ABS_RZ=2, ABS_MT_SLOT=47, EV_ABS=3, ABS={}),
            2.0, 5.0)
        media = FirefoxMediaProvider()
        power = CecPower('MOCK')
        self.assertIsInstance(provider, ActivityProvider)
        self.assertIsInstance(media, MediaProvider)
        self.assertIsInstance(power, CecBackend)

    def test_evdev_provider_preserves_focus_and_deadzone_rules(self):
        ecodes = SimpleNamespace(ABS_RZ=2, ABS_MT_SLOT=47, EV_ABS=3, EV_KEY=1,
                                 ABS={2: 'ABS_RZ', 0: 'ABS_X'})
        provider = EvdevActivityProvider(ecodes, 2.0, 5.0)
        info = lambda value, fuzz=0: SimpleNamespace(
            min=0, max=1000, value=value, fuzz=fuzz)
        device = SimpleNamespace(capabilities=lambda absinfo: {
            ecodes.EV_ABS: [(0, info(100)), (2, info(500)), (47, info(0))]})
        state = {'axes': provider.seed(device)}
        self.assertEqual(set(state['axes']), {0, 2})
        self.assertEqual(state['axes'][2].threshold, 50)
        event = SimpleNamespace(type=ecodes.EV_ABS, code=0, value=200)
        self.assertIsNone(provider.event_activity(state, event, False))
        event.value = 220
        self.assertEqual(
            provider.event_activity(state, event, True),
            'wheel/pedal (ABS_X, value 220, movement 2% (20 raw counts), threshold 20)')
        key = SimpleNamespace(type=ecodes.EV_KEY, value=1)
        self.assertIsNone(provider.event_activity(state, key, False))
        self.assertEqual(provider.event_activity(state, key, True), 'keyboard/wheel')

    def test_axis_overrides_are_per_device_and_preserve_legacy_defaults(self):
        ecodes = SimpleNamespace(ABS_RZ=5, ABS_MT_SLOT=47, EV_ABS=3)
        provider = EvdevActivityProvider(ecodes, 2, 5, {
            '/mock/wheel': {'0': 10, '5': 15},
        })
        info = SimpleNamespace(min=0, max=1000, value=500, fuzz=0)
        device = SimpleNamespace(path='/mock/wheel',
                                 capabilities=lambda absinfo: {3: [(0, info), (5, info)]})
        self.assertEqual(provider.seed(device)[0].threshold, 100)
        self.assertEqual(provider.seed(device)[5].threshold, 150)
        device.path = '/mock/other'
        self.assertEqual(provider.seed(device)[0].threshold, 20)
        self.assertEqual(provider.seed(device)[5].threshold, 50)

    def test_device_aliases_and_current_selection_resolve_to_same_override(self):
        ecodes = SimpleNamespace(ABS_RZ=5, ABS_MT_SLOT=47, EV_ABS=3)
        info = SimpleNamespace(min=0, max=1000, value=500, fuzz=0)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / 'event0'
            target.touch()
            alias = Path(directory) / 'wheel'
            alias.symlink_to(target)
            provider = EvdevActivityProvider(ecodes, 2, 5, {str(alias): {'0': 12}})
            device = SimpleNamespace(path='/old/missing/path',
                                     capabilities=lambda absinfo: {3: [(0, info)]})
            self.assertEqual(provider.seed(device, str(target))[0].threshold, 120)


class PointerSourceChecks(unittest.TestCase):
    def setUp(self):
        self.codes = SimpleNamespace(
            EV_SYN=0, EV_REL=2, EV_ABS=3, EV_KEY=1, SYN_REPORT=0,
            SYN_DROPPED=3, REL_X=0, REL_Y=1, ABS_X=0, ABS_Y=1,
            BTN_MOUSE=0x110, BTN_TASK=0x117, BTN_TOUCH=0x14a,
            BTN_STYLUS=0x14b, BTN_STYLUS2=0x14c)
        self.pointer = PointerSourceTracker(Mock(), self.codes)
        self.pointer.next_scan = float('inf')
        self.device = Mock()
        self.device.name = 'Virtual Absolute Mouse'
        self.path = '/dev/input/event12'
        self.identity = str(Path(self.path).resolve())
        self.pointer.devices[self.identity] = PointerSourceDevice(
            self.device, self.path, self.identity)

    def source(self, *events):
        self.device.read.side_effect = [iter(events), BlockingIOError()]
        with patch('monitor.time.time', return_value=100):
            return self.pointer.source()

    @staticmethod
    def event(event_type, code, value, stamp):
        return SimpleNamespace(
            type=event_type, code=code, value=value, timestamp=lambda: stamp)

    def test_source_attributes_recent_absolute_zero_and_excludes_stale_or_future_input(self):
        for value, stamp, identified in (
                (0, 99.98, True), (1, 99.5, False), (2, 100.01, False)):
            with self.subTest(stamp=stamp):
                source = self.source(self.event(3, 0, value, stamp))
                self.assertEqual('high confidence' in source, identified)
                if not identified:
                    self.assertTrue(source.startswith('unknown'))

    def test_relative_motion_is_detected_but_overrun_clears_attribution(self):
        motion = self.event(2, 1, -2, 99.99)
        dropped = SimpleNamespace(type=0, code=3)
        resynced = SimpleNamespace(type=0, code=0)
        self.assertIn('high confidence', self.source(motion))
        self.assertIn('ambiguous', self.source(dropped))
        self.assertIn('high confidence', self.source(resynced, motion))

    def test_disconnected_device_is_optional(self):
        self.device.read.side_effect = OSError('device disconnected')
        self.assertEqual(
            self.pointer.source(), 'unknown (no recent pointer input event)')
        self.device.close.assert_called_once_with()

    def test_multiple_recent_pointer_devices_are_ambiguous(self):
        other = Mock()
        other.name = 'Physical Mouse'
        other.read.side_effect = [
            iter([self.event(2, 0, 4, 99.995)]), BlockingIOError()]
        other_identity = str(Path('/dev/input/event8').resolve())
        self.pointer.devices[other_identity] = PointerSourceDevice(
            other, '/dev/input/event8', other_identity)
        self.device.read.side_effect = [
            iter([self.event(3, 0, 100, 99.999)]), BlockingIOError()]
        with patch('monitor.time.time', return_value=100):
            attribution = self.pointer.attribute()
        self.assertEqual(attribution['status'], 'ambiguous')
        self.assertEqual(set(attribution['identities']), {
            self.identity, other_identity})

    def test_attribution_reports_selected_or_excluded_by_resolved_identity(self):
        event = self.event(2, 0, 2, 99.999)
        self.device.read.side_effect = [iter([event]), BlockingIOError()]
        self.pointer.configure(['/mock/mouse-alias'])
        with patch('monitor.time.time', return_value=100):
            excluded = self.pointer.attribute()
        self.assertFalse(excluded['enabled'])

        self.pointer.configure([self.identity])
        self.device.read.side_effect = [iter([event]), BlockingIOError()]
        with patch('monitor.time.time', return_value=100):
            selected = self.pointer.attribute()
        self.assertTrue(selected['enabled'])

    def test_pointer_capabilities_cover_physical_and_virtual_shapes(self):
        relative = Mock(capabilities=Mock(return_value={2: [0, 1], 1: [0x110]}))
        absolute = Mock(capabilities=Mock(return_value={3: [0, 1], 1: [0x110]}))
        touch = Mock(capabilities=Mock(return_value={3: [0, 1], 1: [0x14a]}))
        controller = Mock(capabilities=Mock(return_value={3: [0, 1], 1: [0x130]}))
        self.assertTrue(is_pointer_device(relative, self.codes))
        self.assertTrue(is_pointer_device(absolute, self.codes))
        self.assertTrue(is_pointer_device(touch, self.codes))
        self.assertFalse(is_pointer_device(controller, self.codes))


if __name__ == '__main__':
    unittest.main(verbosity=2)
