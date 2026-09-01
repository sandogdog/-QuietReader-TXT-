"""Windows integration smoke test for the native tray/Tk event boundary."""

import ctypes
from ctypes import wintypes
import tkinter as tk

import quiet_reader as reader


def main() -> None:
    reader.configure_win32_api()
    post_message = ctypes.windll.user32.PostMessageW
    post_message.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    ]
    post_message.restype = wintypes.BOOL

    root = tk.Tk()
    app = reader.QuietReader(root)
    sent = 0

    def send_click() -> None:
        nonlocal sent
        if not app.tray_hwnd:
            root.after(100, send_click)
            return
        if not post_message(
            wintypes.HWND(app.tray_hwnd),
            reader.WM_TRAYICON,
            reader.TRAY_ICON_ID,
            reader.WM_LBUTTONUP,
        ):
            raise OSError("PostMessageW failed")
        sent += 1
        if sent < 12:
            root.after(450, send_click)
        else:
            root.after(750, app.close)

    root.after(500, send_click)
    root.mainloop()
    if sent != 12:
        raise RuntimeError(f"Expected 12 tray events, sent {sent}")


if __name__ == "__main__":
    main()
