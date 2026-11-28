# -*- coding: utf-8 -*-
"""
PyCode — компактный редактор кода Python для Windows.

Без внешних зависимостей: только стандартная библиотека Python + tkinter.
Запуск: python editor.py  (или двойной клик по run.bat)
"""

from __future__ import annotations

import builtins
import io
import json
import keyword
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tokenize
import traceback
from pathlib import Path

import tkinter as tk
from tkinter import colorchooser, filedialog, font as tkfont, messagebox, ttk

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageTk
except ImportError:
    Image = ImageDraw = ImageFilter = ImageTk = None

APP_NAME = "PyCode"
VERSION = "1.0"

CONFIG_PATH = Path(os.environ.get("APPDATA", str(Path.home()))) / "PyCode" / "settings.json"
BACKGROUND_DIR = Path(__file__).with_name("backgrounds")
BACKGROUND_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")

# Магический цвет: окна с этим фоном становятся прозрачными (Windows color key).
# Картинка рисуется ПОД текстом, а не поверх него.
MAGIC_BG = "#FF00FF"  # запасной ключ, если картинки нет


def set_colorkey(widget, enabled: bool, key_hex: str | None = None) -> bool:
    """Сделать фон tk-виджета прозрачным (только Windows)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        hwnd = widget.winfo_id()
        if not hwnd:
            return False
        user32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        LWA_COLORKEY = 0x00000001
        LWA_ALPHA = 0x00000002
        style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enabled:
            key_hex = key_hex or MAGIC_BG
            r, g, b = (int(key_hex[i:i + 2], 16) for i in (1, 3, 5))
            key = (b << 16) | (g << 8) | r  # COLORREF: 0x00BBGGRR
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED)
            user32.SetLayeredWindowAttributes(hwnd, key, 0, LWA_COLORKEY)
        else:
            user32.SetLayeredWindowAttributes(hwnd, 0, 255, LWA_ALPHA)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style & ~WS_EX_LAYERED)
        return True
    except Exception:
        return False

FILE_TYPES = [
    ("Python файлы", "*.py *.pyw *.pyi"),
    ("Текстовые файлы", "*.txt *.md *.json *.toml *.ini *.csv"),
    ("Все файлы", "*.*"),
]

BUILTIN_THEMES = {
    "minimal": {
        "title": "Минимал (розовый)",
        "bg": "#fff7fb",
        "fg": "#d63384",
        "gutter_bg": "#ffeef6",
        "gutter_fg": "#d63384",
        "gutter_cur_fg": "#ad1457",
        "sel_bg": "#f8bbd0",
        "sel_fg": "#880e4f",
        "line_bg": "#fff0f6",
        "found_bg": "#f48fb1",
        "btn_bg": "#f8bbd0",
        "btn_active": "#f48fb1",
        "field": "#ffffff",
        "kw": "#ad1457",
        "builtin": "#c2185b",
        "str": "#d81b60",
        "comment": "#f06292",
        "num": "#e91e63",
        "op": "#d63384",
        "defname": "#ad1457",
        "deco": "#c2185b",
        "err": "#c2185b",
        "info": "#ad1457",
        "dim": "#f06292",
    },
    "dark": {
        "title": "Тёмная",
        "bg": "#1e1e1e",
        "fg": "#d4d4d4",
        "gutter_bg": "#252526",
        "gutter_fg": "#858585",
        "gutter_cur_fg": "#ffffff",
        "sel_bg": "#264f78",
        "sel_fg": "#ffffff",
        "line_bg": "#2a2d2e",
        "found_bg": "#6a4b00",
        "btn_bg": "#333333",
        "btn_active": "#454545",
        "field": "#2b2b2b",
        "kw": "#c586c0",
        "builtin": "#4ec9b0",
        "str": "#ce9178",
        "comment": "#6a9955",
        "num": "#b5cea8",
        "op": "#d4d4d4",
        "defname": "#dcdcaa",
        "deco": "#dcdcaa",
        "err": "#f48771",
        "info": "#808080",
        "dim": "#9d9d9d",
    },
    "light": {
        "title": "Светлая",
        "bg": "#ffffff",
        "fg": "#202020",
        "gutter_bg": "#f0f0f0",
        "gutter_fg": "#808080",
        "gutter_cur_fg": "#202020",
        "sel_bg": "#add6ff",
        "sel_fg": "#000000",
        "line_bg": "#f5f5f5",
        "found_bg": "#ffe082",
        "btn_bg": "#e8e8e8",
        "btn_active": "#d8d8d8",
        "field": "#ffffff",
        "kw": "#af00db",
        "builtin": "#0070c1",
        "str": "#a31515",
        "comment": "#008000",
        "num": "#098658",
        "op": "#202020",
        "defname": "#795e26",
        "deco": "#795e26",
        "err": "#c00000",
        "info": "#707070",
        "dim": "#606060",
    },
}

THEME_DIR = Path(__file__).with_name("themes")
THEME_KEYS = (
    "bg", "fg", "gutter_bg", "gutter_fg", "gutter_cur_fg", "sel_bg", "sel_fg",
    "line_bg", "found_bg", "btn_bg", "btn_active", "field", "kw", "builtin",
    "str", "comment", "num", "op", "defname", "deco", "err", "info", "dim",
)


def load_themes() -> dict:
    """Все темы из папки themes/*.json автоматически попадают в настройки."""
    result = {name: dict(palette) for name, palette in BUILTIN_THEMES.items()}
    try:
        THEME_DIR.mkdir(exist_ok=True)
        for path in sorted(THEME_DIR.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            palette = {key: data[key] for key in THEME_KEYS if key in data}
            if not all(key in palette for key in THEME_KEYS):
                continue
            name = str(data.get("name", path.stem))
            palette["title"] = str(data.get("title", path.stem))
            result[name] = palette
    except OSError:
        pass
    return result


def theme_title(name: str) -> str:
    return str(THEMES.get(name, {}).get("title", name))


THEMES = load_themes()


def reload_themes() -> dict:
    """Перечитать папку тем (новые JSON появляются без перезапуска)."""
    global THEMES
    THEMES = load_themes()
    return THEMES


def luminance(color) -> float:
    """Яркость цвета: '#RRGGBB' или кортеж RGB."""
    try:
        if isinstance(color, str):
            r, g, b = (int(str(color)[i:i + 2], 16) for i in (1, 3, 5))
        else:
            r, g, b = color[:3]
        return (r * 299 + g * 587 + b * 114) / 1000
    except (ValueError, IndexError, TypeError):
        return 128.0


def contrast_color(color: str) -> str:
    """Чёрный или белый текст для заданного фона."""
    try:
        r, g, b = (int(str(color)[i:i + 2], 16) for i in (1, 3, 5))
        return "#000000" if (r * 299 + g * 587 + b * 114) / 1000 > 150 else "#ffffff"
    except (ValueError, IndexError, TypeError):
        return "#000000"


def cover_image(source, size: tuple[int, int]):
    """Вписать картинку в размер без искажений (cover) и обрезать края."""
    width, height = size
    sw, sh = source.size
    if sw < 1 or sh < 1 or width < 1 or height < 1:
        return source
    scale = max(width / sw, height / sh)
    new_size = (max(1, int(round(sw * scale))), max(1, int(round(sh * scale))))
    resampling = getattr(Image, "Resampling", Image).LANCZOS
    resized = source if new_size == (sw, sh) else source.resize(new_size, resampling)
    left = (new_size[0] - width) // 2
    top = (new_size[1] - height) // 2
    return resized.crop((left, top, left + width, top + height))

SYNTAX_TAGS = ("kw", "builtin", "str", "comment", "num", "op", "defname", "deco")
BUILTINS = set(dir(builtins)) | {"self", "cls"}
FSTRING_TYPES = {
    getattr(tokenize, "FSTRING_START", -100),
    getattr(tokenize, "FSTRING_MIDDLE", -101),
    getattr(tokenize, "FSTRING_END", -102),
}


def load_settings() -> dict:
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data: dict) -> None:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        CONFIG_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def token_tag(tok, prev_name):
    """Подсветка по токенам стандартного модуля tokenize."""
    t = tok.type
    s = tok.string
    if t == tokenize.COMMENT:
        return "comment"
    if t == tokenize.STRING or t in FSTRING_TYPES:
        return "str"
    if t == tokenize.NUMBER:
        return "num"
    if t == tokenize.NAME:
        if keyword.iskeyword(s) or s in ("True", "False", "None", "match", "case"):
            return "kw"
        if s in BUILTINS:
            return "builtin"
        if prev_name in ("def", "class"):
            return "defname"
        return None
    if t == tokenize.OP:
        if s == "@":
            return "deco"
        if s in "+-*/%=<>!&|^~:@":
            return "op"
    return None


