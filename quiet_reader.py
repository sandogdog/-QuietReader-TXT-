from __future__ import annotations

import bisect
import ctypes
from ctypes import wintypes
import json
import os
import re
import sys
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from tkinter import font as tkfont


APP_NAME = "智能文档助手"
VK_F = 0x46
VK_A = 0x41
VK_C = 0x43
VK_D = 0x44
VK_O = 0x4F
VK_S = 0x53
VK_Z = 0x5A
VK_UP = 0x26
VK_DOWN = 0x28
VK_PRIOR = 0x21
VK_NEXT = 0x22
VK_ADD = 0x6B
VK_SUBTRACT = 0x6D
VK_OEM_PLUS = 0xBB
VK_OEM_MINUS = 0xBD
VK_OEM_5 = 0xDC
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12

PAPER = "#ffffff"
INK = "#3e4248"
MUTED = "#9299a0"
ACCENT = "#8fa39a"
PANEL = "#ffffff"


def user_data_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home())
    return Path(base) / "QuietReader" / "settings.json"


def read_txt(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16")
    for encoding in ("utf-8", "gb18030", "big5"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    return data.decode("utf-8", errors="replace")


class QuietReader:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(APP_NAME)
        self.root.minsize(360, 260)
        self.root.configure(bg=PAPER)
        self.root.overrideredirect(True)
        self.icon_path = Path(__file__).resolve().parent / "assets" / "document_ai.ico"
        self.icon_handles: list[int] = []
        if sys.platform == "win32" and self.icon_path.is_file():
            try:
                self.root.iconbitmap(str(self.icon_path))
            except tk.TclError:
                pass

        self.settings_path = user_data_path()
        self.settings = self.load_settings()
        self.text = ""
        self.file_path: Path | None = None
        self.pages: list[str] = []
        self.page_starts: list[int] = []
        self.page_index = 0
        self.current_anchor = 0
        self.resize_job: str | None = None
        self.toolbar_visible = True
        self.stealth = bool(self.settings.get("stealth", False))
        self.topmost = tk.BooleanVar(value=bool(self.settings.get("topmost", True)))
        self.opacity = tk.DoubleVar(value=float(self.settings.get("opacity", 0.48)))
        self.font_size = int(self.settings.get("font_size", 15))
        positions = self.settings.get("positions", {})
        self.positions: dict[str, int] = positions if isinstance(positions, dict) else {}
        recent_files = self.settings.get("recent_files", [])
        self.recent_files: list[str] = recent_files if isinstance(recent_files, list) else []
        self.global_action_states: dict[str, bool] = {}
        self.save_job: str | None = None
        self.resize_mode = ""
        self.pointer_start = (0, 0)
        self.geometry_start = (0, 0, 0, 0)
        self.drag_offset = (0, 0)
        self.window_ready = False
        self.user_geometry_changed = False

        saved_geometry = self.settings.get("geometry", "")
        geometry_version = self.settings.get("geometry_version", 0)
        geometry = (
            saved_geometry
            if (
                geometry_version >= 3
                and isinstance(saved_geometry, str)
                and self.geometry_is_visible(saved_geometry)
            )
            else self.default_bottom_right_geometry()
        )
        try:
            self.root.geometry(geometry)
        except tk.TclError:
            geometry = self.default_bottom_right_geometry()
            self.root.geometry(geometry)
        self.startup_geometry = geometry
        self.last_normal_geometry = geometry

        self.build_ui()
        self.bind_events()
        self.apply_topmost()
        self.apply_opacity()
        self.root.after(50, self.configure_windows_window)
        self.root.after(100, self.poll_hotkey)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(180, self.show_welcome)
        self.root.after(800, self.schedule_save)

    def build_ui(self) -> None:
        self.titlebar = tk.Frame(self.root, bg="#ffffff", height=32)
        self.titlebar.pack(fill="x")
        self.titlebar.pack_propagate(False)
        self.title_label = tk.Label(
            self.titlebar,
            text=f"  {APP_NAME}",
            bg="#ffffff",
            fg=INK,
            anchor="w",
            font=("Microsoft YaHei UI", 9),
        )
        self.title_label.pack(side="left", fill="both", expand=True)
        title_button = dict(
            bg="#ffffff",
            fg=MUTED,
            activebackground="#ececec",
            activeforeground=INK,
            relief="flat",
            bd=0,
            width=5,
            cursor="hand2",
            font=("Segoe UI", 10),
        )
        tk.Button(self.titlebar, text="—", command=self.panic_minimize, **title_button).pack(side="left", fill="y")
        tk.Button(
            self.titlebar,
            text="×",
            command=self.close,
            bg="#ffffff",
            fg=MUTED,
            activebackground="#e86a6a",
            activeforeground="#ffffff",
            relief="flat",
            bd=0,
            width=5,
            cursor="hand2",
            font=("Segoe UI", 11),
        ).pack(side="left", fill="y")
        for draggable in (self.titlebar, self.title_label):
            draggable.bind("<ButtonPress-1>", self.start_window_drag)
            draggable.bind("<B1-Motion>", self.drag_window)
            draggable.bind("<ButtonRelease-1>", self.finish_window_drag)

        self.toolbar = tk.Frame(self.root, bg=PANEL, padx=10, pady=8)
        self.toolbar.pack(fill="x")

        button_opts = dict(
            bg=PANEL,
            fg=INK,
            activebackground="#f1f2f3",
            activeforeground=INK,
            relief="flat",
            bd=0,
            padx=9,
            pady=5,
            cursor="hand2",
            font=("Microsoft YaHei UI", 9),
        )
        tk.Button(self.toolbar, text="打开 TXT", command=self.open_file, **button_opts).pack(side="left")
        self.shelf_button = tk.Menubutton(self.toolbar, text="书架", **button_opts)
        self.shelf_menu = tk.Menu(
            self.shelf_button,
            tearoff=False,
            bg=PAPER,
            fg=INK,
            activebackground=PANEL,
            activeforeground=INK,
            font=("Microsoft YaHei UI", 9),
        )
        self.shelf_button.config(menu=self.shelf_menu)
        self.shelf_button.pack(side="left", padx=(3, 0))
        self.refresh_shelf_menu()
        self.file_label = tk.Label(
            self.toolbar,
            text="尚未打开文件",
            bg=PANEL,
            fg=MUTED,
            anchor="w",
            font=("Microsoft YaHei UI", 9),
        )
        self.file_label.pack(side="left", fill="x", expand=True, padx=(8, 4))

        self.topmost_check = tk.Checkbutton(
            self.toolbar,
            text="置顶",
            variable=self.topmost,
            command=self.apply_topmost,
            bg=PANEL,
            fg=INK,
            activebackground=PANEL,
            selectcolor=PAPER,
            font=("Microsoft YaHei UI", 9),
        )
        self.topmost_check.pack(side="right")
        self.stealth_button = tk.Button(
            self.toolbar, text="恢复颜色" if self.stealth else "淡化", command=self.toggle_stealth, **button_opts
        )
        self.stealth_button.pack(side="right", padx=3)

        self.reader = tk.Frame(self.root, bg=PAPER)
        self.reader.pack(fill="both", expand=True)
        self.body_font = tkfont.Font(family="Microsoft YaHei UI", size=self.font_size)
        self.char_width_cache: dict[str, int] = {}
        self.body = tk.Label(
            self.reader,
            text="",
            bg=PAPER,
            fg=INK,
            justify="left",
            anchor="nw",
            font=self.body_font,
            padx=26,
            pady=20,
        )
        self.body.pack(fill="both", expand=True)

        self.footer = tk.Frame(self.root, bg=PAPER, padx=16, pady=7)
        self.footer.pack(fill="x")
        self.tip_label = tk.Label(
            self.footer,
            text="全局：Z C 翻页   A 淡化   S 置顶   D 隐藏栏   F 隐藏/恢复   | 关闭",
            bg=PAPER,
            fg=MUTED,
            font=("Microsoft YaHei UI", 8),
        )
        self.tip_label.pack(side="left")
        self.page_nav = tk.Frame(self.footer, bg=PAPER)
        self.page_nav.pack(side="right")
        self.page_label = tk.Label(
            self.page_nav, text="0 / 0", bg=PAPER, fg=ACCENT, font=("Segoe UI", 9, "bold")
        )
        self.page_label.pack(side="left", padx=(0, 8))
        tk.Label(
            self.page_nav, text="到", bg=PAPER, fg=MUTED, font=("Microsoft YaHei UI", 8)
        ).pack(side="left")
        self.jump_var = tk.StringVar()
        self.jump_entry = tk.Entry(
            self.page_nav,
            textvariable=self.jump_var,
            width=6,
            justify="center",
            relief="solid",
            bd=1,
            bg="#ffffff",
            fg=INK,
            font=("Segoe UI", 9),
        )
        self.jump_entry.pack(side="left", padx=4)
        self.jump_entry.bind("<Return>", lambda _e: self.jump_to_page())
        tk.Button(
            self.page_nav,
            text="跳转",
            command=self.jump_to_page,
            bg=PANEL,
            fg=INK,
            activebackground="#f1f2f3",
            relief="flat",
            bd=0,
            padx=6,
            cursor="hand2",
            font=("Microsoft YaHei UI", 8),
        ).pack(side="left")

    def bind_events(self) -> None:
        if sys.platform != "win32":
            self.root.bind("<KeyPress-z>", lambda _e: self.previous_page())
            self.root.bind("<KeyPress-c>", lambda _e: self.next_page())
            self.root.bind("<bar>", lambda _e: self.close())
            self.root.bind("<Prior>", lambda _e: self.previous_page())
            self.root.bind("<Next>", lambda _e: self.next_page())
            self.root.bind("<Control-o>", lambda _e: self.open_file())
            for key in ("<KeyPress-a>", "<KeyPress-A>"):
                self.root.bind(key, lambda _e: self.toggle_stealth())
            for key in ("<KeyPress-s>", "<KeyPress-S>"):
                self.root.bind(key, lambda _e: self.toggle_topmost())
            for key in ("<KeyPress-d>", "<KeyPress-D>"):
                self.root.bind(key, lambda _e: self.toggle_toolbar())
            for key in ("<KeyPress-f>", "<KeyPress-F>"):
                self.root.bind(key, lambda _e: self.panic_minimize())
            self.root.bind("<Control-minus>", lambda _e: self.change_font(-1))
            self.root.bind("<Control-plus>", lambda _e: self.change_font(1))
            self.root.bind("<Control-equal>", lambda _e: self.change_font(1))
            self.root.bind("<Control-Up>", lambda _e: self.change_opacity(0.05))
            self.root.bind("<Control-Down>", lambda _e: self.change_opacity(-0.05))
        self.root.bind("<MouseWheel>", self.mouse_wheel)
        self.root.bind("<Configure>", self.on_resize)
        self.root.bind("<Motion>", self.update_resize_cursor, add="+")
        self.root.bind("<ButtonPress-1>", self.start_edge_resize, add="+")
        self.root.bind("<B1-Motion>", self.resize_window, add="+")
        self.root.bind("<ButtonRelease-1>", self.stop_edge_resize, add="+")

    def show_welcome(self) -> None:
        if self.text:
            return
        self.body.config(
            text=(
                f"{APP_NAME}\n\n"
                "以下快捷键无需选中阅读器窗口\n"
                "Ctrl+O  打开 TXT 文件\n"
                "Z  C  或滚轮翻页\n"
                "A  在正常颜色和淡化模式间切换\n"
                "S  开关窗口置顶\n"
                "D  隐藏 / 显示工具栏\n"
                "Ctrl + / -  调整字号\n"
                "F  最小化 / 恢复并选中窗口\n"
                "|  保存进度并紧急关闭"
            )
        )

    def open_file(self) -> None:
        initial = self.settings.get("last_dir") or str(Path.home())
        filename = filedialog.askopenfilename(
            title="打开 TXT 小说",
            initialdir=initial,
            filetypes=(("TXT 文本", "*.txt"), ("所有文件", "*.*")),
        )
        if not filename:
            return
        self.load_file(Path(filename))

    def load_file(self, path: Path) -> None:
        try:
            content = read_txt(path)
        except OSError as exc:
            messagebox.showerror("无法打开", f"读取文件失败：\n{exc}")
            return
        path = path.resolve()
        self.file_path = path
        self.text = content.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        self.page_index = 0
        saved_anchor = int(self.positions.get(str(path), 0))
        self.current_anchor = max(0, min(saved_anchor, len(self.text)))
        self.file_label.config(text=path.name)
        # Keep the taskbar title neutral; the filename is only shown inside the app.
        self.root.title(APP_NAME)
        self.settings["last_dir"] = str(path.parent)
        path_string = str(path)
        self.recent_files = [item for item in self.recent_files if item != path_string]
        self.recent_files.insert(0, path_string)
        self.recent_files = self.recent_files[:10]
        self.refresh_shelf_menu()
        self.page_label.config(text="正在分页…")
        self.root.config(cursor="watch")
        self.root.update_idletasks()
        self.repaginate(self.current_anchor)
        self.root.config(cursor="")

    def refresh_shelf_menu(self) -> None:
        self.shelf_menu.delete(0, "end")
        existing = [path for path in self.recent_files if Path(path).is_file()]
        if not existing:
            self.shelf_menu.add_command(label="暂无阅读记录", state="disabled")
            return
        for index, filename in enumerate(existing, start=1):
            path = Path(filename)
            self.shelf_menu.add_command(
                label=f"{index}. {path.name}",
                command=lambda selected=path: self.load_file(selected),
            )

    def wrap_lines(self, width: int) -> list[tuple[str, int]]:
        """Wrap text in one linear pass.

        Tk font measurement crosses the Python/Tcl boundary and is relatively
        expensive. Measuring whole substrings repeatedly made a normal novel
        take tens of seconds. Character widths are stable for the current font,
        so cache each distinct character and then only do cheap integer sums.
        """
        lines: list[tuple[str, int]] = []
        pos = 0
        source_lines = self.text.split("\n")
        for source_index, raw in enumerate(source_lines):
            if not raw:
                lines.append(("", pos))
            else:
                offset = 0
                while offset < len(raw):
                    start = offset
                    used_width = 0
                    last_break = -1
                    while offset < len(raw):
                        character = raw[offset]
                        char_width = self.char_width_cache.get(character)
                        if char_width is None:
                            char_width = self.body_font.measure(character)
                            self.char_width_cache[character] = char_width
                        if used_width + char_width > width and offset > start:
                            break
                        used_width += char_width
                        offset += 1
                        if character in (" ", "\u3000"):
                            last_break = offset
                        # Always consume at least one character, even in a very
                        # narrow window where that character is wider than it.
                        if used_width > width:
                            break

                    end = offset
                    if offset < len(raw) and last_break > start:
                        consumed = end - start
                        if last_break - start >= max(1, consumed // 2):
                            end = last_break
                            offset = last_break
                    lines.append((raw[start:end].rstrip(), pos + start))
                    while offset < len(raw) and raw[offset] == " ":
                        offset += 1
            pos += len(raw)
            if source_index < len(source_lines) - 1:
                pos += 1
        return lines

    def repaginate(self, anchor: int | None = None) -> None:
        if not self.text:
            return
        self.root.update_idletasks()
        width = max(80, self.body.winfo_width() - 52)
        height = max(40, self.body.winfo_height() - 40)
        # Tk labels already use the font's line spacing. Adding extra pixels
        # here reserved several unused rows at the bottom of every page.
        line_height = max(1, self.body_font.metrics("linespace"))
        lines_per_page = max(1, height // line_height)
        wrapped = self.wrap_lines(width)
        pages: list[str] = []
        starts: list[int] = []
        for index in range(0, len(wrapped), lines_per_page):
            chunk = wrapped[index : index + lines_per_page]
            starts.append(chunk[0][1])
            pages.append("\n".join(line[0] for line in chunk))
        self.pages = pages or [""]
        self.page_starts = starts or [0]
        target = self.current_anchor if anchor is None else anchor
        self.page_index = max(0, bisect.bisect_right(self.page_starts, target) - 1)
        self.show_page()

    def show_page(self) -> None:
        if not self.pages:
            self.page_label.config(text="0 / 0")
            return
        self.page_index = max(0, min(self.page_index, len(self.pages) - 1))
        self.current_anchor = self.page_starts[self.page_index]
        self.body.config(text=self.pages[self.page_index])
        self.page_label.config(text=f"{self.page_index + 1} / {len(self.pages)}")
        self.jump_var.set(str(self.page_index + 1))
        if self.file_path:
            self.positions[str(self.file_path)] = self.current_anchor
            self.schedule_save()

    def jump_to_page(self) -> None:
        if not self.pages:
            return
        try:
            requested = int(self.jump_var.get().strip())
        except ValueError:
            self.jump_var.set(str(self.page_index + 1))
            return
        self.page_index = max(0, min(requested - 1, len(self.pages) - 1))
        self.show_page()
        self.body.focus_set()

    def next_page(self) -> None:
        if self.page_index + 1 < len(self.pages):
            self.page_index += 1
            self.show_page()

    def previous_page(self) -> None:
        if self.page_index > 0:
            self.page_index -= 1
            self.show_page()

    def mouse_wheel(self, event: tk.Event) -> str:
        if event.delta < 0:
            self.next_page()
        elif event.delta > 0:
            self.previous_page()
        return "break"

    def on_resize(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        if self.window_ready and event.width >= 360 and event.height >= 260:
            self.capture_current_geometry()
        if not self.text:
            return
        if self.resize_job:
            self.root.after_cancel(self.resize_job)
        self.resize_job = self.root.after(220, self.repaginate)

    def change_font(self, amount: int) -> None:
        self.font_size = max(9, min(32, self.font_size + amount))
        self.body_font.configure(size=self.font_size)
        self.char_width_cache.clear()
        self.repaginate()

    def toggle_toolbar(self) -> None:
        self.toolbar_visible = not self.toolbar_visible
        if self.toolbar_visible:
            self.toolbar.pack(fill="x", before=self.reader)
            self.footer.pack(fill="x")
        else:
            self.toolbar.pack_forget()
            self.footer.pack_forget()
        self.root.after(20, self.repaginate)

    def toggle_stealth(self) -> None:
        self.stealth = not self.stealth
        self.apply_opacity()

    def change_opacity(self, amount: float) -> None:
        value = round(max(0.18, min(1.0, self.opacity.get() + amount)), 2)
        self.opacity.set(value)
        if not self.stealth:
            self.stealth = True
        self.apply_opacity()
        self.tip_label.config(text=f"当前淡化透明度 {int(value * 100)}%   Ctrl+↑ / ↓ 调整")

    def apply_opacity(self) -> None:
        alpha = self.opacity.get() if self.stealth else 1.0
        alpha = max(0.18, min(1.0, alpha))
        self.root.attributes("-alpha", alpha)
        self.stealth_button.config(
            text="恢复颜色" if self.stealth else f"淡化 {int(self.opacity.get() * 100)}%"
        )

    def toggle_topmost(self) -> None:
        self.topmost.set(not self.topmost.get())
        self.apply_topmost()

    def apply_topmost(self) -> None:
        self.root.attributes("-topmost", bool(self.topmost.get()))

    def panic_minimize(self) -> None:
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.ShowWindow(
                    wintypes.HWND(self.window_handle()), 6
                )  # SW_MINIMIZE
                return
            except (AttributeError, OSError, tk.TclError):
                pass
        self.root.iconify()

    def toggle_window_visibility(self) -> None:
        if self.window_is_minimized():
            self.restore_window()
        else:
            self.panic_minimize()

    def restore_window(self) -> None:
        if sys.platform == "win32":
            try:
                hwnd = wintypes.HWND(self.window_handle())
                user32 = ctypes.windll.user32
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                user32.BringWindowToTop(hwnd)
                user32.SetForegroundWindow(hwnd)
                self.root.lift()
                self.root.focus_force()
                return
            except (AttributeError, OSError, tk.TclError):
                pass
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def window_handle(self) -> int:
        self.root.update_idletasks()
        window_id = self.root.winfo_id()
        if sys.platform != "win32":
            return window_id
        get_parent = ctypes.windll.user32.GetParent
        get_parent.restype = wintypes.HWND
        return int(get_parent(wintypes.HWND(window_id)) or window_id)

    def configure_windows_window(self) -> None:
        """Keep the borderless window represented on the Windows taskbar."""
        if sys.platform != "win32":
            return
        try:
            desired_geometry = self.startup_geometry
            hwnd = self.window_handle()
            user32 = ctypes.windll.user32
            ex_style = user32.GetWindowLongW(wintypes.HWND(hwnd), -20)
            ex_style = (ex_style | 0x00040000) & ~0x00000080  # APPWINDOW, not TOOLWINDOW
            user32.SetWindowLongW(wintypes.HWND(hwnd), -20, ex_style)
            user32.SetWindowTextW(wintypes.HWND(hwnd), APP_NAME)
            self.apply_windows_icons(hwnd)
            refresh_flags = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020
            user32.SetWindowPos(wintypes.HWND(hwnd), None, 0, 0, 0, 0, refresh_flags)
            # A hide/show cycle makes Explorer create the taskbar button now,
            # rather than waiting until the user first activates the window.
            user32.ShowWindow(wintypes.HWND(hwnd), 0)  # SW_HIDE
            user32.ShowWindow(wintypes.HWND(hwnd), 4)  # SW_SHOWNOACTIVATE
            self.apply_window_geometry(desired_geometry, hwnd)
            self.root.after(120, lambda: self.finish_startup_position(desired_geometry))
        except (AttributeError, OSError, tk.TclError):
            self.root.after(0, lambda: self.finish_startup_position(self.startup_geometry))

    def apply_window_geometry(self, geometry: str, hwnd: int | None = None) -> None:
        self.root.geometry(geometry)
        if sys.platform != "win32":
            return
        match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geometry)
        if not match:
            return
        width, height, x, y = map(int, match.groups())
        target = hwnd or self.window_handle()
        flags = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
        ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(target), None, x, y, width, height, flags
        )

    def finish_startup_position(self, geometry: str) -> None:
        try:
            self.apply_window_geometry(geometry)
            self.root.update_idletasks()
            self.last_normal_geometry = geometry
            self.window_ready = True
            self.schedule_save()
        except tk.TclError:
            pass

    def apply_windows_icons(self, hwnd: int) -> None:
        if not self.icon_path.is_file():
            return
        user32 = ctypes.windll.user32
        load_image = user32.LoadImageW
        load_image.restype = wintypes.HANDLE
        flags = 0x0010  # LR_LOADFROMFILE
        big_icon = load_image(None, str(self.icon_path), 1, 32, 32, flags)
        small_icon = load_image(None, str(self.icon_path), 1, 16, 16, flags)
        if big_icon:
            user32.SendMessageW(wintypes.HWND(hwnd), 0x0080, 1, big_icon)
            self.icon_handles.append(int(big_icon))
        if small_icon:
            user32.SendMessageW(wintypes.HWND(hwnd), 0x0080, 0, small_icon)
            self.icon_handles.append(int(small_icon))

    def start_window_drag(self, event: tk.Event) -> None:
        self.drag_offset = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def drag_window(self, event: tk.Event) -> None:
        x = event.x_root - self.drag_offset[0]
        y = event.y_root - self.drag_offset[1]
        width = self.root.winfo_width()
        height = self.root.winfo_height()
        geometry = f"{width}x{height}{x:+d}{y:+d}"
        self.root.geometry(geometry)
        self.last_normal_geometry = geometry
        self.user_geometry_changed = True

    def finish_window_drag(self, _event: tk.Event) -> None:
        self.capture_current_geometry()
        self.schedule_save()

    def edge_at_pointer(self, event: tk.Event) -> str:
        edge = 6
        x = event.x_root - self.root.winfo_rootx()
        y = event.y_root - self.root.winfo_rooty()
        width = self.root.winfo_width()
        height = self.root.winfo_height()
        horizontal = "w" if x <= edge else "e" if x >= width - edge else ""
        vertical = "n" if y <= edge else "s" if y >= height - edge else ""
        return vertical + horizontal

    def update_resize_cursor(self, event: tk.Event) -> None:
        if self.resize_mode:
            return
        mode = self.edge_at_pointer(event)
        cursors = {
            "n": "sb_v_double_arrow",
            "s": "sb_v_double_arrow",
            "e": "sb_h_double_arrow",
            "w": "sb_h_double_arrow",
            "ne": "size_ne_sw",
            "sw": "size_ne_sw",
            "nw": "size_nw_se",
            "se": "size_nw_se",
        }
        self.root.config(cursor=cursors.get(mode, ""))

    def start_edge_resize(self, event: tk.Event) -> None:
        mode = self.edge_at_pointer(event)
        if not mode:
            return
        self.resize_mode = mode
        self.pointer_start = (event.x_root, event.y_root)
        self.geometry_start = (
            self.root.winfo_x(),
            self.root.winfo_y(),
            self.root.winfo_width(),
            self.root.winfo_height(),
        )

    def resize_window(self, event: tk.Event) -> None:
        if not self.resize_mode:
            return
        start_x, start_y, start_width, start_height = self.geometry_start
        dx = event.x_root - self.pointer_start[0]
        dy = event.y_root - self.pointer_start[1]
        x, y, width, height = start_x, start_y, start_width, start_height
        if "e" in self.resize_mode:
            width = max(360, start_width + dx)
        if "s" in self.resize_mode:
            height = max(260, start_height + dy)
        if "w" in self.resize_mode:
            width = max(360, start_width - dx)
            x = start_x + start_width - width
        if "n" in self.resize_mode:
            height = max(260, start_height - dy)
            y = start_y + start_height - height
        geometry = f"{width}x{height}{x:+d}{y:+d}"
        self.root.geometry(geometry)
        self.last_normal_geometry = geometry
        self.user_geometry_changed = True

    def stop_edge_resize(self, _event: tk.Event) -> None:
        self.resize_mode = ""
        self.capture_current_geometry()
        self.schedule_save()

    def poll_hotkey(self) -> None:
        if sys.platform == "win32":
            current_states = self.read_global_actions()
            for action, is_pressed in current_states.items():
                was_pressed = self.global_action_states.get(action, False)
                if is_pressed and not was_pressed:
                    if action == "close":
                        self.close()
                        return
                    self.perform_global_action(action)
            self.global_action_states = current_states
        self.root.after(80, self.poll_hotkey)

    def read_global_actions(self) -> dict[str, bool]:
        plain = lambda key: self.global_combo_pressed(key)
        control = lambda key: self.global_combo_pressed(key, control=True)
        return {
            "minimize": plain(VK_F),
            "close": self.global_combo_pressed(VK_OEM_5, shift=True),
            "previous": plain(VK_Z) or plain(VK_PRIOR),
            "next": plain(VK_C) or plain(VK_NEXT),
            "stealth": plain(VK_A),
            "topmost": plain(VK_S),
            "toolbar": plain(VK_D),
            "open": control(VK_O),
            "font_up": (
                control(VK_ADD)
                or control(VK_OEM_PLUS)
                or self.global_combo_pressed(VK_OEM_PLUS, control=True, shift=True)
            ),
            "font_down": control(VK_SUBTRACT) or control(VK_OEM_MINUS),
            "opacity_up": control(VK_UP),
            "opacity_down": control(VK_DOWN),
        }

    def perform_global_action(self, action: str) -> None:
        if action in ("previous", "next") and self.window_is_minimized():
            return
        actions = {
            "minimize": self.toggle_window_visibility,
            "previous": self.previous_page,
            "next": self.next_page,
            "stealth": self.toggle_stealth,
            "topmost": self.toggle_topmost,
            "toolbar": self.toggle_toolbar,
            "open": self.open_file,
            "font_up": lambda: self.change_font(1),
            "font_down": lambda: self.change_font(-1),
            "opacity_up": lambda: self.change_opacity(0.05),
            "opacity_down": lambda: self.change_opacity(-0.05),
        }
        actions[action]()

    def global_combo_pressed(
        self,
        virtual_key: int,
        *,
        control: bool = False,
        shift: bool = False,
        alt: bool = False,
    ) -> bool:
        if sys.platform != "win32":
            return False
        user32 = ctypes.windll.user32
        key_down = bool(user32.GetAsyncKeyState(virtual_key) & 0x8000)
        if not key_down:
            return False
        modifiers = {
            "control": bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000),
            "shift": bool(user32.GetAsyncKeyState(VK_SHIFT) & 0x8000),
            "alt": bool(user32.GetAsyncKeyState(VK_MENU) & 0x8000),
        }
        return modifiers == {"control": control, "shift": shift, "alt": alt}

    def window_is_minimized(self) -> bool:
        if sys.platform != "win32":
            return self.root.state() == "iconic"
        try:
            return bool(ctypes.windll.user32.IsIconic(wintypes.HWND(self.window_handle())))
        except (AttributeError, OSError, tk.TclError):
            return self.root.state() == "iconic"

    def default_bottom_right_geometry(self) -> str:
        left, top, right, bottom = 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if sys.platform == "win32":
            try:
                work_area = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(
                    0x0030, 0, ctypes.byref(work_area), 0
                ):
                    left, top, right, bottom = (
                        work_area.left,
                        work_area.top,
                        work_area.right,
                        work_area.bottom,
                    )
            except (AttributeError, OSError):
                pass
        margin = 20
        available_width = max(360, right - left - margin * 2)
        available_height = max(260, bottom - top - margin * 2)
        width = min(620, available_width)
        height = min(760, available_height)
        x = right - width - margin
        y = bottom - height - margin
        return f"{width}x{height}{x:+d}{y:+d}"

    def geometry_is_visible(self, geometry: str) -> bool:
        match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geometry)
        if not match:
            return False
        width, height, x, y = map(int, match.groups())
        if width < 360 or height < 260:
            return False
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            virtual_left = user32.GetSystemMetrics(76)
            virtual_top = user32.GetSystemMetrics(77)
            virtual_right = virtual_left + user32.GetSystemMetrics(78)
            virtual_bottom = virtual_top + user32.GetSystemMetrics(79)
        else:
            virtual_left, virtual_top = 0, 0
            virtual_right = self.root.winfo_screenwidth()
            virtual_bottom = self.root.winfo_screenheight()
        visible_x = min(x + width, virtual_right) - max(x, virtual_left)
        visible_y = min(y + height, virtual_bottom) - max(y, virtual_top)
        return visible_x >= 80 and visible_y >= 60

    def load_settings(self) -> dict:
        try:
            return json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return {}

    def schedule_save(self) -> None:
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(500, self.save_settings)

    def capture_current_geometry(self) -> None:
        try:
            # Avoid querying the HWND here: this method also runs inside a Tk
            # Configure event, where update_idletasks would cause re-entrancy.
            if not self.window_ready or self.root.state() == "iconic":
                return
            geometry = self.root.geometry()
            match = re.fullmatch(r"(\d+)x(\d+)([+-]\d+)([+-]\d+)", geometry)
            if match:
                width, _height, x, y = map(int, match.groups())
                startup_reset = width == 360 and x == 0 and y == 0
                if startup_reset and not self.user_geometry_changed:
                    return
            if self.geometry_is_visible(geometry):
                self.last_normal_geometry = geometry
        except tk.TclError:
            pass

    def save_settings(self) -> None:
        self.save_job = None
        self.capture_current_geometry()
        data = {
            "geometry": self.last_normal_geometry,
            "geometry_version": 3,
            "topmost": bool(self.topmost.get()),
            "stealth": self.stealth,
            "opacity": self.opacity.get(),
            "font_size": self.font_size,
            "last_dir": self.settings.get("last_dir", ""),
            "positions": self.positions,
            "recent_files": self.recent_files,
        }
        try:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            self.settings_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    def close(self) -> None:
        if self.save_job:
            self.root.after_cancel(self.save_job)
        self.save_settings()
        self.root.destroy()
        if sys.platform == "win32":
            for icon_handle in self.icon_handles:
                ctypes.windll.user32.DestroyIcon(wintypes.HICON(icon_handle))
        self.icon_handles.clear()


def main() -> None:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "LocalTools.IntelligentDocumentAssistant"
            )
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    QuietReader(root)
    root.mainloop()


if __name__ == "__main__":
    main()
