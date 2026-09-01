"""Regression tests for responsive, lossless hotkey edge collection."""

import queue
import threading
import unittest
from unittest import mock

import quiet_reader as reader


class CountingStopEvent:
    def __init__(self, waits_before_stop: int) -> None:
        self.waits_before_stop = waits_before_stop
        self.wait_count = 0

    def is_set(self) -> bool:
        return self.wait_count >= self.waits_before_stop

    def wait(self, _timeout: float) -> bool:
        self.wait_count += 1
        return self.is_set()


class HotkeyMonitorTests(unittest.TestCase):
    def make_poll_app(self, *, locked: bool, pending_f: bool):
        app = reader.QuietReader.__new__(reader.QuietReader)
        app.consume_tray_actions = mock.Mock(return_value=True)
        app.pending_hotkey_actions = queue.SimpleQueue()
        app.visibility_toggle_pending = pending_f
        app.visibility_toggle_lock = threading.Lock()
        app.hotkeys_locked = locked
        app.toggle_window_visibility = mock.Mock()
        app.perform_global_action = mock.Mock()
        app.root = mock.Mock()
        return app

    def test_locked_shortcuts_discard_pending_f(self) -> None:
        app = self.make_poll_app(locked=True, pending_f=True)

        app.poll_hotkey()

        app.toggle_window_visibility.assert_not_called()
        self.assertFalse(app.visibility_toggle_pending)

    def test_lock_press_wins_over_f_from_same_batch(self) -> None:
        app = self.make_poll_app(locked=False, pending_f=True)
        app.pending_hotkey_actions.put("lock")
        app.toggle_hotkey_lock = lambda: setattr(
            app, "hotkeys_locked", not app.hotkeys_locked
        )

        app.poll_hotkey()

        self.assertTrue(app.hotkeys_locked)
        app.toggle_window_visibility.assert_not_called()

    def test_unlock_does_not_run_f_captured_while_locked(self) -> None:
        app = self.make_poll_app(locked=True, pending_f=True)
        app.pending_hotkey_actions.put("lock")
        app.toggle_hotkey_lock = lambda: setattr(
            app, "hotkeys_locked", not app.hotkeys_locked
        )

        app.poll_hotkey()

        self.assertFalse(app.hotkeys_locked)
        app.toggle_window_visibility.assert_not_called()

    def test_visible_window_is_hidden_without_foreground_check(self) -> None:
        app = reader.QuietReader.__new__(reader.QuietReader)
        app.window_is_minimized = mock.Mock(return_value=False)
        app.panic_minimize = mock.Mock()
        app.restore_window = mock.Mock()

        app.toggle_window_visibility()

        app.panic_minimize.assert_called_once_with()
        app.restore_window.assert_not_called()

    def test_hidden_window_is_restored(self) -> None:
        app = reader.QuietReader.__new__(reader.QuietReader)
        app.window_is_minimized = mock.Mock(return_value=True)
        app.panic_minimize = mock.Mock()
        app.restore_window = mock.Mock()

        app.toggle_window_visibility()

        app.restore_window.assert_called_once_with()
        app.panic_minimize.assert_not_called()

    def test_two_quick_presses_are_queued_as_two_actions(self) -> None:
        app = reader.QuietReader.__new__(reader.QuietReader)
        app.hotkey_stop_event = CountingStopEvent(4)
        app.pending_hotkey_actions = queue.SimpleQueue()
        app.visibility_toggle_pending = False
        app.visibility_toggle_lock = threading.Lock()
        app.global_action_states = {}
        states = iter(
            [
                {"next": True},
                {"next": False},
                {"next": True},
                {"next": False},
            ]
        )
        app.read_global_actions = lambda: next(states)

        app.monitor_hotkeys()

        self.assertEqual(app.pending_hotkey_actions.get_nowait(), "next")
        self.assertEqual(app.pending_hotkey_actions.get_nowait(), "next")
        with self.assertRaises(queue.Empty):
            app.pending_hotkey_actions.get_nowait()

    def test_repeated_f_presses_collapse_while_ui_is_busy(self) -> None:
        app = reader.QuietReader.__new__(reader.QuietReader)
        app.hotkey_stop_event = CountingStopEvent(4)
        app.pending_hotkey_actions = queue.SimpleQueue()
        app.visibility_toggle_pending = False
        app.visibility_toggle_lock = threading.Lock()
        app.global_action_states = {}
        states = iter(
            [
                {"minimize": True},
                {"minimize": False},
                {"minimize": True},
                {"minimize": False},
            ]
        )
        app.read_global_actions = lambda: next(states)

        app.monitor_hotkeys()

        self.assertTrue(app.visibility_toggle_pending)
        with self.assertRaises(queue.Empty):
            app.pending_hotkey_actions.get_nowait()

    def test_shared_recent_press_bit_does_not_trigger_action(self) -> None:
        app = reader.QuietReader.__new__(reader.QuietReader)
        key_states = {
            reader.VK_C: 0x0001,
            reader.VK_CONTROL: 0,
            reader.VK_SHIFT: 0,
            reader.VK_MENU: 0,
        }

        with mock.patch.object(reader.sys, "platform", "win32"):
            self.assertFalse(
                app.global_combo_pressed(reader.VK_C, key_states=key_states)
            )


if __name__ == "__main__":
    unittest.main()
