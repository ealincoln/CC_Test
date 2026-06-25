#!/usr/bin/env python3
"""番茄钟 - Pomodoro Timer (GTK3, CSS-only, no Cairo)"""

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib

import subprocess
import os

MODES = {
    "work":        {"label": "专注",   "color": "#FF6B6B"},
    "short_break": {"label": "短休息", "color": "#4ECDC4"},
    "long_break":  {"label": "长休息", "color": "#45B7D1"},
}

BASE_CSS = b"""
window { background-color: #1A1A2E; }
button { border-radius: 6px; border: none; }
button:focus { box-shadow: none; }
entry  { background-color: #252540; color: #FFFFFF;
         border-radius: 6px; border: 1px solid #333355; padding: 4px 8px; }
progressbar trough { border-radius: 8px; background-color: #252540; min-height: 12px; }
progressbar progress { border-radius: 8px; min-height: 12px; }
"""


# ── Settings ──────────────────────────────────────────────────────────────────
class Settings:
    def __init__(self):
        self.work_min        = 25
        self.short_break_min = 5
        self.long_break_min  = 15
        self.cycle_len       = 4

    def seconds(self, mode):
        return {"work": self.work_min,
                "short_break": self.short_break_min,
                "long_break": self.long_break_min}[mode] * 60