class EditorTab:
    """Одна вкладка: текстовый редактор с нумерацией строк и подсветкой."""

    def __init__(self, app: "PyCodeApp", notebook, path: Path | None = None, content: str = ""):
        self.app = app
        self.path = path
        self.saved_text = content
        self.dirty = False
        self._line_count = 0

        self.frame = tk.Frame(notebook)
        self.frame.columnconfigure(1, weight=1)
        self.frame.rowconfigure(0, weight=1)

        self.gutter = tk.Text(
            self.frame,
            width=5,
            font=app.code_font,
            wrap="none",
            state="disabled",
            takefocus=0,
            relief="flat",
            borderwidth=0,
            padx=6,
            pady=4,
            cursor="",
        )
        self.text = tk.Text(
            self.frame,
            wrap="none",
            undo=True,
            maxundo=-1,
            font=app.code_font,
            relief="flat",
            borderwidth=0,
            padx=6,
            pady=4,
        )
        self.scroll = ttk.Scrollbar(self.frame, orient="vertical", command=self._scroll)

        self.gutter.grid(row=0, column=0, sticky="ns")
        self.text.grid(row=0, column=1, sticky="nsew")
        self.scroll.grid(row=0, column=2, sticky="ns")

        self.text.configure(yscrollcommand=self._yscroll)
        self.gutter.bind("<MouseWheel>", self._gutter_wheel)

        self.text.bind("<KeyRelease>", self._on_change)
        self.text.bind("<ButtonRelease-1>", self._on_change)
        self.text.bind("<<Paste>>", lambda e: self.app.root.after(10, self._on_change))
        self.text.bind("<Return>", self._on_return)
        self.text.bind("<Tab>", self._on_tab)
        self.text.bind("<Shift-Tab>", lambda e: self._indent_selection(dedent=True))
        self.text.bind("<BackSpace>", self._on_backspace)

        pairs = {
            "parenleft": ("(", ")"),
            "bracketleft": ("[", "]"),
            "braceleft": ("{", "}"),
        }
        closers = {")": "parenright", "]": "bracketright", "}": "braceright"}
        for sym, (op, cl) in pairs.items():
            self.text.bind(f"<KeyPress-{sym}>", lambda e, c=op: self._on_open_char(e, c))
            self.text.bind(f"<KeyPress-{closers[cl]}>", lambda e, c=cl: self._on_close_char(e, c))
        self.text.bind("<KeyPress-apostrophe>", lambda e: self._on_quote(e, "'"))
        self.text.bind("<KeyPress-quotedbl>", lambda e: self._on_quote(e, '"'))

        if content:
            self.text.insert("1.0", content)
        # По умолчанию код можно редактировать; блокировка включается в настройках.
        self.text.configure(state="disabled" if app.read_only else "normal")

    # ------------------------------------------------------------------ прокрутка
    def _scroll(self, *args):
        self.text.yview(*args)
        self.gutter.yview(*args)

    def _yscroll(self, first, last):
        self.scroll.set(first, last)
        self.gutter.yview_moveto(float(first))

    def _gutter_wheel(self, event):
        step = -1 if event.delta > 0 else 1
        self.text.yview_scroll(step * max(1, abs(event.delta) // 120), "units")
        return "break"

    # ------------------------------------------------------------------ события
    def _on_change(self, event=None):
        self.app.schedule_refresh(self)

    def _on_return(self, event):
        if self.text.tag_ranges("sel"):
            self.text.delete("sel.first", "sel.last")
        line = self.text.get("insert linestart", "insert lineend")
        indent = re.match(r"[ \t]*", line).group(0)
        if line.rstrip().endswith(":"):
            indent += "    "
        self.text.insert("insert", "\n" + indent)
        self.text.see("insert")
        self._on_change()
        return "break"

    def _on_tab(self, event):
        self._indent_selection(dedent=False)
        return "break"

    def _indent_selection(self, dedent: bool):
        sel = self.text.tag_ranges("sel")
        if not sel:
            if dedent:
                start = self.text.index("insert linestart")
                prefix = self.text.get(start, "insert")
                n = len(prefix) - len(prefix.lstrip(" "))
                if n:
                    self.text.delete(start, f"{start}+{min(n, 4)}c")
            else:
                self.text.insert("insert", "    ")
            self._on_change()
            return "break"

        first = int(str(sel[0]).split(".")[0])
        last = int(str(sel[1]).split(".")[0])
        if str(sel[1]).endswith(".0"):
            last -= 1
        for row in range(first, last + 1):
            a = f"{row}.0"
            line = self.text.get(a, f"{row}.end")
            if dedent:
                if line.startswith("    "):
                    self.text.delete(a, f"{a}+4c")
                elif line.startswith("\t"):
                    self.text.delete(a, f"{a}+1c")
            else:
                self.text.insert(a, "    ")
        self._on_change()
        return "break"

    def _on_backspace(self, event):
        if self.text.tag_ranges("sel"):
            return None
        try:
            i = self.text.index("insert")
            before = self.text.get(f"{i}-1c", i)
            after = self.text.get(i, f"{i}+1c")
        except tk.TclError:
            return None
        if before + after in ("()", "[]", "{}", "''", '""'):
            self.text.delete(f"{i}-1c", f"{i}+1c")
            self._on_change()
            return "break"
        return None

    def _on_open_char(self, event, ch: str):
        if self.text.tag_ranges("sel"):
            return None
        pair = {"(": ")", "[": "]", "{": "}"}[ch]
        self.text.insert("insert", ch + pair)
        self.text.mark_set("insert", "insert-1c")
        self._on_change()
        return "break"

    def _on_close_char(self, event, ch: str):
        if self.text.tag_ranges("sel"):
            return None
        i = self.text.index("insert")
        if self.text.get(i, f"{i}+1c") == ch:
            self.text.mark_set("insert", f"{i}+1c")
            return "break"
        return None

    def _on_quote(self, event, ch: str):
        if self.text.tag_ranges("sel"):
            return None
        i = self.text.index("insert")
        nxt = self.text.get(i, f"{i}+1c")
        if nxt == ch:
            self.text.mark_set("insert", f"{i}+1c")
            return "break"
        row, col = (int(v) for v in i.split("."))
        prev = self.text.get(f"{i}-1c", i) if col > 0 else ""
        if nxt in ("", " ", "\t", ")", "]", "}", ",", ";", ":") and prev != "\\":
            self.text.insert("insert", ch + ch)
            self.text.mark_set("insert", "insert-1c")
            self._on_change()
            return "break"
        return None

    # ------------------------------------------------------------------ отображение
    def update_line_numbers(self, force: bool = False):
        count = int(self.text.index("end-1c").split(".")[0])
        if count == self._line_count and not force:
            return
        self._line_count = count
        self.gutter.config(width=max(4, len(str(count)) + 2))
        self.gutter.config(state="normal")
        self.gutter.delete("1.0", "end")
        self.gutter.insert("1.0", "\n".join(str(i) for i in range(1, count + 1)))
        self.gutter.config(state="disabled")

    def highlight(self):
        text = self.text
        for tag in SYNTAX_TAGS:
            text.tag_remove(tag, "1.0", "end")
        code = text.get("1.0", "end-1c")
        if not code:
            return
        prev_name = None
        try:
            for tok in tokenize.generate_tokens(io.StringIO(code).readline):
                tag = token_tag(tok, prev_name)
                if tag:
                    text.tag_add(
                        tag,
                        f"{tok.start[0]}.{tok.start[1]}",
                        f"{tok.end[0]}.{tok.end[1]}",
                    )
                if tok.type == tokenize.NAME:
                    prev_name = tok.string
                elif tok.type in (
                    tokenize.NL,
                    tokenize.NEWLINE,
                    tokenize.INDENT,
                    tokenize.DEDENT,
                    tokenize.ENCODING,
                ):
                    pass
                else:
                    prev_name = None
        except (tokenize.TokenError, IndentationError, SyntaxError, ValueError):
            # Незавершённый код (например, незакрытая строка) — подсвечиваем то, что есть.
            pass

    def update_current_line(self):
        self.text.tag_remove("curline", "1.0", "end")
        self.text.tag_add("curline", "insert linestart", "insert lineend")
        row = int(self.text.index("insert").split(".")[0])
        self.gutter.config(state="normal")
        self.gutter.tag_remove("guttercur", "1.0", "end")
        self.gutter.tag_add("guttercur", f"{row}.0", f"{row}.end")
        self.gutter.config(state="disabled")

    def update_dirty(self):
        dirty = self.text.get("1.0", "end-1c") != self.saved_text
        if dirty != self.dirty:
            self.dirty = dirty
            self.app.update_titles()

    def refresh(self, force: bool = False):
        self.update_line_numbers(force)
        self.highlight()
        self.update_current_line()
        self.update_dirty()
        self.app.update_status()

    def mark_saved(self, code: str):
        self.saved_text = code
        self.dirty = False
        self.app.update_titles()

    def apply_theme(self, theme: dict):
        self.frame.configure(bg=theme["bg"])
        text_bg = self.app.key_color if (self.app.bg_path or self.app.glass_enabled) else theme["bg"]
        sel_bg = self.app.settings.get("selection_color") or theme["sel_bg"]
        sel_fg = self.app.settings.get("selection_fg") or theme["sel_fg"]
        for widget in (self.text, self.gutter):
            widget.configure(
                bg=theme["gutter_bg"] if widget is self.gutter else text_bg,
                fg=theme["gutter_fg"] if widget is self.gutter else theme["fg"],
                insertbackground=theme["fg"],
                selectbackground=sel_bg,
                selectforeground=sel_fg,
            )
        for tag in SYNTAX_TAGS:
            self.text.tag_configure(tag, foreground=theme[tag])
        # Подсветка текущей строки совпадает с фоном виджета: иначе на
        # прозрачном тексте она выглядит как белая обводка вокруг букв.
        plain_bg = self.app.key_color if (self.app.bg_path or self.app.glass_enabled) else theme["bg"]
        self.text.tag_configure("curline", background=plain_bg)
        self.text.tag_lower("curline")
        self.text.tag_configure("found", background=theme["found_bg"])
        self.gutter.tag_configure("guttercur", foreground=theme["gutter_cur_fg"])


class PyCodeApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.settings = load_settings()
        self.theme_name = self.settings.get("theme", "apple")
        if self.theme_name not in THEMES:
            self.theme_name = "apple"
        self.settings["theme"] = self.theme_name
        self.settings.setdefault("glass", False)
        self.settings.setdefault("background", None)
        self.read_only = bool(self.settings.get("read_only", False))
        self.settings["read_only"] = self.read_only

        saved_bg = self.settings.get("background")
        if saved_bg:
            candidate = Path(saved_bg)
            if not candidate.is_absolute():
                candidate = BACKGROUND_DIR / saved_bg
            if not candidate.exists():
                self.settings["background"] = None
        save_settings(self.settings)
        self.theme = THEMES[self.theme_name]

        families = set(tkfont.families())
        # Шрифты в стиле Apple: SF Pro Text для интерфейса. Для кода по
        # умолчанию Cascadia Code — моноширинный с максимально близким к
        # SF Mono видом. Выбор шрифта можно поменять в настройках.
        ui_family = next((f for f in ("SF Pro Text", "Segoe UI") if f in families), "TkDefaultFont")
        code_default = next((f for f in ("Cascadia Code", "SF Mono", "Menlo",
                                         "Cascadia Mono", "Consolas") if f in families), "Courier New")
        code_family = str(self.settings.get("code_font") or code_default)
        if code_family not in families:
            code_family = code_default
        self.settings["code_font"] = code_family
        self.ui_font = tkfont.Font(family=ui_family, size=11)
        self.code_font = tkfont.Font(family=code_family, size=int(self.settings.get("font_size", 12)))
        self.console_font = tkfont.Font(family=code_family, size=11)
        self.root.option_add("*Menu.font", self.ui_font)

        self.tabs: list[EditorTab] = []
        self.refresh_job: str | None = None
        self.pending_tab: EditorTab | None = None
        self.proc: subprocess.Popen | None = None
        self.temp_file: str | None = None
        self.run_start = 0.0
        self.stopped = False
        self.find_visible = False
        self._drag_tab: EditorTab | None = None
        self._sel_anchor: str | None = None
        self.bg_path: Path | None = None
        self._bg_source = None
        self.bg_blur = max(0, min(30, int(self.settings.get("background_blur", 16))))
        self.key_color = MAGIC_BG
        self.screen_canvas: tk.Canvas | None = None
        self._screen_photo = None
        self.glass_enabled = bool(self.settings.get("glass", False))
        self._render_job: str | None = None
        self.settings_window: SettingsDialog | None = None

        self._build_ui()
        self._apply_theme()
        if self.settings.get("background") and Image is not None:
            self.apply_background(self.settings["background"])
        self._build_recent_menu()
        self.root.bind("<<NotebookTabChanged>>", lambda e: self._on_tab_changed())

        recent = [p for p in self.settings.get("recent", []) if isinstance(p, str) and Path(p).exists()]
        if recent:
            self.open_path(recent[0])
        else:
            self.new_file()

        self._update_key_color()
        self._sync_transparency()
        self.set_status("Только для чтения" if self.read_only else "Редактирование включено")
        self.root.bind("<Configure>", lambda e: self._schedule_screen())
        # Прозрачное поле кода пропускает клики насквозь — ловим их на корне
        # и сами передаём фокус редактору, иначе набрать текст нельзя.
        for widget in (self.root, self.pane):
            widget.bind("<Button-1>", self._click_in_text, add="+")
            widget.bind("<B1-Motion>", self._drag_in_text, add="+")
            widget.bind("<ButtonRelease-1>", self._end_drag, add="+")
            widget.bind("<Double-Button-1>", self._double_click_in_text, add="+")
            widget.bind("<Triple-Button-1>", self._triple_click_in_text, add="+")
            widget.bind("<MouseWheel>", self._wheel_in_text, add="+")
        self.root.bind("<Key>", self._root_key, add="+")
        self.root.protocol("WM_DELETE_WINDOW", self.on_exit)

    # ------------------------------------------------------------------ интерфейс
    def _build_ui(self):
        self.root.title(APP_NAME)
        self.root.geometry("1100x720")
        self.root.minsize(700, 420)

        self.style = ttk.Style()
        self.style.theme_use("clam")

        menubar = tk.Menu(self.root)
        self.root.configure(menu=menubar)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Новый", accelerator="Ctrl+N", command=self.new_file)
        file_menu.add_command(label="Открыть…", accelerator="Ctrl+O", command=self.open_file)
        file_menu.add_separator()
        file_menu.add_command(label="Сохранить", accelerator="Ctrl+S", command=self.save_file)
        file_menu.add_command(label="Сохранить как…", accelerator="Ctrl+Shift+S", command=self.save_as)
        file_menu.add_separator()
        self.recent_menu = tk.Menu(file_menu, tearoff=0)
        file_menu.add_cascade(label="Недавние файлы", menu=self.recent_menu)
        file_menu.add_separator()
        file_menu.add_command(label="Закрыть вкладку", accelerator="Ctrl+W", command=self.close_tab)
        file_menu.add_command(label="Выход", accelerator="Alt+F4", command=self.on_exit)
        menubar.add_cascade(label="Файл", menu=file_menu)

        edit_menu = tk.Menu(menubar, tearoff=0)
        edit_menu.add_command(label="Отменить", accelerator="Ctrl+Z", command=self.undo)
        edit_menu.add_command(label="Повторить", accelerator="Ctrl+Y", command=self.redo)
        edit_menu.add_separator()
        edit_menu.add_command(label="Вырезать", accelerator="Ctrl+X", command=lambda: self._edit_cmd("<<Cut>>"))
        edit_menu.add_command(label="Копировать", accelerator="Ctrl+C", command=lambda: self._edit_cmd("<<Copy>>"))
        edit_menu.add_command(label="Вставить", accelerator="Ctrl+V", command=lambda: self._edit_cmd("<<Paste>>"))
        edit_menu.add_separator()
        edit_menu.add_command(label="Найти", accelerator="Ctrl+F", command=self.show_find)
        edit_menu.add_command(label="Заменить", accelerator="Ctrl+H", command=lambda: self.show_find(replace=True))
        menubar.add_cascade(label="Правка", menu=edit_menu)

        code_menu = tk.Menu(menubar, tearoff=0)
        code_menu.add_command(label="Запустить", accelerator="F5", command=self.run_code)
        code_menu.add_command(label="Остановить", command=self.stop_code)
        code_menu.add_separator()
        code_menu.add_command(label="Очистить вывод", command=self.clear_console)
        menubar.add_cascade(label="Код", menu=code_menu)

        view_menu = tk.Menu(menubar, tearoff=0)
        view_menu.add_command(label="Увеличить шрифт", accelerator="Ctrl++", command=lambda: self.change_font_size(1))
        view_menu.add_command(label="Уменьшить шрифт", accelerator="Ctrl+-", command=lambda: self.change_font_size(-1))
        view_menu.add_separator()
        view_menu.add_command(label="Настройки…", command=self.open_settings)
        self.theme_var = tk.StringVar(value=self.theme_name)
        self.theme_menu = tk.Menu(view_menu, tearoff=0)
        view_menu.add_cascade(label="Тема", menu=self.theme_menu)
        self._rebuild_theme_menu()
        view_menu.add_separator()
        self.glass_var = tk.BooleanVar(value=self.glass_enabled)
        view_menu.add_checkbutton(label="Жидкое стекло", variable=self.glass_var,
                                  command=self.toggle_glass)
        self.bg_var = tk.StringVar(value="")
        self.bg_menu = tk.Menu(view_menu, tearoff=0)
        view_menu.add_cascade(label="Фон редактора", menu=self.bg_menu)
        self._rebuild_background_menu()
        menubar.add_cascade(label="Вид", menu=view_menu)
        self.view_menu = view_menu

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="Горячие клавиши", command=self.show_help)
        help_menu.add_command(label="О программе", command=self.show_about)
        menubar.add_cascade(label="Справка", menu=help_menu)

        toolbar = ttk.Frame(self.root, padding=(8, 5), style="Glass.TFrame")
        self.toolbar = toolbar
        toolbar.pack(side="top", fill="x")
        for label, cmd in (
            ("Новый", self.new_file),
            ("Открыть", self.open_file),
            ("Сохранить", self.save_file),
        ):
            ttk.Button(toolbar, text=label, command=cmd).pack(side="left", padx=2)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=6)
        ttk.Button(toolbar, text="▶ Запустить (F5)", command=self.run_code).pack(side="left", padx=2)
        ttk.Button(toolbar, text="■ Стоп", command=self.stop_code).pack(side="left", padx=2)
        ttk.Button(toolbar, text="Очистить вывод", command=self.clear_console).pack(side="left", padx=2)

        self.find_bar = ttk.Frame(self.root, padding=(8, 4), style="Glass.TFrame")
        self.find_var = tk.StringVar()
        self.replace_var = tk.StringVar()
        self.case_var = tk.BooleanVar(value=False)
        ttk.Label(self.find_bar, text="Найти:").grid(row=0, column=0, padx=(0, 4))
        self.find_entry = ttk.Entry(self.find_bar, textvariable=self.find_var, width=26)
        self.find_entry.grid(row=0, column=1, padx=2)
        self.find_entry.bind("<Return>", lambda e: self.find_next())
        ttk.Button(self.find_bar, text="Далее", command=lambda: self.find_next()).grid(row=0, column=2, padx=2)
        ttk.Button(self.find_bar, text="Назад", command=lambda: self.find_next(backwards=True)).grid(row=0, column=3, padx=2)
        ttk.Label(self.find_bar, text="Заменить:").grid(row=0, column=4, padx=(12, 4))
        self.replace_entry = ttk.Entry(self.find_bar, textvariable=self.replace_var, width=22)
        self.replace_entry.grid(row=0, column=5, padx=2)
        ttk.Button(self.find_bar, text="Заменить", command=self.replace_one).grid(row=0, column=6, padx=2)
        ttk.Button(self.find_bar, text="Все", command=self.replace_all).grid(row=0, column=7, padx=2)
        ttk.Checkbutton(self.find_bar, text="С регистром", variable=self.case_var).grid(row=0, column=8, padx=8)
        ttk.Button(self.find_bar, text="✕", width=3, command=self.hide_find).grid(row=0, column=9)

        self.pane = tk.PanedWindow(self.root, orient="vertical", sashrelief="raised", sashwidth=5)
        self.pane.pack(side="top", fill="both", expand=True)

        self.notebook = ttk.Notebook(self.pane)
        self.pane.add(self.notebook, minsize=180, stretch="always")

        console_frame = ttk.Frame(self.pane, style="Glass.TFrame")
        self.console_frame = console_frame
        header = ttk.Frame(console_frame, padding=(6, 2), style="Glass.TFrame")
        self.console_header = header
        header.pack(side="top", fill="x")
        ttk.Label(header, text="Вывод программы").pack(side="left")
        ttk.Button(header, text="Очистить", command=self.clear_console).pack(side="right")
        self.console_scroll = ttk.Scrollbar(console_frame, orient="vertical")
        self.console_scroll.pack(side="right", fill="y")
        self.console = tk.Text(
            console_frame,
            wrap="word",
            height=8,
            font=self.console_font,
            relief="flat",
            borderwidth=0,
            padx=6,
            pady=4,
            state="disabled",
            yscrollcommand=self.console_scroll.set,
        )
        self.console.pack(side="top", fill="both", expand=True)
        self.console_scroll.configure(command=self.console.yview)
        self.pane.add(console_frame, minsize=90, stretch="never")

        status = ttk.Frame(self.root, padding=(6, 3), style="Glass.TFrame")
        self.statusbar = status
        status.pack(side="bottom", fill="x")
        self.status_var = tk.StringVar(value="Готово")
        self.file_var = tk.StringVar(value="")
        self.pos_var = tk.StringVar(value="Стр 1, Стол 1")
        ttk.Label(status, textvariable=self.status_var, width=22, anchor="w").pack(side="left")
        ttk.Label(status, textvariable=self.file_var, anchor="w").pack(side="left", fill="x", expand=True)
        ttk.Label(status, textvariable=self.pos_var, width=16, anchor="e").pack(side="right")
        ttk.Label(status, text=f"Python {sys.version_info.major}.{sys.version_info.minor}", width=12,
                  anchor="e").pack(side="right", padx=6)

        for seq, cmd in (
            ("<Control-n>", self.new_file),
            ("<Control-o>", self.open_file),
            ("<Control-s>", self.save_file),
            ("<Control-Shift-S>", self.save_as),
            ("<Control-f>", lambda e: self.show_find()),
            ("<Control-h>", lambda e: self.show_find(replace=True)),
            ("<Control-comma>", lambda e: self.open_settings()),
            ("<Control-w>", lambda e: self.close_tab()),
            ("<F5>", lambda e: self.run_code()),
            ("<Control-Return>", lambda e: self.run_code()),
            ("<Control-plus>", lambda e: self.change_font_size(1)),
            ("<Control-minus>", lambda e: self.change_font_size(-1)),
            ("<Escape>", lambda e: self.hide_find() if self.find_visible else None),
        ):
            self.root.bind(seq, cmd)

    def _apply_theme(self):
        th = self.theme
        self.style.configure("TFrame", background=th["bg"])
        self.style.configure("TNotebook", background=th["bg"], borderwidth=0)
        self.style.configure("TNotebook.Tab", background=th["gutter_bg"], foreground=th["fg"],
                             font=self.ui_font, padding=(10, 5))
        self.style.map("TNotebook.Tab",
                       background=[("selected", th["bg"])],
                       foreground=[("selected", th["fg"])])
        self.style.configure("TButton", background=th["btn_bg"], foreground=th["fg"],
                             font=self.ui_font, padding=(10, 5))
        self.style.map("TButton", background=[("active", th["btn_active"])])
        self.style.configure("TEntry", fieldbackground=th["field"], foreground=th["fg"],
                             font=self.ui_font)
        self.style.configure("TCombobox", fieldbackground=th["field"], foreground=th["fg"],
                             font=self.ui_font)
        self.style.configure("TSpinbox", fieldbackground=th["field"], foreground=th["fg"],
                             font=self.ui_font)
        self.style.configure("TLabel", background=th["bg"], foreground=th["fg"], font=self.ui_font)
        self.style.configure("TCheckbutton", background=th["bg"], foreground=th["fg"],
                             font=self.ui_font)
        self.root.configure(bg=th["bg"])
        self.pane.configure(bg=th["bg"])

        sel_bg = self.settings.get("selection_color") or th["sel_bg"]
        sel_fg = self.settings.get("selection_fg") or th["sel_fg"]
        self.console.configure(bg=th["bg"], fg=th["fg"],
                               insertbackground=th["fg"],
                               selectbackground=sel_bg,
                               selectforeground=sel_fg)
        self.console.tag_configure("out", foreground=th["fg"])
        self.console.tag_configure("err", foreground=th["err"])
        self.console.tag_configure("info", foreground=th["info"])

        for tab in self.tabs:
            tab.apply_theme(th)
            tab.refresh(force=True)
        self._update_key_color()
        self._sync_transparency()

    def _build_recent_menu(self):
        self.recent_menu.delete(0, "end")
        paths = [p for p in self.settings.get("recent", []) if isinstance(p, str)]
        if not paths:
            self.recent_menu.add_command(label="(пусто)", state="disabled")
            return
        for path in paths:
            self.recent_menu.add_command(
                label=Path(path).name,
                command=lambda p=path: self.open_path(p),
            )

    def _rebuild_theme_menu(self):
        menu = getattr(self, "theme_menu", None)
        if menu is None:
            return
        menu.delete(0, "end")
        for name in sorted(THEMES, key=lambda n: theme_title(n).lower()):
            menu.add_radiobutton(
                label=theme_title(name), variable=self.theme_var, value=name,
                command=lambda n=name: self.set_theme(n),
            )

    def _rebuild_background_menu(self):
        menu = getattr(self, "bg_menu", None)
        if menu is None:
            return
        menu.delete(0, "end")
        files = self.background_files()
        if files:
            for path in files:
                menu.add_radiobutton(
                    label=path.name, variable=self.bg_var, value=str(path),
                    command=lambda p=path: self.apply_background(p),
                )
            menu.add_separator()
        else:
            menu.add_command(label="(папка пуста)", state="disabled")
            menu.add_separator()
        menu.add_radiobutton(label="Без фона", variable=self.bg_var, value="",
                             command=lambda: self.apply_background(None))
        menu.add_separator()
        menu.add_command(label="Выбрать картинку…", command=self.choose_background)
        menu.add_command(label="Папка с картинками", command=self.open_backgrounds_folder)

    def open_themes_folder(self):
        try:
            THEME_DIR.mkdir(exist_ok=True)
        except OSError:
            pass
        try:
            os.startfile(str(THEME_DIR))
        except (AttributeError, OSError):
            subprocess.Popen(["explorer", str(THEME_DIR)])

    def open_settings(self):
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.lift()
            self.settings_window.focus_set()
            return self.settings_window
        self.settings_window = SettingsDialog(self)
        return self.settings_window

    def set_theme(self, name: str):
        if name not in THEMES:
            return
        self.theme_name = name
        self.theme = THEMES[name]
        self.settings["theme"] = name
        self.theme_var.set(name)
        save_settings(self.settings)
        self._apply_theme()

    def set_read_only(self, value: bool):
        """Включить/выключить блокировку редактирования кода."""
        self.read_only = bool(value)
        self.settings["read_only"] = self.read_only
        save_settings(self.settings)
        for tab in self.tabs:
            tab.text.configure(state="disabled" if self.read_only else "normal")
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.read_only_var.set(self.read_only)
        self.set_status("Только для чтения" if self.read_only else "Редактирование включено")

    def set_selection_color(self, color: str | None):
        """Свой цвет выделения; None — вернуть цвет из темы."""
        if color:
            self.settings["selection_color"] = color
            # Текст выделения делаем контрастным к выбранному фону.
            self.settings["selection_fg"] = contrast_color(color)
        else:
            self.settings.pop("selection_color", None)
            self.settings.pop("selection_fg", None)
        save_settings(self.settings)
        sel_bg = color or self.theme["sel_bg"]
        sel_fg = self.settings.get("selection_fg") or self.theme["sel_fg"]
        for tab in self.tabs:
            tab.text.configure(selectbackground=sel_bg, selectforeground=sel_fg)
            tab.gutter.configure(selectbackground=sel_bg, selectforeground=sel_fg)
        self.console.configure(selectbackground=sel_bg, selectforeground=sel_fg)
        if (self.settings_window is not None and self.settings_window.winfo_exists()
                and hasattr(self.settings_window, "_refresh_selection_color")):
            self.settings_window._refresh_selection_color()
        self.set_status("Цвет выделения: " + (color or "из темы"))

    def change_font_size(self, delta: int):
        size = max(8, min(28, self.code_font.cget("size") + delta))
        self.code_font.configure(size=size)
        self.settings["font_size"] = size
        save_settings(self.settings)
        for tab in self.tabs:
            tab.refresh(force=True)

    # ------------------------------------------------------------------ жидкое стекло
    def toggle_glass(self):
        self.glass_enabled = bool(self.glass_var.get())
        self.settings["glass"] = self.glass_enabled
        save_settings(self.settings)
        self._update_key_color()
        self._sync_transparency()

    def _glass_widgets(self):
        widgets = [
            self.toolbar,
            self.find_bar,
            self.pane,
            self.notebook,
            self.console_frame,
            self.console_header,
            self.statusbar,
        ]
        # ttk-виджеты создают внутренние окна уже после добавления вкладок —
        # их тоже нужно делать прозрачными, иначе фон закрывается панелью.
        for parent in list(widgets):
            for child in parent.winfo_children():
                if child is not self.screen_canvas:
                    widgets.append(child)
        return widgets

    # Кнопки и поля ввода нельзя делать прозрачными: color-key делает
    # прозрачными и клики по ним, поэтому они перестают нажиматься.
    INTERACTIVE_CLASSES = {
        "Button", "TButton", "Entry", "TEntry", "Checkbutton", "TCheckbutton",
        "Radiobutton", "TRadiobutton", "Scale", "TScale", "Scrollbar",
        "TScrollbar", "Combobox", "TCombobox", "Listbox", "TListbox",
        "Spinbox", "TSpinbox", "Menu",
    }

    def _set_widget_background(self, widget, bg: str, transparent: bool):
        if widget.winfo_class() in self.INTERACTIVE_CLASSES:
            # Оставляем элемент управления непрозрачным и кликабельным.
            try:
                widget.configure(bg=self.theme["bg"])
            except tk.TclError:
                pass
            set_colorkey(widget, False)
            return
        try:
            widget.configure(bg=bg)
        except tk.TclError:
            pass
        set_colorkey(widget, transparent, self.key_color)

    def _sync_transparency(self):
        """Один общий фон виден сквозь все панели окна."""
        transparent = self.glass_enabled or self.bg_path is not None
        panel_bg = self.key_color if transparent else self.theme["bg"]

        for widget in self._glass_widgets():
            self._set_widget_background(widget, panel_bg, transparent)

        for tab in self.tabs:
            self._set_widget_background(tab.frame, panel_bg, transparent)
            self._set_widget_background(tab.text, panel_bg, transparent)
            self._set_widget_background(tab.gutter, panel_bg, transparent)
            tab.text.tag_configure("curline", background=panel_bg)

        self.console.configure(bg=panel_bg, fg=self.theme["fg"])
        set_colorkey(self.console, transparent, self.key_color)
        self.style.configure("TNotebook", background=panel_bg, borderwidth=0)
        self.style.configure("Glass.TFrame", background=panel_bg)
        self.style.configure("TLabel", background=panel_bg, foreground=self.theme["fg"])
        # Флажки остаются непрозрачными, иначе клики по ним проходят насквозь.
        self.style.configure("TCheckbutton", background=self.theme["bg"], foreground=self.theme["fg"])
        self._schedule_screen()

    def _update_key_color(self):
        """Ключ прозрачности берём из самого фона, чтобы не было розовых полос."""
        if not (self.bg_path or self.glass_enabled):
            self.key_color = MAGIC_BG
            return
        width = max(20, self.root.winfo_width())
        height = max(20, self.root.winfo_height())
        try:
            base = self._screen_base(width, height)
            color = base.convert("RGB").resize((1, 1)).getpixel((0, 0))
        except Exception:
            color = (90, 91, 94)
        self.key_color = "#%02X%02X%02X" % tuple(color)

    def _schedule_screen(self):
        if self._render_job:
            self.root.after_cancel(self._render_job)
        self._render_job = self.root.after(160, self._render_screen)

    def _default_glass_backdrop(self, width: int, height: int):
        gradient = Image.linear_gradient("L").resize((width, height))
        channels = [
            gradient.point(lambda v, base=base, k=k: base + int(v * k))
            for base, k in ((22, 0.10), (26, 0.13), (40, 0.20))
        ]
        return Image.merge("RGB", channels).convert("RGBA")

    def _screen_base(self, width: int, height: int):
        """Одна размытая картинка на всё окно, без искажений пропорций."""
        if self.bg_path and self._bg_source is not None and Image is not None:
            pad = max(24, self.bg_blur * 2)
            base = cover_image(self._bg_source.convert("RGB"),
                               (width + pad * 2, height + pad * 2))
            if ImageFilter is not None and self.bg_blur > 0:
                base = base.filter(ImageFilter.GaussianBlur(self.bg_blur))
            base = base.crop((pad, pad, pad + width, pad + height)).convert("RGBA")

            # Фон делаем почти однородным: сглаженные края букв сливаются с
            # ним, поэтому вокруг текста не появляется белой обводки. Тон
            # выбирается с контрастом к цвету текста, картинка остаётся
            # едва заметной текстурой под ним.
            avg = base.convert("RGB").resize((1, 1)).getpixel((0, 0))
            fg_lum = luminance(self.theme["fg"])
            if fg_lum < 127:
                target = 225
                mix = 0.72
            else:
                target = 32
                mix = 0.72
            tone = tuple(int(c * (1 - mix) + target * mix) for c in avg)
            base = Image.alpha_composite(base, Image.new("RGBA", base.size, (*tone, 225)))
            return base
        return self._default_glass_backdrop(width, height)

    def _glass_overlay(self, base):
        width, height = base.size
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        shadow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        shadow_draw = ImageDraw.Draw(shadow)
        widgets = list(self._glass_widgets())
        if self.find_visible:
            widgets.append(self.find_bar)

        for widget in widgets:
            if not widget.winfo_ismapped():
                continue
            x = widget.winfo_rootx() - self.root.winfo_rootx()
            y = widget.winfo_rooty() - self.root.winfo_rooty()
            ww, hh = widget.winfo_width(), widget.winfo_height()
            if ww < 8 or hh < 8:
                continue
            radius = 20
            shadow_draw.rounded_rectangle(
                (x, y + 6, x + ww, y + hh + 6), radius=radius, fill=(0, 0, 0, 70)
            )
            draw.rounded_rectangle(
                (x, y, x + ww, y + hh), radius=radius,
                fill=(255, 255, 255, 24), outline=(255, 255, 255, 80), width=1,
            )
            draw.line((x + radius, y + 1, x + ww - radius, y + 1),
                      fill=(255, 255, 255, 120), width=1)

        base = Image.alpha_composite(base, shadow.filter(ImageFilter.GaussianBlur(10)))
        return Image.alpha_composite(base, overlay)

    def _render_screen(self):
        self._render_job = None
        if not (self.bg_path or self.glass_enabled) or Image is None or ImageTk is None:
            if self.screen_canvas is not None:
                self.screen_canvas.delete("all")
            self._reset_window_region()
            return

        if self.screen_canvas is None:
            self.screen_canvas = tk.Canvas(self.root, highlightthickness=0, bd=0, takefocus=0)
            self.screen_canvas.place(relx=0, rely=0, relwidth=1, relheight=1)
            self.screen_canvas.tk.call("lower", self.screen_canvas._w)

        width = self.root.winfo_width()
        height = self.root.winfo_height()
        if width < 20 or height < 20:
            return

        base = self._screen_base(width, height)
        if self.glass_enabled and ImageDraw is not None and ImageFilter is not None:
            base = self._glass_overlay(base)
        self._screen_photo = ImageTk.PhotoImage(base)
        self.screen_canvas.delete("all")
        self.screen_canvas.create_image(0, 0, anchor="nw", image=self._screen_photo)
        self.screen_canvas.tk.call("lower", self.screen_canvas._w)
        if self.glass_enabled:
            self._round_window()
        else:
            self._reset_window_region()

    def _round_window(self):
        if sys.platform != "win32":
            return
        try:
            import ctypes

            width = self.root.winfo_width()
            height = self.root.winfo_height()
            region = ctypes.windll.user32.CreateRoundRectRgn(
                0, 0, width + 1, height + 1, 24, 24
            )
            ctypes.windll.user32.SetWindowRgn(self.root.winfo_id(), region, 1)
        except Exception:
            pass

    def _reset_window_region(self):
        if sys.platform != "win32":
            return
        try:
            import ctypes

            ctypes.windll.user32.SetWindowRgn(self.root.winfo_id(), None, 1)
        except Exception:
            pass

    # ------------------------------------------------------------------ фоны
    def background_files(self):
        try:
            BACKGROUND_DIR.mkdir(exist_ok=True)
            files = [
                p for p in BACKGROUND_DIR.iterdir()
                if p.is_file() and p.suffix.lower() in BACKGROUND_EXTENSIONS
            ]
            return sorted(files, key=lambda p: p.name.lower())
        except OSError:
            return []

    def open_backgrounds_folder(self):
        try:
            BACKGROUND_DIR.mkdir(exist_ok=True)
        except OSError:
            pass
        try:
            os.startfile(str(BACKGROUND_DIR))
        except (AttributeError, OSError):
            subprocess.Popen(["explorer", str(BACKGROUND_DIR)])

    def choose_background(self):
        if Image is None or ImageTk is None:
            messagebox.showinfo(APP_NAME, "Для картиночных фонов нужен Pillow: pip install pillow")
            return
        BackgroundDialog(self)

    def apply_background(self, value):
        """Один фон на всё окно: отдельные слои для кода и вывода больше не нужны."""
        if Image is None or ImageTk is None:
            return
        if value is None:
            self.bg_path = None
            self._bg_source = None
            self._screen_photo = None
            self.settings["background"] = None
            if hasattr(self, "bg_var"):
                self.bg_var.set("")
            save_settings(self.settings)
            self._update_key_color()
            self._sync_transparency()
            return

        candidate = Path(value)
        if not candidate.is_absolute():
            candidate = BACKGROUND_DIR / value
        if not candidate.exists():
            messagebox.showwarning(APP_NAME, f"Картинка не найдена:\n{candidate}")
            return
        try:
            source = Image.open(candidate).convert("RGBA")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Не удалось открыть картинку:\n{exc}")
            return

        self.bg_path = candidate
        self._bg_source = source
        try:
            inside = candidate.parent.resolve() == BACKGROUND_DIR.resolve()
        except OSError:
            inside = False
        self.settings["background"] = candidate.name if inside else str(candidate)
        if hasattr(self, "bg_var"):
            self.bg_var.set(str(candidate))
        save_settings(self.settings)
        self._update_key_color()
        self._sync_transparency()

    # ------------------------------------------------------------------ вкладки
    def current_tab(self) -> EditorTab | None:
        idx = self.notebook.index("current")
        if 0 <= idx < len(self.tabs):
            return self.tabs[idx]
        return None

    def new_file(self, event=None):
        tab = EditorTab(self, self.notebook)
        self.notebook.add(tab.frame, text="Без имени")
        self.tabs.append(tab)
        self.notebook.select(len(self.tabs) - 1)
        tab.apply_theme(self.theme)
        tab.refresh(force=True)
        self._sync_transparency()
        self.update_titles()
        tab.text.focus_set()
        return tab

    def open_path(self, path: str | Path):
        path = Path(path)
        if not path.exists():
            messagebox.showwarning(APP_NAME, f"Файл не найден:\n{path}")
            return
        for i, tab in enumerate(self.tabs):
            if tab.path and tab.path.resolve() == path.resolve():
                self.notebook.select(i)
                return
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            try:
                content = path.read_text(encoding="cp1251")
            except OSError as exc:
                messagebox.showerror(APP_NAME, str(exc))
                return
        except OSError as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        tab = EditorTab(self, self.notebook, path, content)
        self.notebook.add(tab.frame, text=path.name)
        self.tabs.append(tab)
        self.notebook.select(len(self.tabs) - 1)
        tab.apply_theme(self.theme)
        tab.refresh(force=True)
        self._sync_transparency()
        self.add_recent(path)
        self.update_titles()
        tab.text.focus_set()

    def open_file(self, event=None):
        filename = filedialog.askopenfilename(title="Открыть файл", filetypes=FILE_TYPES)
        if filename:
            self.open_path(filename)

    def save_file(self, event=None, tab: EditorTab | None = None):
        tab = tab or self.current_tab()
        if not tab:
            return
        if tab.path is None:
            return self.save_as(tab=tab)
        code = tab.text.get("1.0", "end-1c")
        try:
            tab.path.write_text(code, encoding="utf-8", newline="\n")
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Не удалось сохранить файл:\n{exc}")
            return
        tab.mark_saved(code)
        self.add_recent(tab.path)
        self.set_status(f"Сохранено: {tab.path.name}")

    def save_as(self, event=None, tab: EditorTab | None = None):
        tab = tab or self.current_tab()
        if not tab:
            return
        initial = tab.path.name if tab.path else "script.py"
        filename = filedialog.asksaveasfilename(
            title="Сохранить как",
            initialfile=initial,
            defaultextension=".py",
            filetypes=FILE_TYPES,
        )
        if not filename:
            return
        tab.path = Path(filename)
        self.save_file(tab=tab)

    def close_tab(self, event=None, index: int | None = None):
        idx = self.notebook.index("current") if index is None else index
        if not (0 <= idx < len(self.tabs)):
            return
        tab = self.tabs[idx]
        title = tab.path.name if tab.path else "Без имени"
        if tab.dirty:
            answer = messagebox.askyesnocancel(APP_NAME, f"Сохранить изменения в «{title}»?")
            if answer is None:
                return
            if answer:
                self.save_file(tab=tab)
                if tab.dirty:
                    return
        self.notebook.forget(idx)
        tab.frame.destroy()
        self.tabs.pop(idx)
        if not self.tabs:
            self.new_file()
        else:
            self.notebook.select(min(idx, len(self.tabs) - 1))
        self.update_titles()
        self.update_status()

    def update_titles(self):
        for i, tab in enumerate(self.tabs):
            name = tab.path.name if tab.path else "Без имени"
            self.notebook.tab(i, text=("* " if tab.dirty else "") + name)
        tab = self.current_tab()
        if tab:
            name = tab.path.name if tab.path else "Без имени"
            self.root.title(("* " if tab.dirty else "") + f"{name} — {APP_NAME}")
        else:
            self.root.title(APP_NAME)

    def update_status(self):
        tab = self.current_tab()
        if not tab:
            self.pos_var.set("Стр 1, Стол 1")
            self.file_var.set("")
            return
        row, col = (int(v) for v in tab.text.index("insert").split("."))
        self.pos_var.set(f"Стр {row}, Стол {col + 1}")
        self.file_var.set(str(tab.path) if tab.path else "Несохранённый файл")

    def set_status(self, text: str):
        self.status_var.set(text)

    def schedule_refresh(self, tab: EditorTab):
        self.pending_tab = tab
        if self.refresh_job:
            self.root.after_cancel(self.refresh_job)
        self.refresh_job = self.root.after(120, self._do_refresh)

    def _do_refresh(self):
        self.refresh_job = None
        tab = self.pending_tab
        if tab is not None and tab.frame.winfo_exists():
            tab.refresh()
        self.update_titles()

    def _on_tab_changed(self):
        self.update_titles()
        self.update_status()
        tab = self.current_tab()
        if tab:
            tab.refresh()
            tab.text.focus_set()
        if self.find_visible and tab:
            self.mark_matches(tab)

    def add_recent(self, path: str | Path):
        path = str(Path(path).resolve())
        recent = [p for p in self.settings.get("recent", []) if p != path]
        recent.insert(0, path)
        self.settings["recent"] = recent[:10]
        save_settings(self.settings)
        self._build_recent_menu()

    # ------------------------------------------------------------------ правка
    def _tab_at_screen(self, x: int, y: int) -> EditorTab | None:
        for tab in self.tabs:
            # Клик по нумерации строк тоже должен переводить фокус в код.
            for widget in (tab.text, tab.gutter):
                x0, y0 = widget.winfo_rootx(), widget.winfo_rooty()
                if (x0 <= x < x0 + widget.winfo_width()
                        and y0 <= y < y0 + widget.winfo_height()):
                    return tab
        return None

    def _text_pos(self, event, tab: EditorTab) -> str:
        x = max(0, event.x_root - tab.text.winfo_rootx())
        y = max(0, event.y_root - tab.text.winfo_rooty())
        return tab.text.index(f"@{x},{y}")

    def _click_in_text(self, event):
        tab = self._tab_at_screen(event.x_root, event.y_root)
        if tab is None:
            return
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(self.root.winfo_id())
            except Exception:
                pass
        tab.text.focus_force()
        pos = self._text_pos(event, tab)
        tab.text.mark_set("insert", pos)
        tab.text.tag_remove("sel", "1.0", "end")
        self._drag_tab = tab
        self._sel_anchor = pos
        return "break"

    def _drag_in_text(self, event):
        tab = self._drag_tab
        if tab is None or self._sel_anchor is None or not tab.text.winfo_exists():
            return
        pos = self._text_pos(event, tab)
        tab.text.tag_remove("sel", "1.0", "end")
        tab.text.tag_add("sel", self._sel_anchor, pos)
        tab.text.mark_set("insert", pos)
        tab.text.see(pos)
        return "break"

    def _end_drag(self, event):
        self._drag_tab = None
        self._sel_anchor = None

    def _double_click_in_text(self, event):
        tab = self._tab_at_screen(event.x_root, event.y_root)
        if tab is None:
            return
        pos = self._text_pos(event, tab)
        start = tab.text.index(f"{pos} wordstart")
        end = tab.text.index(f"{pos} wordend")
        tab.text.tag_remove("sel", "1.0", "end")
        tab.text.tag_add("sel", start, end)
        tab.text.mark_set("insert", end)
        self._drag_tab = None
        self._sel_anchor = None
        return "break"

    def _triple_click_in_text(self, event):
        tab = self._tab_at_screen(event.x_root, event.y_root)
        if tab is None:
            return
        pos = self._text_pos(event, tab)
        start = tab.text.index(f"{pos} linestart")
        end = tab.text.index(f"{pos} lineend")
        tab.text.tag_remove("sel", "1.0", "end")
        tab.text.tag_add("sel", start, end)
        tab.text.mark_set("insert", end)
        self._drag_tab = None
        self._sel_anchor = None
        return "break"

    def _wheel_in_text(self, event):
        tab = self._tab_at_screen(event.x_root, event.y_root)
        if tab is None:
            return
        step = -1 if event.delta > 0 else 1
        tab.text.yview_scroll(step, "units")
        return "break"

    def _root_key(self, event):
        """Подстраховка: если фокус застрял не в редакторе, набор всё равно
        попадает в открытый файл, а не пропадает."""
        if self.read_only or event.keysym in (
            "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R",
        ):
            return
        focused = self.root.focus_displayof()
        if focused is not None:
            try:
                if focused.winfo_class() in self.INTERACTIVE_CLASSES:
                    return
            except tk.TclError:
                pass
        tab = self.current_tab()
        if tab is None:
            return
        if focused is tab.text or focused is self.console:
            return
        if event.char and len(event.char) == 1 and not (event.state & 0x0004):
            tab.text.insert("insert", event.char)
            tab.text.focus_set()
            self.schedule_refresh(tab)
            return "break"
        if event.keysym in ("BackSpace", "Delete", "Return", "Left", "Right",
                            "Up", "Down", "Home", "End", "Prior", "Next"):
            tab.text.focus_set()
            tab.text.event_generate(
                "<KeyPress>", keysym=event.keysym,
                keycode=event.keycode, state=event.state,
            )
            return "break"

    def _read_only_notice(self):
        self.set_status("Режим просмотра: редактирование недоступно")

    def undo(self):
        if self.read_only:
            self._read_only_notice()
            return
        tab = self.current_tab()
        if tab:
            try:
                tab.text.edit_undo()
            except tk.TclError:
                pass
            self.schedule_refresh(tab)

    def redo(self):
        if self.read_only:
            self._read_only_notice()
            return
        tab = self.current_tab()
        if tab:
            try:
                tab.text.edit_redo()
            except tk.TclError:
                pass
            self.schedule_refresh(tab)

    def _edit_cmd(self, virtual: str):
        if self.read_only and virtual != "<<Copy>>":
            self._read_only_notice()
            return
        tab = self.current_tab()
        if tab:
            tab.text.event_generate(virtual)
            self.schedule_refresh(tab)

    # ------------------------------------------------------------------ поиск
    def show_find(self, replace: bool = False):
        if not self.find_visible:
            self.find_bar.pack(side="top", fill="x", before=self.pane)
            self.find_visible = True
        (self.replace_entry if replace else self.find_entry).focus_set()
        self.find_entry.select_range(0, "end")

    def hide_find(self):
        if not self.find_visible:
            return
        self.find_bar.pack_forget()
        self.find_visible = False
        tab = self.current_tab()
        if tab:
            tab.text.tag_remove("found", "1.0", "end")
        self.root.focus_set()

    def _find_options(self):
        return not self.case_var.get(), self.find_var.get()

    def _search(self, tab: EditorTab, query: str, start: str, stop: str,
                backwards: bool, nocase: bool):
        return tab.text.search(query, start, stop, backwards=backwards, nocase=nocase)

    def find_next(self, backwards: bool = False):
        tab = self.current_tab()
        if not tab:
            return
        query = self.find_var.get()
        if not query:
            return
        nocase, query = self._find_options()
        text = tab.text
        sel = text.tag_ranges("sel")
        if backwards:
            start = str(sel[0]) if sel else "insert"
            if sel:
                row, col = (int(v) for v in start.split("."))
                if col > 0:
                    start = f"{row}.{col - 1}"
            found = self._search(tab, query, start, "1.0", True, nocase)
            if not found:
                found = self._search(tab, query, "end", "1.0", True, nocase)
        else:
            start = str(sel[1]) if sel else "insert"
            found = self._search(tab, query, start, "end", False, nocase)
            if not found:
                found = self._search(tab, query, "1.0", "end", False, nocase)
        if not found:
            self.set_status("Совпадений не найдено")
            return
        end = f"{found}+{len(query)}c"
        text.tag_remove("sel", "1.0", "end")
        text.tag_add("sel", found, end)
        text.mark_set("insert", found)
        text.see(found)
        self.mark_matches(tab)
        self.set_status("Найдено совпадение")

    def mark_matches(self, tab: EditorTab):
        text = tab.text
        text.tag_remove("found", "1.0", "end")
        nocase, query = self._find_options()
        if not query:
            return
        count = tk.IntVar()
        idx = "1.0"
        marked = 0
        while marked < 500:
            idx = text.search(query, idx, "end", nocase=nocase, count=count)
            if not idx:
                break
            n = count.get()
            if n <= 0:
                break
            text.tag_add("found", idx, f"{idx}+{n}c")
            idx = f"{idx}+{n}c"
            marked += 1

    def replace_one(self):
        if self.read_only:
            self._read_only_notice()
            return
        tab = self.current_tab()
        if not tab or not self.find_var.get():
            return
        text = tab.text
        nocase, query = self._find_options()
        sel = text.tag_ranges("sel")
        if sel:
            current = text.get(sel[0], sel[1])
            if (current.lower() if nocase else current) == (query.lower() if nocase else query):
                text.delete(sel[0], sel[1])
                text.insert(sel[0], self.replace_var.get())
                self.schedule_refresh(tab)
        self.find_next()

    def replace_all(self):
        if self.read_only:
            self._read_only_notice()
            return
        tab = self.current_tab()
        if not tab or not self.find_var.get():
            return
        text = tab.text
        nocase, query = self._find_options()
        repl = self.replace_var.get()
        count = tk.IntVar()
        matches = []
        idx = "1.0"
        while True:
            idx = text.search(query, idx, "end", nocase=nocase, count=count)
            if not idx:
                break
            n = count.get()
            if n <= 0:
                break
            matches.append((idx, f"{idx}+{n}c"))
            idx = f"{idx}+{n}c"
        for start, end in reversed(matches):
            text.delete(start, end)
            text.insert(start, repl)
        text.tag_remove("sel", "1.0", "end")
        text.tag_remove("found", "1.0", "end")
        self.schedule_refresh(tab)
        self.set_status(f"Заменено: {len(matches)}")

    # ------------------------------------------------------------------ запуск кода
    def run_code(self, event=None):
        tab = self.current_tab()
        if not tab:
            return
        if self.proc is not None:
            if not messagebox.askyesno(APP_NAME, "Программа уже запущена. Завершить её и запустить заново?"):
                return
            self.stop_code()
            time.sleep(0.1)

        self.clear_console()
        code = tab.text.get("1.0", "end-1c")
        if not code.strip():
            self.append_console("Нечего запускать: файл пуст.\n", "info")
            return

        temp_file = None
        if tab.path and not tab.dirty:
            filename = str(tab.path)
            cwd = str(tab.path.parent)
        else:
            fd, filename = tempfile.mkstemp(prefix="pyedit_", suffix=".py", text=True)
            os.close(fd)
            with open(filename, "w", encoding="utf-8") as fh:
                fh.write(code)
            temp_file = filename
            cwd = os.getcwd()

        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(
                [sys.executable, "-u", filename],
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=flags,
            )
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Не удалось запустить Python:\n{exc}")
            if temp_file:
                try:
                    os.unlink(temp_file)
                except OSError:
                    pass
            return

        self.proc = proc
        self.temp_file = temp_file
        self.run_start = time.time()
        self.stopped = False
        self.set_status("Выполняется…")
        self.append_console(f"▶ Запуск: {filename}\n", "info")

        def reader(stream, tag):
            try:
                for line in iter(stream.readline, ""):
                    self.root.after(0, self.append_console, line, tag)
            except (OSError, ValueError):
                pass
            finally:
                try:
                    stream.close()
                except OSError:
                    pass

        threads = []
        for stream, tag in ((proc.stdout, "out"), (proc.stderr, "err")):
            thread = threading.Thread(target=reader, args=(stream, tag), daemon=True)
            thread.start()
            threads.append(thread)

        def monitor():
            rc = proc.wait()
            for thread in threads:
                thread.join(timeout=2)
            self.root.after(0, self._run_finished, proc, rc)

        threading.Thread(target=monitor, daemon=True).start()

    def _run_finished(self, proc, rc: int):
        elapsed = time.time() - self.run_start
        if self.temp_file:
            try:
                os.unlink(self.temp_file)
            except OSError:
                pass
            self.temp_file = None
        if self.proc is proc:
            self.proc = None
        if self.stopped:
            label = "Остановлено"
        elif rc == 0:
            label = "Завершено успешно"
        else:
            label = f"Код выхода: {rc}"
        self.append_console(f"\n[{label} за {elapsed:.2f} c]\n", "info")
        self.set_status(label)

    def stop_code(self):
        if self.proc and self.proc.poll() is None:
            self.stopped = True
            try:
                self.proc.terminate()
            except OSError:
                pass
            self.set_status("Остановка…")

    def append_console(self, text: str, tag: str = "out"):
        try:
            self.console.configure(state="normal")
            self.console.insert("end", text, tag)
            self.console.configure(state="disabled")
            self.console.see("end")
        except tk.TclError:
            # Окно уже закрыто, а поток вывода ещё присылал строки.
            pass

    def clear_console(self):
        try:
            self.console.configure(state="normal")
            self.console.delete("1.0", "end")
            self.console.configure(state="disabled")
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ справка
    def show_help(self):
        messagebox.showinfo(
            APP_NAME + " — горячие клавиши",
            "Ctrl+N — новый файл\n"
            "Ctrl+O — открыть\n"
            "Ctrl+S / Ctrl+Shift+S — сохранить / сохранить как\n"
            "Ctrl+W — закрыть вкладку\n"
            "Ctrl+F / Ctrl+H — найти / заменить\n"
            "Ctrl+Z / Ctrl+Y — отменить / повторить\n"
            "F5 или Ctrl+Enter — запустить код\n"
            "Ctrl++ / Ctrl+- — размер шрифта\n"
            "Ctrl+, — настройки (можно включить «только для чтения»).",
        )

    def show_about(self):
        messagebox.showinfo(
            APP_NAME,
            f"{APP_NAME} {VERSION}\nМинималистичный редактор кода Python.\n"
            "Розовый текст, один размытый фон, редактирование кода и запуск с выводом.\n"
            "При желании включите «только для чтения» в настройках.",
        )

    def on_exit(self):
        if self.proc and self.proc.poll() is None:
            if not messagebox.askyesno(APP_NAME, "Программа ещё выполняется. Завершить её и выйти?"):
                return
            self.stop_code()
        save_settings(self.settings)
        self.root.destroy()