# ── Settings Dialog ───────────────────────────────────────────────────────────
class SettingsDialog(Gtk.Dialog):
    def __init__(self, parent, settings):
        super().__init__(title="设置", transient_for=parent, modal=True)
        self.set_default_size(320, 300)
        self.settings = settings

        box = self.get_content_area()
        box.set_margin_top(20)
        box.set_margin_bottom(10)
        box.set_margin_start(30)
        box.set_margin_end(30)
        box.set_spacing(0)

        hdr = Gtk.Label()
        hdr.set_markup('<span font="16" weight="bold" foreground="#FFFFFF">⚙  设置</span>')
        hdr.set_margin_bottom(20)
        box.pack_start(hdr, False, False, 0)

        grid = Gtk.Grid()
        grid.set_column_spacing(20)
        grid.set_row_spacing(14)
        box.pack_start(grid, True, True, 0)

        self.entries = {}
        fields = [
            ("work_min",        "专注时长（分钟）",     settings.work_min),
            ("short_break_min", "短休息时长（分钟）",   settings.short_break_min),
            ("long_break_min",  "长休息时长（分钟）",   settings.long_break_min),
            ("cycle_len",       "长休息间隔（番茄数）", settings.cycle_len),
        ]
        for row, (key, label, value) in enumerate(fields):
            lbl = Gtk.Label()
            lbl.set_markup(f'<span foreground="#AAAACC">{label}</span>')
            lbl.set_halign(Gtk.Align.START)
            grid.attach(lbl, 0, row, 1, 1)

            entry = Gtk.Entry()
            entry.set_text(str(value))
            entry.set_width_chars(5)
            entry.set_max_width_chars(5)
            entry.set_alignment(0.5)
            grid.attach(entry, 1, row, 1, 1)
            self.entries[key] = entry

        save = Gtk.Button(label="保存")
        save.set_margin_top(20)
        save.connect("clicked", self._on_save)
        p = Gtk.CssProvider()
        p.load_from_data(b"button { background: #FF6B6B; color: white; font-size: 13px; padding: 8px; border-radius: 8px; }")
        save.get_style_context().add_provider(p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        box.pack_start(save, False, False, 0)

        self.show_all()

    def _on_save(self, _btn):
        try:
            self.settings.work_min        = max(1, int(self.entries["work_min"].get_text()))
            self.settings.short_break_min = max(1, int(self.entries["short_break_min"].get_text()))
            self.settings.long_break_min  = max(1, int(self.entries["long_break_min"].get_text()))
            self.settings.cycle_len       = max(1, int(self.entries["cycle_len"].get_text()))
        except ValueError:
            pass
        self.response(Gtk.ResponseType.OK)


# ── Main Window ───────────────────────────────────────────────────────────────
class PomodoroWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="🍅 番茄钟")
        self.set_default_size(360, 580)
        self.set_resizable(False)
        self.set_position(Gtk.WindowPosition.CENTER)

        provider = Gtk.CssProvider()
        provider.load_from_data(BASE_CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self.settings     = Settings()
        self.mode         = "work"
        self.is_running   = False
        self.session_count = 0
        self.current_time  = self.settings.seconds("work")
        self.total_time    = self.settings.seconds("work")
        self._timer_id     = None
        self._saved_times  = {mode: self.settings.seconds(mode) for mode in MODES}

        self._build_ui()
        self._refresh_ui()

    # ── CSS helper ────────────────────────────────────────────────────────────
    def _css(self, widget, css_str):
        wid = id(widget)
        if wid not in self.__dict__.setdefault("_css_map", {}):
            p = Gtk.CssProvider()
            self._css_map[wid] = p
            widget.get_style_context().add_provider(
                p, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._css_map[wid].load_from_data(css_str.encode())

    # ── Build UI ──────────────────────────────────────────────────────────────
    def _build_ui(self):
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_margin_top(16)
        outer.set_margin_bottom(24)
        outer.set_margin_start(24)
        outer.set_margin_end(24)
        self.add(outer)

        # Top bar
        topbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        outer.pack_start(topbar, False, False, 0)

        title = Gtk.Label()
        title.set_markup('<span font="18" weight="bold" foreground="#FFFFFF">🍅 番茄钟</span>')
        title.set_halign(Gtk.Align.START)
        topbar.pack_start(title, True, True, 0)

        gear = Gtk.Button(label="⚙")
        gear.set_relief(Gtk.ReliefStyle.NONE)
        gear.connect("clicked", self._open_settings)
        self._css(gear, "button { color: #888899; background: transparent; font-size: 17px; }")
        topbar.pack_end(gear, False, False, 0)

        # Mode tabs
        tabs = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        tabs.set_margin_top(16)
        tabs.set_halign(Gtk.Align.CENTER)
        outer.pack_start(tabs, False, False, 0)

        self.tab_btns = {}
        for mode, info in MODES.items():
            btn = Gtk.Button(label=info["label"])
            btn.connect("clicked", self._on_tab, mode)
            tabs.pack_start(btn, False, False, 0)
            self.tab_btns[mode] = btn

        # Timer circle (CSS border-radius fakes a ring)
        circle_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        circle_wrap.set_halign(Gtk.Align.CENTER)
        circle_wrap.set_margin_top(22)
        outer.pack_start(circle_wrap, False, False, 0)

        self.circle = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.circle.set_size_request(240, 240)
        self.circle.set_halign(Gtk.Align.CENTER)
        self.circle.set_valign(Gtk.Align.CENTER)
        circle_wrap.pack_start(self.circle, False, False, 0)

        self.time_lbl = Gtk.Label()
        self.time_lbl.set_halign(Gtk.Align.CENTER)
        self.time_lbl.set_valign(Gtk.Align.CENTER)
        self.circle.pack_start(self.time_lbl, True, True, 0)

        self.mode_lbl = Gtk.Label()
        self.mode_lbl.set_halign(Gtk.Align.CENTER)
        self.mode_lbl.set_margin_bottom(24)
        self.circle.pack_start(self.mode_lbl, False, False, 0)

        # Progress bar
        self.pbar = Gtk.ProgressBar()
        self.pbar.set_margin_top(18)
        self.pbar.set_fraction(1.0)
        outer.pack_start(self.pbar, False, False, 0)

        # Status
        self.status_lbl = Gtk.Label()
        self.status_lbl.set_markup('<span foreground="#888899">准备好了吗？</span>')
        self.status_lbl.set_margin_top(12)
        outer.pack_start(self.status_lbl, False, False, 0)

        # Session dots
        self.dots_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.dots_box.set_halign(Gtk.Align.CENTER)
        self.dots_box.set_margin_top(10)
        outer.pack_start(self.dots_box, False, False, 0)
        self.dot_labels = []

        # Controls
        ctrl = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        ctrl.set_halign(Gtk.Align.CENTER)
        ctrl.set_margin_top(20)
        outer.pack_start(ctrl, False, False, 0)

        skip = Gtk.Button(label="⏭")
        skip.set_relief(Gtk.ReliefStyle.NONE)
        skip.connect("clicked", self._on_skip)
        self._css(skip, "button { color: #666688; background: transparent; font-size: 20px; }")
        ctrl.pack_start(skip, False, False, 0)

        self.start_btn = Gtk.Button(label="开始")
        self.start_btn.set_size_request(130, 44)
        self.start_btn.connect("clicked", self._on_toggle)
        ctrl.pack_start(self.start_btn, False, False, 0)

        reset = Gtk.Button(label="↺")
        reset.set_relief(Gtk.ReliefStyle.NONE)
        reset.connect("clicked", self._on_reset)
        self._css(reset, "button { color: #666688; background: transparent; font-size: 20px; }")
        ctrl.pack_start(reset, False, False, 0)

        self.show_all()

    # ── Refresh ───────────────────────────────────────────────────────────────
    def _refresh_ui(self):
        color = MODES[self.mode]["color"]
        mins  = self.current_time // 60
        secs  = self.current_time % 60

        # Circle border
        self._css(self.circle,
            f"box {{ border-radius: 999px; border: 12px solid {color}; }}")

        # Time label
        self.time_lbl.set_markup(
            f'<span font="46" weight="bold" foreground="#FFFFFF">{mins:02d}:{secs:02d}</span>')

        # Mode label inside circle
        self.mode_lbl.set_markup(
            f'<span font="14" foreground="{color}">{MODES[self.mode]["label"]}</span>')

        # Progress bar
        frac = self.current_time / self.total_time if self.total_time else 0
        self.pbar.set_fraction(frac)
        self._css(self.pbar,
            f"progressbar progress {{ background-color: {color}; border-radius: 8px; }}")

        # Tab buttons
        for mode, btn in self.tab_btns.items():
            c = MODES[mode]["color"]
            if mode == self.mode:
                self._css(btn,
                    f"button {{ background: {c}; color: white; "
                    f"font-size: 12px; padding: 6px 14px; border-radius: 6px; }}")
            else:
                self._css(btn,
                    "button { background: #252540; color: #666688; "
                    "font-size: 12px; padding: 6px 14px; border-radius: 6px; }")

        # Start button
        lbl = "暂停" if self.is_running else (
              "继续" if self.current_time < self.total_time else "开始")
        self.start_btn.set_label(lbl)
        self._css(self.start_btn,
            f"button {{ background: {color}; color: white; "
            f"font-size: 15px; font-weight: bold; border-radius: 8px; }}")

        # Session dots
        self._update_dots()

        # Window title
        self.set_title(f"{mins:02d}:{secs:02d} · {MODES[self.mode]['label']} | 番茄钟")

    def _update_dots(self):
        n = self.settings.cycle_len

        # Rebuild label list if count changed
        if len(self.dot_labels) != n:
            for child in self.dots_box.get_children():
                self.dots_box.remove(child)
            self.dot_labels = []
            for _ in range(n):
                lbl = Gtk.Label()
                self.dots_box.pack_start(lbl, False, False, 0)
                self.dot_labels.append(lbl)
            self.dots_box.show_all()

        filled = self.session_count % n
        color  = MODES["work"]["color"]
        for i, lbl in enumerate(self.dot_labels):
            c = color if i < filled else "#333355"
            lbl.set_markup(f'<span font="18" foreground="{c}">●</span>')

    def _set_status(self, text, dim=True):
        c = "#888899" if dim else "#CCCCDD"
        self.status_lbl.set_markup(f'<span foreground="{c}">{text}</span>')

    # ── Timer ─────────────────────────────────────────────────────────────────
    def _on_toggle(self, _btn):
        if self.is_running:
            self.is_running = False
            self._stop_timer()
            self._set_status("已暂停")
        else:
            self.is_running = True
            self._start_timer()
            if self.mode == "work":
                self._set_status(f"第 {self.session_count + 1} 个番茄进行中…", dim=False)
            else:
                self._set_status("休息中…", dim=False)
        self._refresh_ui()

    def _start_timer(self):
        if self._timer_id is None:
            self._timer_id = GLib.timeout_add(1000, self._tick)

    def _stop_timer(self):
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

    def _tick(self):
        if not self.is_running:
            self._timer_id = None
            return False
        if self.current_time > 0:
            self.current_time -= 1
            self._refresh_ui()
            return True
        self._timer_id = None
        self._on_complete()
        return False

    def _on_complete(self):
        self.is_running = False
        self._play_sound()
        self._notify()
        if self.mode == "work":
            self.session_count += 1
            if self.session_count % self.settings.cycle_len == 0:
                self._set_status(f"🎉 完成 {self.session_count} 个番茄！去长休息吧～")
                self._switch_mode("long_break")
            else:
                rem = self.settings.cycle_len - self.session_count % self.settings.cycle_len
                self._set_status(f"✓ 棒！再 {rem} 个番茄就可以长休息啦")
                self._switch_mode("short_break")
        else:
            self._set_status("休息结束，继续加油！")
            self._switch_mode("work")

    def _switch_mode(self, mode):
        """Auto-switch after completion: always start the new mode fresh."""
        self._stop_timer()
        self.is_running          = False
        self.mode                = mode
        self.current_time        = self.settings.seconds(mode)
        self.total_time          = self.current_time
        self._saved_times[mode]  = self.current_time
        self._refresh_ui()

    def _on_tab(self, _btn, mode):
        """Manual tab switch: preserve each mode's remaining time."""
        if mode == self.mode:
            return
        self._saved_times[self.mode] = self.current_time
        self._stop_timer()
        self.is_running   = False
        self.mode         = mode
        self.total_time   = self.settings.seconds(mode)
        self.current_time = self._saved_times[mode]
        if self.current_time < self.total_time:
            self._set_status("已暂停")
        else:
            self._set_status("准备好了吗？")
        self._refresh_ui()

    def _on_reset(self, _btn):
        self._stop_timer()
        self.is_running          = False
        self.current_time        = self.settings.seconds(self.mode)
        self.total_time          = self.current_time
        self._saved_times[self.mode] = self.current_time
        self._set_status("准备好了吗？")
        self._refresh_ui()

    def _on_skip(self, _btn):
        self._stop_timer()
        self.is_running = False
        if self.mode == "work":
            self.session_count += 1
            if self.session_count % self.settings.cycle_len == 0:
                self._switch_mode("long_break")
            else:
                self._switch_mode("short_break")
        else:
            self._switch_mode("work")

    def _open_settings(self, _btn):
        dlg = SettingsDialog(self, self.settings)
        dlg.run()
        dlg.destroy()
        self._saved_times = {mode: self.settings.seconds(mode) for mode in MODES}
        self._switch_mode(self.mode)

    # ── Sound & notify ────────────────────────────────────────────────────────
    def _play_sound(self):
        for path in ["/usr/share/sounds/freedesktop/stereo/complete.oga",
                     "/usr/share/sounds/freedesktop/stereo/bell.oga",
                     "/usr/share/sounds/ubuntu/stereo/bell.ogg"]:
            if os.path.exists(path):
                try:
                    subprocess.Popen(["paplay", path],
                                     stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
                    return
                except FileNotFoundError:
                    pass
        try:
            Gdk.Display.get_default().beep()
        except Exception:
            pass

    def _notify(self):
        title = "番茄完成 🍅" if self.mode == "work" else "休息结束 💪"
        body  = (f"已完成 {self.session_count + 1} 个番茄，休息一下吧！"
                 if self.mode == "work" else "休息时间到！继续专注吧。")
        try:
            subprocess.Popen(["notify-send", title, body,
                              "--icon=appointment", "--urgency=normal"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception:
            pass


# ── Entry ─────────────────────────────────────────────────────────────────────
def main():
    win = PomodoroWindow()
    win.connect("destroy", Gtk.main_quit)
    Gtk.main()


if __name__ == "__main__":
    main()