class SettingsDialog(tk.Toplevel):
    """Настройки: темы и фоны автоматически берутся из папок."""

    def __init__(self, app: PyCodeApp):
        super().__init__(app.root)
        self.app = app
        self.title(APP_NAME + " — настройки")
        self.geometry("720x480")
        self.minsize(620, 420)
        self.transient(app.root)
        self.grab_set()
        self.resizable(True, True)

        self._loading = False
        self.theme_files: list[str] = []
        self.bg_files: list[Path] = []
        self.preview_photo = None

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        self.notebook = notebook

        theme_tab = ttk.Frame(notebook, padding=8)
        bg_tab = ttk.Frame(notebook, padding=8)
        common_tab = ttk.Frame(notebook, padding=8)
        notebook.add(theme_tab, text="Темы")
        notebook.add(bg_tab, text="Фоны")
        notebook.add(common_tab, text="Общее")

        self._build_theme_tab(theme_tab)
        self._build_background_tab(bg_tab)
        self._build_common_tab(common_tab)

        buttons = ttk.Frame(self, padding=(8, 4))
        buttons.pack(side="bottom", fill="x")
        ttk.Button(buttons, text="Обновить списки", command=self.refresh).pack(side="left", padx=4)
        ttk.Button(buttons, text="Закрыть", command=self.destroy).pack(side="right", padx=4)

        self.refresh()
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    # ------------------------------------------------------------------ вкладки
    def _build_theme_tab(self, parent):
        left = ttk.Frame(parent)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Темы из папки themes (JSON-файлы):").pack(anchor="w")
        box = ttk.Frame(left)
        box.pack(fill="both", expand=True, pady=(4, 0))
        self.theme_list = tk.Listbox(box, height=12, exportselection=False)
        self.theme_list.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.theme_list.yview)
        scroll.pack(side="right", fill="y")
        self.theme_list.configure(yscrollcommand=scroll.set)
        self.theme_list.bind("<<ListboxSelect>>", self._on_theme_select)

        right = tk.Frame(parent, width=240, padx=10, pady=4, bg=self.app.theme["bg"])
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self.theme_preview_root = right
        self.theme_preview = tk.Frame(right, bg=self.app.theme["bg"])
        self.theme_preview.pack(fill="both", expand=True)
        ttk.Button(right, text="Папка тем", command=self.app.open_themes_folder).pack(fill="x", pady=4)

    def _build_background_tab(self, parent):
        left = ttk.Frame(parent)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Картинки из папки backgrounds:").pack(anchor="w")
        box = ttk.Frame(left)
        box.pack(fill="both", expand=True, pady=(4, 0))
        self.bg_list = tk.Listbox(box, height=12, exportselection=False)
        self.bg_list.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.bg_list.yview)
        scroll.pack(side="right", fill="y")
        self.bg_list.configure(yscrollcommand=scroll.set)
        self.bg_list.bind("<<ListboxSelect>>", self._on_bg_select)

        right = ttk.Frame(parent, padding=(10, 4), width=250)
        right.pack(side="right", fill="y")
        right.pack_propagate(False)
        self.bg_preview_label = ttk.Label(right, text="Выберите картинку")
        self.bg_preview_label.pack()
        self.bg_info = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.bg_info, wraplength=220, justify="left").pack(pady=6)
        ttk.Button(right, text="Добавить картинку…", command=self._add_background).pack(fill="x", pady=2)
        ttk.Button(right, text="Папка фонов", command=self.app.open_backgrounds_folder).pack(fill="x", pady=2)
        ttk.Button(right, text="Сбросить фон", command=self._reset_background).pack(fill="x", pady=2)

    def _build_common_tab(self, parent):
        frame = ttk.LabelFrame(parent, text="Внешний вид", padding=12)
        frame.pack(fill="x")
        ttk.Checkbutton(frame, text="Жидкое стекло", variable=self.app.glass_var,
                        command=self.app.toggle_glass).pack(anchor="w", pady=4)
        self.read_only_var = tk.BooleanVar(value=self.app.read_only)
        ttk.Checkbutton(frame, text="Только для чтения (нельзя править код)",
                        variable=self.read_only_var,
                        command=lambda: self.app.set_read_only(self.read_only_var.get())
                        ).pack(anchor="w", pady=4)

        size_frame = ttk.Frame(frame)
        size_frame.pack(fill="x", pady=8)
        ttk.Label(size_frame, text="Размер шрифта:").pack(side="left")
        self.size_var = tk.IntVar(value=self.app.code_font.cget("size"))
        ttk.Scale(size_frame, from_=8, to=28, orient="horizontal", variable=self.size_var,
                  command=self._set_font_size).pack(side="left", fill="x", expand=True, padx=8)

        font_frame = ttk.Frame(frame)
        font_frame.pack(fill="x", pady=8)
        ttk.Label(font_frame, text="Шрифт кода:").pack(side="left")
        installed = set(tkfont.families())
        current = self.app.code_font.cget("family")
        choices = [current] + [f for f in ("Cascadia Code", "SF Mono", "Menlo",
                                           "Cascadia Mono", "Consolas", "Segoe Mono Unicode")
                               if f in installed and f != current]
        self.font_var = tk.StringVar(value=current)
        font_combo = ttk.Combobox(font_frame, values=choices, textvariable=self.font_var,
                                  state="readonly", width=24)
        font_combo.pack(side="left", fill="x", expand=True, padx=8)
        font_combo.bind("<<ComboboxSelected>>", self._set_font_family)

        blur_frame = ttk.Frame(frame)
        blur_frame.pack(fill="x", pady=8)
        ttk.Label(blur_frame, text="Размытие фона:").pack(side="left")
        self.blur_var = tk.IntVar(value=self.app.bg_blur)
        ttk.Scale(blur_frame, from_=0, to=30, orient="horizontal", variable=self.blur_var,
                  command=self._set_blur).pack(side="left", fill="x", expand=True, padx=8)

        sel_frame = ttk.Frame(frame)
        sel_frame.pack(fill="x", pady=8)
        ttk.Label(sel_frame, text="Цвет выделения:").pack(side="left")
        self.sel_swatch = tk.Label(sel_frame, text="   ", width=4, relief="ridge")
        self.sel_swatch.pack(side="left", padx=8)
        ttk.Button(sel_frame, text="Выбрать…",
                   command=self._choose_selection_color).pack(side="left")
        ttk.Button(sel_frame, text="Сбросить",
                   command=self._reset_selection_color).pack(side="left", padx=(4, 0))
        self.sel_value = ttk.Label(sel_frame, text="")
        self.sel_value.pack(side="left", padx=8)
        self._refresh_selection_color()

        ttk.Label(frame, text="Один размытый фон на всё окно. Редактирование можно заблокировать.",
                  foreground="#ad1457").pack(anchor="w", pady=6)

        info = ttk.LabelFrame(parent, text="Автоматические списки", padding=12)
        info.pack(fill="x", pady=(12, 0))
        ttk.Label(info, text="Темы: themes/*.json. Файл themes/пример.json показывает формат.\n"
                             "Фоны: backgrounds/*.png, .jpg, .jpeg, .bmp, .gif, .webp.\n"
                             "Ваши фоны 1920×1080 вписываются без искажений (обрезка по краям).\n"
                             "Новые файлы появляются в списках после кнопки «Обновить списки».",
                  justify="left").pack(anchor="w")

    # ------------------------------------------------------------------ обновление
    def refresh(self):
        self._loading = True
        try:
            reload_themes()
            if self.app.theme_name in THEMES:
                self.app.theme = THEMES[self.app.theme_name]
                self.app._apply_theme()
            self._refresh_selection_color()
            self.app._rebuild_theme_menu()
            self.theme_files = sorted(THEMES, key=lambda n: theme_title(n).lower())
            self.theme_list.delete(0, "end")
            for name in self.theme_files:
                self.theme_list.insert("end", theme_title(name))
            if self.app.theme_name in self.theme_files:
                idx = self.theme_files.index(self.app.theme_name)
                self.theme_list.selection_set(idx)
                self.theme_list.activate(idx)
                self._render_theme_preview(self.app.theme_name)

            self.bg_files = self.app.background_files()
            self.app._rebuild_background_menu()
            self.bg_list.delete(0, "end")
            current = self.app.bg_path
            for path in self.bg_files:
                self.bg_list.insert("end", path.name)
                if current is not None and path.resolve() == current.resolve():
                    self.bg_list.selection_set("end")
                    self._render_bg_preview(path)
            if not self.bg_files:
                self.bg_info.set("Папка пуста. Положите сюда PNG/JPG (1920×1080).")
        finally:
            self._loading = False

    def _render_theme_preview(self, name: str):
        theme = THEMES.get(name)
        if not theme:
            return
        self.theme_preview_root.configure(bg=theme["bg"])
        self.theme_preview.configure(bg=theme["bg"])
        for child in self.theme_preview.winfo_children():
            child.destroy()
        ui_name = self.app.ui_font.cget("family")
        code_name = self.app.code_font.cget("family")
        tk.Label(self.theme_preview, text=theme_title(name), bg=theme["bg"], fg=theme["fg"],
                 font=(ui_name, 11, "bold")).pack(anchor="w", pady=(0, 8))
        tk.Label(self.theme_preview, text="def hello():\n    print('Привет!')  # тема",
                 justify="left", bg=theme["bg"], fg=theme["fg"],
                 font=(code_name, 10)).pack(anchor="w", pady=(0, 10))
        for key in ("bg", "gutter_bg", "sel_bg", "kw", "str", "comment", "num", "err"):
            row = tk.Frame(self.theme_preview, bg=theme["bg"])
            row.pack(fill="x", pady=1)
            tk.Label(row, text=key, width=10, anchor="w", bg=theme["bg"],
                     fg=theme["fg"]).pack(side="left")
            tk.Label(row, text=theme[key], bg=theme[key], fg=contrast_color(theme[key]),
                     width=12, relief="ridge").pack(side="left", fill="x", expand=True)

    def _render_bg_preview(self, path: Path):
        if Image is None or ImageTk is None:
            self.bg_info.set(path.name)
            return
        try:
            image = Image.open(path).convert("RGB")
            width, height = image.size
            thumb = image.copy()
            thumb.thumbnail((230, 150))
            self.preview_photo = ImageTk.PhotoImage(thumb)
            self.bg_preview_label.configure(image=self.preview_photo, text="")
            self.bg_info.set(f"{path.name}\n{width}×{height}, {path.stat().st_size // 1024} КБ\n"
                             "Без искажений, обрезка по краям.")
        except OSError as exc:
            self.bg_info.set(str(exc))

    # ------------------------------------------------------------------ действия
    def _on_theme_select(self, event=None):
        if self._loading:
            return
        selection = self.theme_list.curselection()
        if not selection:
            return
        name = self.theme_files[selection[0]]
        self.app.set_theme(name)
        self._render_theme_preview(name)

    def _on_bg_select(self, event=None):
        if self._loading:
            return
        selection = self.bg_list.curselection()
        if not selection:
            return
        path = self.bg_files[selection[0]]
        self.app.apply_background(path)
        self._render_bg_preview(path)

    def _set_font_size(self, value):
        size = max(8, min(28, int(round(float(value)))))
        if size == self.app.code_font.cget("size"):
            return
        self.app.code_font.configure(size=size)
        self.app.settings["font_size"] = size
        save_settings(self.app.settings)
        for tab in self.app.tabs:
            tab.refresh(force=True)

    def _set_font_family(self, event=None):
        family = self.font_var.get()
        if not family or family == self.app.code_font.cget("family"):
            return
        self.app.code_font.configure(family=family)
        self.app.console_font.configure(family=family)
        self.app.settings["code_font"] = family
        save_settings(self.app.settings)
        for tab in self.app.tabs:
            tab.refresh(force=True)

    def _set_blur(self, value):
        blur = max(0, min(30, int(round(float(value)))))
        if blur == self.app.bg_blur:
            return
        self.app.bg_blur = blur
        self.app.settings["background_blur"] = blur
        save_settings(self.app.settings)
        self.app._schedule_screen()

    def _refresh_selection_color(self):
        color = self.app.settings.get("selection_color")
        shown = color or self.app.theme["sel_bg"]
        if hasattr(self, "sel_swatch") and self.sel_swatch.winfo_exists():
            self.sel_swatch.configure(bg=shown)
        if hasattr(self, "sel_value") and self.sel_value.winfo_exists():
            self.sel_value.configure(text=shown + (" (свой)" if color else " (из темы)"))

    def _choose_selection_color(self):
        initial = self.app.settings.get("selection_color") or self.app.theme["sel_bg"]
        chosen = colorchooser.askcolor(color=initial, title="Цвет выделения")
        if chosen and chosen[1]:
            self.app.set_selection_color(chosen[1])
            self._refresh_selection_color()

    def _reset_selection_color(self):
        self.app.set_selection_color(None)
        self._refresh_selection_color()

    def _add_background(self):
        if Image is None:
            messagebox.showinfo(APP_NAME, "Для фонов нужен Pillow: pip install pillow")
            return
        patterns = " ".join("*" + ext for ext in BACKGROUND_EXTENSIONS)
        filename = filedialog.askopenfilename(
            title="Добавить фон в папку backgrounds",
            filetypes=[("Картинки", patterns), ("Все файлы", "*.*")],
        )
        if not filename:
            return
        source = Path(filename)
        destination = BACKGROUND_DIR / source.name
        try:
            BACKGROUND_DIR.mkdir(exist_ok=True)
            if destination.exists() and not messagebox.askyesno(
                APP_NAME, f"Файл «{destination.name}» уже есть. Заменить?"
            ):
                return
            if destination.resolve() != source.resolve():
                shutil.copy2(source, destination)
        except OSError as exc:
            messagebox.showerror(APP_NAME, str(exc))
            return
        self.refresh()
        for i, path in enumerate(self.bg_files):
            if path == destination:
                self.bg_list.selection_clear(0, "end")
                self.bg_list.selection_set(i)
                self.app.apply_background(path)
                self._render_bg_preview(path)
                break

    def _reset_background(self):
        self.app.apply_background(None)
        self.bg_list.selection_clear(0, "end")
        self.preview_photo = None
        self.bg_preview_label.configure(image="", text="Выберите картинку")
        self.bg_info.set("Фон выключен.")

    def destroy(self):
        for callback in (self.app._rebuild_theme_menu, self.app._rebuild_background_menu):
            try:
                callback()
            except (tk.TclError, AttributeError):
                pass
        if self.app.settings_window is self:
            self.app.settings_window = None
        try:
            super().destroy()
        except tk.TclError:
            pass


class BackgroundDialog(tk.Toplevel):
    """Галерея картинок из папки backgrounds."""

    def __init__(self, app: PyCodeApp):
        super().__init__(app.root)
        self.app = app
        self.title("Фон редактора")
        self.geometry("560x400")
        self.resizable(False, False)
        self.transient(app.root)
        self.grab_set()

        left = ttk.Frame(self, padding=8)
        left.pack(side="left", fill="both", expand=True)
        ttk.Label(left, text="Картинки из папки backgrounds:").pack(anchor="w")
        self.listbox = tk.Listbox(left, height=12, exportselection=False)
        self.listbox.pack(side="left", fill="both", expand=True, pady=(4, 0))
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.listbox.yview)
        scroll.pack(side="right", fill="y", pady=(4, 0))
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.bind("<<ListboxSelect>>", self._on_select)
        self.listbox.bind("<Double-Button-1>", lambda e: self._apply_and_close())

        right = ttk.Frame(self, padding=8)
        right.pack(side="right", fill="y")
        self.preview_label = ttk.Label(right, text="Выберите картинку")
        self.preview_label.pack()
        self.info_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.info_var, wraplength=190).pack(pady=6)

        buttons = ttk.Frame(self, padding=(8, 8))
        buttons.pack(side="bottom", fill="x")
        ttk.Button(buttons, text="Применить", command=self._apply_and_close).pack(side="left", padx=4)
        ttk.Button(buttons, text="Выключить фон", command=self._disable).pack(side="left", padx=4)
        ttk.Button(buttons, text="Обновить", command=self._refresh).pack(side="left", padx=4)
        ttk.Button(buttons, text="Открыть папку", command=app.open_backgrounds_folder).pack(side="left", padx=4)
        ttk.Button(buttons, text="Закрыть", command=self.destroy).pack(side="right", padx=4)

        self.files = []
        self.preview_photo = None
        self._refresh()
        if not self.files:
            self.info_var.set("Папка пуста. Положите сюда PNG/JPG и нажмите «Обновить».")
        self.listbox.focus_set()

    def _refresh(self):
        current = self._selected_path()
        self.files = self.app.background_files()
        self.listbox.delete(0, "end")
        for path in self.files:
            self.listbox.insert("end", path.name)
        for i, path in enumerate(self.files):
            if current is not None and path == current:
                self.listbox.selection_set(i)
                self._preview(path)
                break

    def _selected_path(self):
        selection = self.listbox.curselection()
        if not selection:
            return None
        return self.files[selection[0]]

    def _on_select(self, event=None):
        path = self._selected_path()
        if path:
            self._preview(path)

    def _preview(self, path):
        try:
            image = Image.open(path).convert("RGB")
            image.thumbnail((240, 180))
            self.preview_photo = ImageTk.PhotoImage(image)
            self.preview_label.configure(image=self.preview_photo, text="")
            self.info_var.set(f"{path.name}\n{path.stat().st_size // 1024} КБ")
        except OSError as exc:
            self.info_var.set(str(exc))

    def _apply_and_close(self):
        path = self._selected_path()
        if path:
            self.app.apply_background(path)
            self.destroy()

    def _disable(self):
        self.app.apply_background(None)
        self.destroy()


def report_error(exc_type, exc_value, exc_tb):
    """Показываем ошибку даже при запуске через pythonw (без консоли)."""
    log_path = Path(__file__).with_name("error.log")
    try:
        log_path.write_text(
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),
            encoding="utf-8",
        )
        message = f"Произошла ошибка. Подробности в файле:\n{log_path}"
    except OSError:
        message = f"Произошла ошибка:\n{exc_value}"
    try:
        messagebox.showerror(APP_NAME, message)
    except Exception:
        pass


def main():
    try:
        root = tk.Tk()
        icon_path = Path(__file__).with_name("PyCode.ico")
        if icon_path.exists():
            try:
                root.iconbitmap(str(icon_path))
            except tk.TclError:
                pass
        root.report_callback_exception = report_error
        PyCodeApp(root)
        root.mainloop()
    except Exception:
        report_error(*sys.exc_info())


if __name__ == "__main__":
    main()
