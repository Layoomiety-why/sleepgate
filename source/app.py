from __future__ import annotations

import argparse
import copy
import ctypes
import json
import math
import os
import queue
from pathlib import Path
import sys
import traceback
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox
from tktimepicker import SpinTimePickerModern, constants as time_constants

from core import VERSION, Engine, DEFAULTS, generate_password, hash_password, verify_password, next_start, reminder_start, minutes, validate_times
from platform_windows import APP_USER_MODEL_ID, KeyboardGuard, SingleInstance, TrayIcon, desktop_layout, monitors, position_overlay, set_autostart, set_app_identity, window_app_identity, protect_password, unprotect_password

BG = '#f2f5f3'
PAPER = '#ffffff'
INK = '#173c33'
MUTED = '#67766f'
GREEN = '#326a56'
DARK = '#142d28'
PALE = '#e8f0eb'
INPUT_BG = '#f5f9f6'
FONT = 'Microsoft YaHei UI'

def setup_dpi():
    try:
        if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        pass

def default_directory():
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local'))) / 'SleepGate'

def format_duration(seconds):
    seconds = max(0, math.ceil(seconds))
    return f'{seconds // 60:02d}:{seconds % 60:02d}'


class TimePicker(tk.Toplevel):
    def __init__(self, parent, value, caption, scale):
        super().__init__(parent)
        self.withdraw()
        self.result = None
        self.title('选择' + caption)
        self.transient(parent)
        self.resizable(False, False)
        self.configure(bg=BG)
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        px = lambda number: round(number * scale)
        title = tk.Label(self, text='选择' + caption, font=(FONT, 18, 'bold'), fg=INK, bg=BG)
        title.pack(anchor='w', padx=px(26), pady=(px(22), px(6)))
        tk.Label(self, text='24 小时制 · 用加减按钮、滚轮或上下键调整', font=(FONT, 9), fg=MUTED, bg=BG).pack(anchor='w', padx=px(26))
        self.preview_label = tk.Label(self, font=(FONT, 11), fg=GREEN, bg=BG)
        self.picker = SpinTimePickerModern(self)
        self.picker.configure(bg=BG)
        self.picker.addAll(time_constants.HOURS24)
        # Keep upstream's value/selection behavior behind this small adapter.
        self.hour_field, self.minute_field = self.picker._24HrsTime, self.picker._minutes
        for field in (self.hour_field, self.minute_field, self.picker._separator):
            field.pack_forget()
        self.adjust_buttons = {}
        for column, heading, field in ((0, '小时', self.hour_field), (2, '分钟', self.minute_field)):
            card = ttk.Frame(self.picker, style='TimeCard.TFrame', padding=px(18))
            card.grid(row=0, column=column, sticky='nsew')
            tk.Label(card, text=heading, font=(FONT, 10), fg=MUTED, bg=PALE).pack()
            field.configure(font=(FONT, 34, 'bold'), bg=PALE, fg=GREEN, width=3, pady=px(10),
                            hoverbg=PALE, hovercolor=GREEN, clickedbg=PALE, clickedcolor=GREEN,
                            takefocus=True, cursor='hand2')
            field.setDefault()
            field.pack(in_=card)
            field.lift()
            controls = tk.Frame(card, bg=PALE)
            controls.pack(pady=(px(4), 0))
            for text, amount in (('−', -1), ('+', 1)):
                button = ttk.Button(controls, text=text, width=3, style='TimeControl.Secondary.TButton',
                                    command=lambda widget=field, delta=amount: self.step(widget, delta))
                button.pack(side='left', padx=px(3))
                self.adjust_buttons[(column // 2, amount)] = button
            field.bind('<<valueChanged>>', lambda event: self.update_preview(), add='+')
            field.bind('<MouseWheel>', lambda event, widget=field: self.wheel(widget, event.delta))
            field.bind('<Up>', lambda event, widget=field: self.step(widget, 1))
            field.bind('<Down>', lambda event, widget=field: self.step(widget, -1))
            field.unbind('<KeyRelease>')
            field.bind('<FocusIn>', lambda event, panel=card: panel.state(['focus']), add='+')
            field.bind('<FocusOut>', lambda event, panel=card: panel.state(['!focus']), add='+')
        self.picker._separator.configure(font=(FONT, 24), bg=BG, fg=MUTED, padx=px(10))
        self.picker._separator.grid(row=0, column=1)
        self.picker.pack(padx=px(26), pady=(px(24), px(16)))
        self.preview_label.pack()
        total = minutes(value)
        self.select(self.hour_field, total // 60)
        self.select(self.minute_field, total % 60)
        self.update_preview()
        tk.Label(self, text='00:00 是午夜，12:00 是中午。', font=(FONT, 9), fg=MUTED, bg=BG).pack(anchor='w', padx=px(26), pady=px(14))
        actions = tk.Frame(self, bg=BG)
        actions.pack(fill='x', padx=px(26), pady=(0, px(22)))
        ttk.Button(actions, text='确定时间', style='Primary.TButton', cursor='hand2', command=self.confirm).pack(side='right')
        ttk.Button(actions, text='取消', style='Secondary.TButton', cursor='hand2', command=self.cancel).pack(side='right', padx=px(10))
        self.bind('<Escape>', lambda event: self.cancel())
        self.bind('<Return>', lambda event: self.confirm())
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        _, (left, top, available_width, available_height) = desktop_layout()
        x = max(left, min(parent.winfo_rootx() + (parent.winfo_width() - width) // 2, left + available_width - width))
        y = max(top, min(parent.winfo_rooty() + (parent.winfo_height() - height) // 2, top + available_height - height))
        self.geometry(f'{width}x{height}{x:+d}{y:+d}')

    def select(self, widget, index):
        widget.setValue(index)

    def step(self, widget, amount):
        limit = 24 if widget is self.hour_field else 60
        self.select(widget, (int(widget.value()) + amount) % limit)
        self.update_preview()
        widget.focus_set()
        return 'break'

    def wheel(self, widget, delta):
        if delta:
            self.step(widget, int(delta / 120) or (1 if delta > 0 else -1))
        return 'break'

    def value(self):
        return f'{self.picker.hours():02d}:{self.picker.minutes():02d}'

    def update_preview(self):
        hour = self.picker.hours()
        self.hour_field.configure(text=f'{hour:02d}')
        self.minute_field.configure(text=f'{self.picker.minutes():02d}')
        period = '午夜' if hour == 0 else '中午' if hour == 12 else '凌晨' if hour < 6 else '上午' if hour < 12 else '下午' if hour < 18 else '晚上'
        self.preview_label.configure(text=self.value() + ' · ' + period)

    def show(self):
        self.deiconify()
        self.wait_visibility()
        self.grab_set()
        self.hour_field.focus_set()
        self.wait_window()
        return self.result

    def confirm(self):
        self.result = self.value()
        self.cancel()

    def cancel(self):
        self.grab_release()
        self.destroy()


class PasswordInput(ttk.Frame):
    """Visible, wrapping input with the Entry operations used by the lock UI."""
    def __init__(self, parent, scale, on_submit, min_rows=1, style='PasswordCard.TFrame'):
        self.px = lambda value: round(value * scale)
        super().__init__(parent, style=style, padding=self.px(16))
        self.pack_propagate(False)
        self.on_submit = on_submit
        self.min_rows = min_rows
        self.password_font = tkfont.Font(root=self, family='Consolas', size=12)
        self.reflow_job = None
        self.text = tk.Text(self, font=self.password_font, bg=INPUT_BG, fg=INK,
                            insertbackground=GREEN, selectbackground=GREEN, selectforeground='white',
                            wrap='char', height=1, width=1, borderwidth=0, highlightthickness=0,
                            padx=0, pady=0, undo=True)
        self.counter = tk.Label(self, text='已输入 0 位', font=(FONT, 9), bg=INPUT_BG, fg=MUTED, anchor='w')
        self.counter.pack(side='bottom', fill='x', pady=(self.px(8), 0))
        self.text.pack(side='top', fill='both', expand=True)
        self.text.bind('<<Modified>>', self.changed)
        self.text.bind('<Configure>', self.schedule_reflow)
        self.text.bind('<FocusIn>', lambda event: self.state(['focus']))
        self.text.bind('<FocusOut>', lambda event: self.state(['!focus']))
        self.text.bind('<Return>', self.submit)
        self.text.bind('<KP_Enter>', self.submit)
        self.text.bind('<Control-a>', self.select_all)
        self.text.bind('<Control-A>', self.select_all)
        self.bind('<Destroy>', self.destroyed, add='+')
        self.configure(height=min_rows * self.password_font.metrics('linespace') + self.counter.winfo_reqheight() + self.px(40))

    def index(self, index):
        return 'end-1c' if index == 'end' else f'1.0+{int(index)}c'

    def get(self):
        return self.text.get('1.0', 'end-1c')

    def insert(self, index, value):
        self.text.insert(self.index(index), value)

    def delete(self, first, last=None):
        self.text.delete(self.index(first), 'end' if last == 'end' else (self.index(last) if last is not None else None))
        if not self.get():
            self.text.edit_reset()

    def focus_set(self):
        self.text.focus_set()

    def focus_force(self):
        self.text.focus_force()

    def event_generate(self, sequence, **kwargs):
        return self.text.event_generate(sequence, **kwargs)

    def select_all(self, event=None):
        self.text.tag_add('sel', '1.0', 'end-1c')
        self.text.mark_set('insert', 'end-1c')
        return 'break'

    def submit(self, event=None):
        self.on_submit(self)
        return 'break'

    def changed(self, event=None):
        if self.text.edit_modified():
            self.text.edit_modified(False)
            self.counter.configure(text=f'已输入 {len(self.get())} 位')
            self.schedule_reflow()

    def schedule_reflow(self, event=None):
        if self.reflow_job is None:
            self.reflow_job = self.after_idle(self.reflow)

    def reflow(self):
        self.reflow_job = None
        width = self.text.winfo_width()
        if width <= 1:
            return
        # Wrapping is visual; the original string is passed to authentication.
        lines = self.text.count('1.0', 'end-1c', 'displaylines') or (0,)
        capacity = max(1, width // self.password_font.measure('M'))
        max_rows = max(3, math.ceil(64 / capacity))
        rows = max(self.min_rows, min(max_rows, lines[0] + 1))
        height = rows * self.password_font.metrics('linespace') + self.counter.winfo_reqheight() + self.px(40)
        if self.winfo_reqheight() != height:
            self.configure(height=height)
        if len(self.get()) <= 64:
            self.text.yview_moveto(0)

    def destroyed(self, event):
        if event.widget is self and self.reflow_job is not None:
            self.after_cancel(self.reflow_job)
            self.reflow_job = None


class SaveConfirmation(tk.Toplevel):
    """Require a matching backed-up password before enabling a schedule."""
    def __init__(self, parent, scale, password_record, require_password=True):
        super().__init__(parent)
        self.withdraw()
        self.parent = parent
        self.result = False
        self.password_record = copy.deepcopy(password_record)
        self.require_password = require_password
        self.entry = None
        self.fit_job = None
        self.title('保存前确认')
        self.transient(parent)
        self.resizable(False, False)
        self.configure(bg=BG)
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        px = lambda value: round(value * scale)

        def label(frame, text, size=10, color=INK, bg=PAPER, bold=False, **kw):
            return tk.Label(frame, text=text, bg=bg, fg=color, font=(FONT, size, 'bold' if bold else 'normal'),
                            justify='left', anchor='w', **kw)

        header = tk.Frame(self, bg=BG)
        header.pack(fill='x', padx=px(28), pady=(px(24), px(18)))
        label(header, '启用之前，先核对口令' if require_password else '保存之前，先留好口令', 18, bg=BG, bold=True).pack(anchor='w')
        label(header, '确认已备份，并核对备份口令后再启用。' if require_password else '本次只保存修改，定时限制继续保持启用。',
              10, MUTED, BG).pack(anchor='w', pady=(px(7), 0))
        card = tk.Frame(self, bg=PAPER, padx=px(22), pady=px(20))
        card.pack(fill='x', padx=px(28))
        label(card, '把口令保存在其他地方', 11, GREEN, bold=True).pack(anchor='w')
        label(card, '可在“应急口令”页查看和复制当前口令，\n保存到手机、密码管理器或其他可找回的位置。',
              9, MUTED).pack(anchor='w', pady=(px(8), px(10)))
        self.backed_up = tk.BooleanVar(value=False)
        ttk.Checkbutton(card, text='我已将本次口令保存到其他位置', variable=self.backed_up, cursor='hand2').pack(anchor='w')
        if require_password:
            label(card, '核对已备份的口令', 10, GREEN, bold=True).pack(anchor='w', pady=(px(18), px(7)))
            label(card, '请从备份位置复制或输入口令，核对一致后才能启用。', 9, MUTED).pack(anchor='w', pady=(0, px(10)))
            self.entry = PasswordInput(card, scale, lambda field: self.confirm(), min_rows=2, style='Paper.PasswordCard.TFrame')
            self.entry.pack(fill='x')
            self.entry.bind('<Configure>', self.schedule_fit, add='+')
        self.error = label(card, '', 9, '#a34435', height=2, wraplength=px(430))
        self.error.pack(fill='x', pady=(px(8), 0))
        actions = tk.Frame(self, bg=BG)
        actions.pack(fill='x', padx=px(28), pady=px(20))
        self.confirm_button = ttk.Button(actions, text='核对并启用' if require_password else '确认并保存', style='Primary.TButton', cursor='hand2', command=self.confirm)
        self.confirm_button.pack(side='right')
        ttk.Button(actions, text='取消', style='Secondary.TButton', cursor='hand2', command=self.cancel).pack(side='right', padx=px(10))
        self.bind('<Escape>', lambda event: self.cancel())
        self.bind('<Return>', lambda event: self.confirm())
        self.bind('<Destroy>', self.cleanup_fit, add='+')
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        _, (left, top, available_width, available_height) = desktop_layout()
        self.available_area = (left, top, available_width, available_height)
        if require_password:
            width = min(max(width, px(560)), available_width - px(40))
        x = max(left, min(parent.winfo_rootx() + (parent.winfo_width() - width) // 2, left + available_width - width))
        y = max(top, min(parent.winfo_rooty() + (parent.winfo_height() - height) // 2, top + available_height - height))
        self.geometry(f'{width}x{height}{x:+d}{y:+d}')

    def schedule_fit(self, event=None):
        if self.fit_job is None:
            self.fit_job = self.after_idle(self.fit_height)

    def fit_height(self):
        self.fit_job = None
        if not self.winfo_ismapped():
            return
        width, height = self.winfo_width(), self.winfo_reqheight()
        left, top, available_width, available_height = self.available_area
        x = max(left, min(self.winfo_x(), left + available_width - width))
        y = max(top, min(self.winfo_y(), top + available_height - height))
        if self.winfo_height() != height:
            self.geometry(f'{width}x{height}{x:+d}{y:+d}')

    def cleanup_fit(self, event=None):
        if (event is None or event.widget is self) and self.fit_job is not None:
            self.after_cancel(self.fit_job)
            self.fit_job = None

    def show(self):
        self.deiconify()
        self.wait_visibility()
        self.grab_set()
        (self.entry if self.require_password else self.confirm_button).focus_set()
        self.wait_window()
        return self.result

    def confirm(self):
        if not self.backed_up.get():
            self.error.configure(text='请先把口令保存在其他位置，并勾选备份确认。')
            return
        if self.require_password:
            value = self.entry.get()
            if not value:
                self.error.configure(text='请输入你备份的应急口令。')
                self.entry.focus_set()
                return
            if not verify_password(value, self.password_record):
                self.error.configure(text='口令不一致，请从备份位置重新复制后核对。')
                self.entry.focus_set()
                return
        self.finish(True)

    def cancel(self):
        self.finish(False)

    def finish(self, result):
        self.result = result
        self.cleanup_fit()
        if self.entry is not None:
            self.entry.delete(0, 'end')
        self.grab_release()
        self.destroy()


class App:
    def __init__(self, root, engine, background=False, safe_test=False, reopen_event=None):
        self.root = root
        self.ui_scale, work_area = desktop_layout()
        # Scale both fonts AND pixel geometry, including padding and illustrations.
        root.tk.call('tk', 'scaling', 96.0 / 72.0 * self.ui_scale)
        self.engine = engine
        self.safe_test = safe_test
        self.closing = False
        self.jobs = set()
        self.notice_jobs = {}
        self.tray = None
        self.events = queue.Queue()
        self.reopen_event = reopen_event
        self.lock_windows = []
        self.lock_status = []
        self.lock_errors = []
        self.lock_entry = None
        self.preview = False
        self._blocked = False
        self._last_warning = None
        self.warning_window = None
        self.warning_start = None
        self.warning_countdown = None
        self.guard = KeyboardGuard(lambda: self._blocked and not self.preview and not self.safe_test)
        self.guard_error = None
        self.last_exception = None
        self.hook_refresh = 0
        self.lock_screens = None
        if not safe_test:
            try:
                self.guard.install()
            except OSError as e:
                self.guard_error = str(e)
        root.title('早睡锁 SleepGate')
        width, height = self.px(1000), self.px(730)
        left, top, available_width, available_height = work_area
        root.geometry(f'{width}x{height}+{left + (available_width-width)//2}+{top + (available_height-height)//2}')
        root.minsize(self.px(920), self.px(690))
        root.configure(bg=BG)
        icon_path = Path(__file__).with_name('icon.ico')
        if icon_path.exists():
            root.iconbitmap(default=str(icon_path))
        root.protocol('WM_DELETE_WINDOW', self.run_background)
        root.report_callback_exception = self.callback_error
        self.configure_styles()
        self.build()
        self.load_form()
        self.taskbar_identity = window_app_identity(root, APP_USER_MODEL_ID)
        if background:
            self.later(100, self.run_background)
        self.later(300, self.tick)
        self.later(150, self.poll_events)

    def later(self, delay, callback):
        def run():
            self.jobs.discard(job)
            if not self.closing:
                callback()
        job = self.root.after(delay, run)
        self.jobs.add(job)
        return job

    def px(self, value):
        if isinstance(value, tuple):
            return tuple(self.px(v) for v in value)
        return round(value * self.ui_scale)

    def configure_styles(self):
        from PIL import Image, ImageDraw, ImageTk

        style = ttk.Style(self.root)
        style.theme_use('clam')
        # Image elements keep a flat, rounded shape in every interaction state.
        # Draw above display resolution so checks and corners stay smooth at DPI scale.
        self.style_images = []
        def asset(size, draw):
            factor = 4
            canvas = Image.new('RGBA', tuple(self.px(v) * factor for v in size))
            draw(ImageDraw.Draw(canvas), lambda v: self.px(v) * factor)
            canvas = canvas.resize(tuple(self.px(v) for v in size), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(canvas, master=self.root)
            self.style_images.append(photo)
            return photo

        def rounded(fill, outline=None):
            return asset((28, 28), lambda d, p: d.rounded_rectangle(
                (p(1), p(1), p(27), p(27)), radius=p(7), fill=fill,
                outline=outline, width=p(1)))

        style.configure('.', font=(FONT, 10), background=BG, foreground=INK)
        style.configure('TNotebook', background=BG, borderwidth=0, tabmargins=self.px((0, 0, 0, 12)))
        tab_idle, tab_selected, tab_hover = rounded(BG), rounded(PALE), rounded('#ecf1ee')
        style.element_create('SleepGate.tab', 'image', tab_idle,
                             ('selected', tab_selected), ('active', tab_hover), border=self.px(8), padding=0, sticky='nsew')
        style.layout('TNotebook.Tab', [('SleepGate.tab', {'sticky': 'nsew', 'children': [
            ('Notebook.padding', {'sticky': 'nsew', 'children': [('Notebook.label', {'sticky': 'nsew'})]})]})])
        style.configure('TNotebook.Tab', padding=self.px((18, 11)), foreground=MUTED, relief='flat', shiftrelief=0)
        style.map('TNotebook.Tab', foreground=[('selected', GREEN), ('active', INK)],
                  padding=[], expand=[('selected', (0, 0, 0, 0))])
        style.layout('TNotebook', [('Notebook.client', {'sticky': 'nswe'})])
        style.configure('TNotebook', bordercolor=PAPER, lightcolor=PAPER, darkcolor=PAPER)
        style.configure('TFrame', background=BG)
        style.configure('Paper.TFrame', background=PAPER)
        def checkbox(selected=False, active=False, focus=False, disabled=False):
            fill = ('#91a49b' if disabled else GREEN) if selected else PAPER
            border = GREEN if active or focus else '#a9bab1'
            def draw(d, p):
                d.rounded_rectangle((p(2), p(2), p(20), p(20)), radius=p(4),
                                    fill=fill, outline=fill if selected else border, width=p(1))
                if selected:
                    d.line([(p(6), p(11)), (p(10), p(15)), (p(16), p(8))],
                           fill='white', width=p(2), joint='curve')
                if focus:
                    d.rounded_rectangle((p(0), p(0), p(22), p(22)), radius=p(6),
                                        outline='#78a28e', width=p(1))
            return asset((29, 23), draw)

        style.element_create('SleepGate.check', 'image', checkbox(),
                             ('disabled', 'selected', checkbox(True, disabled=True)),
                             ('focus', 'selected', checkbox(True, focus=True)),
                             ('focus', checkbox(focus=True)),
                             ('active', 'selected', checkbox(True, active=True)),
                             ('selected', checkbox(True)), ('active', checkbox(active=True)), sticky='w')
        style.layout('TCheckbutton', [('Checkbutton.padding', {'sticky': 'nswe', 'children': [
            ('SleepGate.check', {'side': 'left', 'sticky': 'w'}),
            ('Checkbutton.label', {'side': 'left', 'sticky': 'w'})]})])
        style.configure('TCheckbutton', background=PAPER, padding=self.px((0, 3)), indicatorspace=self.px(8))
        style.map('TCheckbutton', background=[('active', PAPER)], foreground=[('disabled', MUTED)])
        style.configure('TLabel', background=PAPER)
        for field in ('TEntry', 'TSpinbox', 'TCombobox'):
            style.configure(field, fieldbackground='#f8faf9', bordercolor='#d5dfd9',
                            lightcolor='#d5dfd9', darkcolor='#d5dfd9', padding=self.px(8), arrowsize=self.px(14))
            style.map(field, bordercolor=[('focus', GREEN)])
        for name, normal, hover, pressed, foreground in (
                ('Primary', GREEN, '#3c7963', '#285743', 'white'),
                ('Secondary', PALE, '#dce9e0', '#cdded3', INK)):
            element = 'SleepGate.' + name
            style.element_create(element, 'image', rounded(normal),
                                 ('disabled', rounded('#e0e5e2')), ('pressed', rounded(pressed)), ('active', rounded(hover)),
                                 ('focus', rounded(normal, '#78a28e')), border=self.px(8), padding=0, sticky='nsew')
            style.layout(name + '.TButton', [(element, {'sticky': 'nsew', 'children': [
                ('Button.padding', {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nsew'})]})]})])
            style.configure(name + '.TButton', foreground=foreground, padding=self.px((16, 11)),
                            font=(FONT, 10, 'bold' if name == 'Primary' else 'normal'), anchor='center',
                            relief='flat', shiftrelief=0)
            style.map(name + '.TButton', foreground=[('disabled', '#87968e')],
                      background=[('disabled', BG), ('!disabled', BG)])
        for prefix, background in (('Paper', PAPER), ('Lock', DARK)):
            for name in ('Primary', 'Secondary'):
                style.configure(f'{prefix}.{name}.TButton', background=background)
                style.map(f'{prefix}.{name}.TButton', background=[('disabled', background), ('!disabled', background)])
        style.configure('Time.Secondary.TButton', background=PAPER, font=(FONT, 20), padding=self.px((14, 10)))
        style.map('Time.Secondary.TButton', background=[('disabled', PAPER), ('!disabled', PAPER)])
        for name, surrounding, fill in (('TimeCard', BG, PALE), ('PasswordCard', DARK, INPUT_BG)):
            element = 'SleepGate.' + name
            style.element_create(element, 'image', rounded(fill), ('focus', rounded(fill, GREEN)),
                                 border=self.px(8), padding=0, sticky='nsew')
            style.layout(name + '.TFrame', [(element, {'sticky': 'nsew'})])
            style.configure(name + '.TFrame', background=surrounding)
        style.configure('Paper.PasswordCard.TFrame', background=PAPER)
        style.configure('TimeControl.Secondary.TButton', font=(FONT, 13), padding=self.px((8, 5)))
        style.map('TimeControl.Secondary.TButton', background=[('disabled', PALE), ('!disabled', PALE)])

    def label(self, parent, text, size=10, color=INK, bg=PAPER, bold=False, **kwargs):
        if 'wraplength' in kwargs:
            kwargs['wraplength'] = self.px(kwargs['wraplength'])
        return tk.Label(parent, text=text, font=(FONT, size, 'bold' if bold else 'normal'), fg=color, bg=bg, **kwargs)

    def build_sidebar(self):
        self.decoration = sidebar = tk.Frame(self.root, bg=DARK, width=self.px(256))
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        moon = tk.Canvas(sidebar, width=self.px(100), height=self.px(100), bg=DARK, highlightthickness=0)
        moon.pack(anchor='w', padx=self.px(30), pady=self.px((35, 8)))
        moon.create_oval(10, 10, 81, 81, fill='#e3dbaa', outline='')
        moon.create_oval(35, 0, 92, 59, fill=DARK, outline='')
        moon.create_oval(78, 22, 82, 26, fill='#91ab8f', outline='')
        moon.scale('all', 0, 0, self.ui_scale, self.ui_scale)

        self.label(sidebar, 'SleepGate', 19, '#f2eed6', DARK, bold=True).pack(anchor='w', padx=self.px(36))
        self.sidebar_version = self.label(sidebar, f'v{VERSION}', 10, '#bed1c5', DARK)
        self.sidebar_version.pack(side='bottom', anchor='w', padx=self.px(36), pady=self.px((12, 24)))

        # Anchor the landscape to the footer so the sky can grow with the window.
        hills = tk.Canvas(sidebar, bg=DARK, highlightthickness=0)
        hills.pack(fill='both', expand=True)
        def draw_landscape(event):
            hills.delete('all')
            h = event.height / self.ui_scale
            for x, fraction, r in [(164, .08, 2), (63, .24, 1), (209, .32, 1),
                                   (124, .41, 3), (34, .51, 2), (177, .56, 1)]:
                y = fraction * h
                hills.create_polygon(x-r, y, x, y-1.6*r, x+r, y, x, y+1.6*r, fill='#ded6a1')
            for color, ridge in [
                ('#31554c', (0, 110, 52, 84, 91, 95, 187, 148, 256, 112)),
                ('#24483f', (0, 135, 68, 101, 155, 61, 215, 86, 256, 76)),
                ('#193a33', (0, 54, 76, 39, 130, 58, 194, 92, 256, 115)),
            ]:
                points = [v if i % 2 == 0 else h-v for i, v in enumerate(ridge)]
                hills.create_polygon(*points, 256, h, 0, h, fill=color)
            hills.scale('all', 0, 0, self.ui_scale, self.ui_scale)

        hills.bind('<Configure>', draw_landscape)

    def build(self):
        self.build_sidebar()
        area = tk.Frame(self.root, bg=BG)
        area.pack(side='left', fill='both', expand=True, padx=self.px(28), pady=self.px(25))
        book = self.book = ttk.Notebook(area)
        book.pack(fill='both', expand=True)
        self.pages = {}
        self.notices = {}
        for key, title in [('home', '首页'), ('settings', '设置'), ('password', '应急口令'), ('help', '说明与帮助')]:
            page = ttk.Frame(book, style='Paper.TFrame', padding=self.px(22))
            book.add(page, text=title)
            self.pages[key] = page
            notice = self.label(page, '', 9, MUTED, wraplength=580, justify='left')
            notice.pack(side='bottom', fill='x', pady=self.px((12, 0)))
            self.notices[key] = notice
        home, schedule, security, about = self.pages.values()

        self.label(home, '每日作息', 12, MUTED).pack(anchor='w', pady=self.px((4, 22)))
        card = tk.Frame(home, bg=PALE, padx=self.px(24), pady=self.px(26))
        card.pack(fill='x')
        self.plan_status = self.label(card, '', 18, GREEN, PALE, True)
        self.plan_status.pack(anchor='w')
        self.home_time = self.label(card, '', 24, INK, PALE, True, wraplength=520, justify='left')
        self.home_time.pack(anchor='w', pady=self.px((22, 8)))
        self.label(card, '每天', 10, MUTED, PALE).pack(anchor='w')
        self.countdown_label = self.label(card, '', 11, MUTED, PALE, wraplength=520, justify='left')
        self.countdown_label.pack(anchor='w', pady=self.px((22, 0)))
        home_actions = tk.Frame(home, bg=PAPER)
        home_actions.pack(fill='x', pady=self.px((24, 0)))
        self.home_button = ttk.Button(home_actions, text='设置应急口令', style='Paper.Primary.TButton', command=self.open_setup)
        self.home_button.pack(side='left')
        self.disable_button = ttk.Button(home_actions, text='停用计划', style='Paper.Secondary.TButton', command=self.disable_schedule)

        self.start = tk.StringVar()
        self.end = tk.StringVar()
        self.cutoff = tk.StringVar()
        self.autostart = tk.BooleanVar()
        self.reminder_choice = tk.StringVar()
        self.custom_reminder = tk.StringVar()
        self.current_password = tk.StringVar()
        self.display_password = None
        self.copy_reset = None

        self.label(schedule, '作息时间', 16, bold=True).pack(anchor='w', pady=self.px((0, 18)))
        times = tk.Frame(schedule, bg=PAPER)
        times.pack(fill='x')
        self.time_buttons = []
        for caption, variable in [('开始时间', self.start), ('结束时间', self.end), ('修改截止时间', self.cutoff)]:
            col = tk.Frame(times, bg=PAPER)
            col.pack(side='left', padx=self.px((0, 28)))
            heading = tk.Frame(col, bg=PAPER)
            heading.pack(fill='x', pady=self.px((0, 7)))
            self.label(heading, caption, color=MUTED).pack(side='left')
            if caption == '结束时间':
                self.overnight_label = self.label(heading, '', 9, GREEN)
                self.overnight_label.pack(side='left', padx=self.px((8, 0)))
            button = ttk.Button(col, textvariable=variable, width=8, style='Time.Secondary.TButton', cursor='hand2',
                                command=lambda v=variable, title=caption: self.pick_time(v, title))
            button.pack(anchor='w')
            self.time_buttons.append(button)
        self.time_hint = self.label(schedule, '每天', 10, MUTED, wraplength=560, justify='left')
        self.time_hint.pack(anchor='w', pady=self.px((12, 24)))
        self.label(schedule, '提前提醒', 11, bold=True).pack(anchor='w', pady=self.px((0, 10)))
        reminder_row = tk.Frame(schedule, bg=PAPER)
        reminder_row.pack(fill='x')
        self.reminder_combo = ttk.Combobox(reminder_row, textvariable=self.reminder_choice,
                                          values=('5 分钟', '10 分钟', '15 分钟', '30 分钟', '自定义'),
                                          state='readonly', width=12)
        self.reminder_combo.pack(side='left')
        self.custom_reminder_frame = tk.Frame(reminder_row, bg=PAPER)
        self.custom_reminder_entry = ttk.Entry(self.custom_reminder_frame, textvariable=self.custom_reminder, width=6)
        self.custom_reminder_entry.pack(side='left')
        self.label(self.custom_reminder_frame, '分钟（1–120）', 9, MUTED).pack(side='left', padx=self.px((8, 0)))
        self.reminder_error = self.label(schedule, '', 9, '#a34435', wraplength=560, justify='left')
        self.reminder_error.pack(anchor='w', pady=self.px((6, 14)))
        self.autostart_check = ttk.Checkbutton(schedule, text='随 Windows 登录自动运行', variable=self.autostart)
        self.autostart_check.pack(anchor='w', pady=self.px(5))
        self.label(schedule, '截止后至限制结束，不能修改、停用或退出，口令仍可查看和复制。', 9, MUTED, wraplength=560).pack(anchor='w', pady=self.px(8))
        self.settings_actions = tk.Frame(schedule, bg=PAPER)
        self.settings_actions.pack(side='bottom', fill='x', pady=self.px((18, 0)))
        self.save_button = ttk.Button(self.settings_actions, text='保存并启用', style='Paper.Primary.TButton', command=self.save)
        self.save_button.pack(side='left')

        self.password_hint = self.label(security, '', 11, INK, bold=True)
        self.password_hint.pack(anchor='w', pady=self.px((0, 14)))
        card = tk.Frame(security, bg=PALE, padx=self.px(18), pady=self.px(22))
        card.pack(fill='x', pady=self.px((4, 20)))
        self.label(card, '当前口令 · 64 位', 9, MUTED, PALE).pack(anchor='w', pady=self.px((0, 16)))
        self.password_font = tkfont.Font(root=self.root, family='Consolas', size=11)
        self.password_display = tk.Label(card, textvariable=self.current_password, font=self.password_font,
                                         bg=PALE, fg=INK, anchor='w', borderwidth=0, highlightthickness=0, padx=0, pady=self.px(8))
        self.password_display.pack(fill='x')
        self.password_display.bind('<Configure>', self.fit_password)
        password_actions = tk.Frame(security, bg=PAPER)
        password_actions.pack(anchor='w')
        self.copy_password_button = ttk.Button(password_actions, text='复制口令', style='Paper.Primary.TButton', command=self.copy_password)
        self.copy_password_button.pack(side='left', padx=self.px((0, 12)))
        self.update_password_button = ttk.Button(password_actions, text='更新口令', style='Paper.Secondary.TButton', command=self.update_password)
        self.update_password_button.pack(side='left')

        # Only help can grow substantially when questions are expanded.
        self.preview_button = ttk.Button(about, text='预览锁屏', style='Paper.Secondary.TButton', command=self.start_preview)
        self.preview_button.pack(side='bottom', anchor='w', pady=self.px((14, 0)))
        help_area = tk.Frame(about, bg=PAPER)
        help_area.pack(fill='both', expand=True)
        self.help_canvas = canvas = tk.Canvas(help_area, bg=PAPER, highlightthickness=0)
        scrollbar = ttk.Scrollbar(help_area, orient='vertical', command=canvas.yview)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        help_body = tk.Frame(canvas, bg=PAPER)
        window = canvas.create_window(0, 0, window=help_body, anchor='nw')
        help_body.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(window, width=e.width))
        self.label(help_body, '常见问题', 16, bold=True).pack(anchor='w', pady=self.px((0, 16)))
        self.faq_items = []
        questions = [
            ('关闭窗口与退出', '点 X 收进托盘，计划继续执行。从修改截止时间到本次限制结束，禁止停用和退出；其余时间可从托盘退出并停用。'),
            ('口令与本次放行', '启用前须备份并核对口令。锁屏输对口令后，本次整个时段放行，重启仍保留；下一次计划恢复限制。'),
            ('后台程序会停止吗？', '不会关机或结束应用。下载、计算和未保存文件继续保持运行；正式限制期间固定开启快捷键保护。'),
            ('什么时候提醒？', '提前提醒时间在“设置”页选择，支持 5、10、15、30 分钟及自定义 1–120 分钟。关闭提醒不会取消计划。'),
            ('如何退出预览？', '输入 Sleepgate 退出预览，不区分大小写。预览不会自动结束，不拦截快捷键，也不改变真实放行记录；到点后真实限制会接管预览。'),
        ]
        for title, body in questions:
            group = tk.Frame(help_body, bg=PAPER)
            group.pack(fill='x', pady=self.px((0, 8)))
            answer = self.label(group, body, 9, MUTED, wraplength=520, justify='left')
            button = ttk.Button(group, text='＋ ' + title, style='Paper.Secondary.TButton')
            button.pack(fill='x')
            button.configure(command=lambda b=button, a=answer, t=title: self.toggle_faq(b, a, t))
            group.bind('<Configure>', lambda e, a=answer: a.configure(wraplength=max(1, e.width - self.px(16))))
            self.faq_items.append((button, answer))
        self.label(help_body, f'SleepGate {VERSION} · 离线运行 · 免费', 9, MUTED).pack(anchor='w', pady=self.px((14, 6)))
        self.label(help_body, '许可证：MIT；第三方完整许可证随发行包提供。', 9, MUTED, wraplength=520, justify='left').pack(anchor='w')
        self.label(help_body, '数据位置：' + str(self.engine.directory), 9, MUTED, wraplength=520, justify='left').pack(anchor='w', pady=self.px((6, 0)))
        for variable in (self.start, self.end, self.cutoff, self.autostart, self.reminder_choice, self.custom_reminder):
            variable.trace_add('write', self.settings_edited)

    def toggle_faq(self, button, answer, title):
        if answer.winfo_manager():
            answer.pack_forget()
            button.configure(text='＋ ' + title)
        else:
            answer.pack(fill='x', padx=self.px(8), pady=self.px((8, 10)))
            button.configure(text='− ' + title)

    def clear_notice(self, page):
        job = self.notice_jobs.pop(page, None)
        if job is not None:
            self.root.after_cancel(job)
        if self.notices[page].cget('text'):
            self.notices[page].configure(text='')

    def notify(self, text, color=MUTED, page=None):
        if page is None:
            page = next(key for key, frame in self.pages.items() if str(frame) == self.book.select())
        self.clear_notice(page)
        self.notices[page].configure(text=text, fg=color)
        if color == GREEN:
            def expire():
                self.notice_jobs.pop(page, None)
                self.notices[page].configure(text='')
            self.notice_jobs[page] = self.root.after(3000, expire)

    def open_setup(self):
        if self.reject_locked():
            return
        self.book.select(self.pages['password' if not self.engine.config.get('password') else 'settings'])

    def selected_reminder(self):
        raw = self.custom_reminder.get() if self.reminder_choice.get() == '自定义' else self.reminder_choice.get().split(' ')[0]
        if not raw.isascii() or not raw.isdigit() or not 1 <= int(raw) <= 120:
            raise ValueError('提前提醒请输入 1—120 之间的整数分钟。')
        return int(raw)

    def form_settings(self):
        return dict(start=self.start.get(), end=self.end.get(), cutoff=self.cutoff.get(), autostart=self.autostart.get(),
                    reminder_minutes=self.selected_reminder())

    def settings_changed(self):
        try:
            return any(value != self.engine.config[key] for key, value in self.form_settings().items())
        except ValueError:
            return True  # Incomplete custom input is a draft, not a runtime error.

    def settings_edited(self, *args):
        self.clear_notice('settings')
        self.reminder_error.configure(text='')
        self.refresh_settings_state()

    def refresh_settings_state(self):
        locked = self.engine.commitment_end() is not None
        enabled = self.engine.config['enabled']
        idle = enabled and not self.settings_changed()
        self.save_button.configure(text='已保存' if idle else ('保存修改' if enabled else '保存并启用'),
                                   state='disabled' if idle else 'normal')
        self.disable_button.configure(state='normal' if enabled and not locked else 'disabled')
        if locked:
            self.save_button.configure(text='计划已锁定', state='disabled')
        for widget in getattr(self, 'time_buttons', []):
            widget.configure(state='disabled' if locked else 'normal')
        for name in ('autostart_check', 'custom_reminder_entry', 'update_password_button'):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.configure(state='disabled' if locked else 'normal')
        if hasattr(self, 'reminder_combo'):
            self.reminder_combo.configure(state='disabled' if locked else 'readonly')
        if getattr(self, '_commitment_locked', None) != locked:
            self._commitment_locked = locked
            self.refresh_password()
        if enabled:
            self.disable_button.pack(side='left', padx=self.px((12, 0)))
        else:
            self.disable_button.pack_forget()
        action = '调整计划' if enabled else ('设置并启用' if self.engine.config.get('password') else '设置应急口令')
        self.home_button.configure(text='计划已锁定' if locked else action, state='disabled' if locked else 'normal')
        self.overnight_label.configure(text='次日' if self.end.get() < self.start.get() else '')
        if self.reminder_choice.get() == '自定义':
            self.custom_reminder_frame.pack(side='left', padx=self.px((12, 0)))
        else:
            self.custom_reminder_frame.pack_forget()

    def load_form(self):
        c = self.engine.config
        self.start.set(c['start'])
        self.end.set(c['end'])
        self.cutoff.set(c['cutoff'])
        self.autostart.set(c['autostart'])
        self.custom_reminder.set(str(c['reminder_minutes']))
        self.reminder_choice.set(f"{c['reminder_minutes']} 分钟" if c['reminder_minutes'] in (5, 10, 15, 30) else '自定义')
        self.refresh_password()
        self.refresh_settings_state()
        self.refresh_home(getattr(self, 'home_state', {'blocked': False, 'released': False, 'end': None}))

    def refresh_home(self, state):
        self.home_state = state
        c = self.engine.config
        suffix = '次日 ' if c['end'] < c['start'] else ''
        self.home_time.configure(text=f"{c['start']} — {suffix}{c['end']}")
        if not c['enabled']:
            title, detail = '尚未启用', '设置应急口令后启用计划' if not c.get('password') else '计划已准备好，启用后每天执行'
        elif state['blocked']:
            title, detail = '正在限制', f"本次至 {state['end']:%H:%M}"
        else:
            now = self.engine.now()
            upcoming = next_start(c, now)
            day = '今天' if upcoming.date() == now.date() else '明天'
            seconds = max(0, int((upcoming - now).total_seconds()))
            hours, rest = divmod(seconds, 3600)
            duration = f'{hours} 小时 {rest // 60} 分钟' if hours else (f'{rest // 60} 分钟' if rest >= 60 else f'{rest} 秒')
            title = '本次已放行' if state['released'] else '计划已启用'
            detail = f"{'下次恢复' if state['released'] else '下次开始'}：{day} {upcoming:%H:%M}\n还有 {duration}"
        self.plan_status.configure(text=title, fg=GREEN if c['enabled'] else MUTED)
        end = self.engine.commitment_end()
        if end is not None:
            detail += f'\n计划已锁定至 {end:%m月%d日 %H:%M}'
        elif c['enabled']:
            detail += f"\n每天 {c['cutoff']} 截止修改"
        self.countdown_label.configure(text=detail)

    def refresh_password(self):
        locked = self.engine.commitment_end() is not None
        record = self.engine.config.get('password')
        self.password_hint.configure(text='已设置口令' if record else '尚未设置口令')
        self.display_password = None
        value = '尚未设置，点击“更新口令”自动生成。'
        if record:
            value = '旧版口令无法显示，点击“更新口令”生成新口令。'
            if record.get('protected'):
                try:
                    recovered = unprotect_password(record['protected'])
                    if len(recovered) != 64 or not verify_password(recovered, record):
                        raise ValueError('口令显示记录不匹配。')
                    value = recovered
                    self.display_password = recovered
                except (ValueError, OSError):
                    value = '当前口令无法显示，点击“更新口令”生成新口令。'
        if locked:
            self.password_hint.configure(text='计划已锁定 · 可查看和复制口令，不能更新')
            if self.display_password is None:
                value = '当前口令无法显示，请使用已备份的口令。'
        self.current_password.set(value)
        if self.copy_reset is not None:
            self.root.after_cancel(self.copy_reset)
            self.copy_reset = None
        self.copy_password_button.configure(text='复制口令', state='normal' if self.display_password else 'disabled')
        self.fit_password()

    def fit_password(self, event=None):
        width = self.password_display.winfo_width()
        if width <= 1:
            return
        for size in range(11, 5, -1):
            self.password_font.configure(size=size)
            if self.password_font.measure(self.current_password.get()) <= width:
                break

    def copy_password(self):
        if self.display_password is None:
            return
        self.clear_notice('password')
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.display_password)
            if self.copy_reset is not None:
                self.root.after_cancel(self.copy_reset)
            self.copy_password_button.configure(text='已复制')
            self.copy_reset = self.root.after(3000, self.reset_copy_feedback)
        except tk.TclError:
            self.notify('复制失败，请重试。', color='#a34435', page='password')

    def reset_copy_feedback(self):
        self.copy_reset = None
        self.copy_password_button.configure(text='复制口令')

    def pick_time(self, variable, caption):
        if self.reject_locked('settings'):
            return
        self.hide_warning()
        value = TimePicker(self.root, variable.get(), caption, self.ui_scale).show()
        if value is not None and not self.reject_locked('settings'):
            self.clear_notice('settings')
            times = [value if item is variable else item.get()
                     for item in (self.start, self.end, self.cutoff)]
            try:
                validate_times(*times)
            except ValueError as error:
                self.time_hint.configure(text=str(error), fg='#a34435')
                return
            self.time_hint.configure(text='每天', fg=MUTED)
            variable.set(value)

    def update_password(self):
        if self.reject_locked('password'):
            return
        try:
            value = generate_password()
            record = hash_password(value)
            record['protected'] = protect_password(value)
            candidate = copy.deepcopy(self.engine.config)
            candidate['password'] = record
            self.engine.save(candidate)
            self.refresh_password()
            self.refresh_settings_state()
            self.refresh_home(getattr(self, 'home_state', {'blocked': False, 'released': False, 'end': None}))
            self.notify('64 位口令已更新并保存，旧口令已失效。', color=GREEN, page='password')
        except (ValueError, OSError):
            self.notify('口令更新失败，原口令仍然有效。请重试。', color='#a34435', page='password')

    def reject_locked(self, page='home'):
        try:
            self.engine.require_editable()
            return False
        except ValueError as error:
            self.notify(str(error), color=MUTED, page=page)
            return True

    def save(self):
        self.clear_notice('settings')
        self.time_hint.configure(text='每天', fg=MUTED)
        if self.reject_locked('settings'):
            return
        if self.engine.config['enabled'] and not self.settings_changed():
            return
        try:
            settings = self.form_settings()
        except ValueError as error:
            self.reminder_error.configure(text=str(error))
            return
        try:
            candidate = copy.deepcopy(self.engine.config)
            candidate.update(settings, enabled=True, keyboard_guard=True)
            from core import validate
            validate(candidate)
            if not candidate.get('password'):
                raise ValueError('请先在“应急口令”点击“更新口令”，再保存设置。')
            if not self.confirm_save(candidate):
                self.notify('已取消保存，当前设置未改变。', color=MUTED, page='settings')
                return
            previous = copy.deepcopy(self.engine.config)
            self.engine.require_editable()  # Confirmation can cross the saved cutoff.
            if not self.safe_test:
                set_autostart(candidate['enabled'] and candidate['autostart'])
            try:
                self.engine.save(candidate)
            except (OSError, ValueError):
                if not self.safe_test:
                    set_autostart(previous['enabled'] and previous['autostart'])
                raise
            self.load_form()
            self.notify('设置已保存。' + ('定时限制已启用。' if candidate['enabled'] else '当前未启用限制。'), color=GREEN, page='settings')
            self.tick(schedule=False)
        except (ValueError, OSError) as e:
            self.refresh_settings_state()
            self.notify(str(e), color='#a34435', page='settings')

    def confirm_save(self, candidate):
        return SaveConfirmation(self.root, self.ui_scale, candidate['password'],
                                require_password=not self.engine.config['enabled']).show()

    def disable_schedule(self):
        try:
            self.engine.disable()
            self._blocked = False
            self.hide_warning()
            self._last_warning = None
            self.refresh_settings_state()
            self.tick(schedule=False)
            self.notify('定时限制已停用，时间计划和口令已保留。', color=GREEN, page='home')
        except (ValueError, OSError) as error:
            self.refresh_settings_state()
            self.notify('停用失败，原启用状态保留：' + str(error), color='#a34435', page='home')

    def run_background(self):
        try:
            if self.tray is None:
                self.tray = TrayIcon(Path(__file__).with_name('icon.ico'), self.events)
            self.root.withdraw()
        except Exception as e:
            self.restore()
            self.notify('无法进入后台，窗口仍保持打开：' + str(e), color='#a34435')

    def restore(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def poll_events(self):
        if self.closing:
            return
        if self.reopen_event is not None and self.reopen_event.consume_show():
            self.restore()
        while not self.events.empty() and not self.closing:
            event = self.events.get_nowait()
            if event == 'open':
                self.restore()
            elif event == 'quit':
                self.quit()
        if not self.closing:
            self.later(150, self.poll_events)

    def quit(self):
        if self.reject_locked():
            return False
        try:
            self.engine.disable()
        except (ValueError, OSError) as e:
            self.restore()
            self.notify('无法停用定时限制，程序仍在运行：' + str(e), color='#a34435')
            return False
        self.shutdown()
        return True

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        for job in self.jobs:
            self.root.after_cancel(job)
        self.jobs.clear()
        for page in list(self.notice_jobs):
            self.clear_notice(page)
        if self.copy_reset is not None:
            self.root.after_cancel(self.copy_reset)
            self.copy_reset = None
        self._blocked = False
        self.hide_warning()
        self.guard.close()
        if self.tray is not None:
            self.tray.close()
            self.tray = None
        self.hide_lock()
        self.root.destroy()

    def show_warning(self, start):
        win = tk.Toplevel(self.root)
        win.withdraw()
        self.warning_window = win
        self.warning_start = start
        win.title('早睡锁 · 休息前提醒')
        win.configure(bg=BG)
        win.resizable(False, False)
        win.protocol('WM_DELETE_WINDOW', self.hide_warning)
        win.bind('<Escape>', lambda event: self.hide_warning())
        header = tk.Frame(win, bg=BG)
        header.pack(fill='x', padx=self.px(28), pady=self.px((25, 18)))
        self.label(header, 'S L E E P G A T E', 9, GREEN, BG).pack(anchor='w')
        self.label(header, '该给今天收个尾了。', 20, INK, BG, True).pack(anchor='w', pady=self.px((9, 0)))
        card = tk.Frame(win, bg=PAPER, padx=self.px(24), pady=self.px(20))
        card.pack(fill='x', padx=self.px(28))
        self.warning_countdown = self.label(card, format_duration((start - self.engine.now()).total_seconds()), 34, GREEN, bold=True)
        self.warning_countdown.pack(anchor='w')
        prefix = '次日 ' if start.date() != self.engine.now().date() else ''
        self.label(card, f'距离 {prefix}{start:%H:%M} 开始限制', 10, MUTED).pack(anchor='w', pady=self.px((0, 16)))
        self.label(card, '请尽快结束手头的事情，保存好文件，\n准备关掉屏幕、安心休息。', 11, INK, justify='left').pack(anchor='w')
        self.label(win, '关闭提醒不会取消定时限制。', 9, MUTED, BG).pack(anchor='w', padx=self.px(28), pady=self.px((16, 10)))
        ttk.Button(win, text='知道了，继续收尾', style='Primary.TButton', cursor='hand2', command=self.hide_warning).pack(fill='x', padx=self.px(28), pady=self.px((0, 23)))
        win.update_idletasks()
        width, height = win.winfo_reqwidth(), win.winfo_reqheight()
        _, (left, top, available_width, available_height) = desktop_layout()
        win.geometry(f'{width}x{height}+{left + (available_width - width)//2}+{top + (available_height - height)//2}')
        window_app_identity(win, APP_USER_MODEL_ID)
        win.attributes('-topmost', True)
        win.deiconify()
        win.lift()

    def hide_warning(self):
        if self.warning_window is not None:
            self.warning_window.destroy()
        self.warning_window = None
        self.warning_start = None
        self.warning_countdown = None

    def update_warning(self):
        now = self.engine.now()
        start = reminder_start(self.engine.config, now)
        seconds = (start - now).total_seconds() if start is not None else 0
        due = start is not None and not self.lock_windows and not self._blocked
        if self.warning_window is not None and (not due or self.warning_start != start):
            self.hide_warning()
        if due and start != self._last_warning and self.root.grab_current() is None:
            self.show_warning(start)
            self._last_warning = start
        if self.warning_countdown is not None:
            self.warning_countdown.configure(text=format_duration(seconds))

    def start_preview(self):
        self.tick(schedule=False)
        if self.lock_windows:
            return
        self.hide_warning()
        self.show_lock(preview=True)

    def show_lock(self, preview=False):
        self.preview = preview
        # Preview and scheduled locks must use exactly the same physical bounds.
        screens = monitors()
        if not screens:
            screens = [(0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())]
        self.lock_screens = screens
        for index, (x, y, width, height) in enumerate(screens):
            win = tk.Toplevel(self.root)
            self.lock_windows.append(win)
            win.title('早睡锁 · 预览' if preview else '早睡锁 · 到休息时间了')
            win.configure(bg=DARK)
            win.geometry(f'{width}x{height}+0+0')
            win.overrideredirect(True)
            win.attributes('-topmost', True)
            win.protocol('WM_DELETE_WINDOW', lambda: None)
            win.bind('<Escape>', lambda e: 'break')
            win.bind('<Alt-F4>', lambda e: 'break')
            preferred = tkfont.Font(root=self.root, family='Consolas', size=12).measure('M' * 64) + self.px(48)
            content_width = min(max(preferred, self.px(620)), width - self.px(64))
            compact = width < self.px(760) or height < self.px(620)
            gap = lambda value: self.px(round(value * (0.55 if compact else 1)))
            wrap = content_width / self.ui_scale - 16
            content = tk.Frame(win, bg=DARK)
            content.place(relx=0.5, rely=0.5, anchor='center', width=content_width)
            self.label(content, 'S L E E P G A T E', 9 if compact else 10, '#a4bcad', DARK).pack(pady=(0, gap(22)))
            if preview:
                self.label(content, '锁屏预览', 10 if compact else 11, '#d6dfa8', DARK, True).pack(pady=(0, gap(18)))
            self.label(content, '今天就到这里。', 24 if compact else 34, '#f5f0d7', DARK, True, wraplength=wrap).pack()
            self.label(content, '电脑替你守住时间，接下来安心休息。', 10 if compact else 12, '#bbcec3', DARK, wraplength=wrap).pack(pady=(gap(17), gap(18)))
            label = self.label(content, '', 9 if compact else 11, '#d6dfa8', DARK, wraplength=wrap)
            label.pack(pady=(0, gap(20)))
            self.lock_status.append(label)
            if index == 0:
                hint = '输入 Sleepgate 退出预览' if preview else '输入口令，本次时段不再限制；下次计划自动恢复。'
                self.label(content, hint, 9 if compact else 10, '#bbcec3', DARK, wraplength=wrap).pack(pady=(0, gap(10)))
                entry = PasswordInput(content, self.ui_scale, self.unlock_current_window)
                self.lock_entry = entry
                entry.pack(fill='x')
                error = self.label(content, '', 9, '#ffc7aa', DARK, wraplength=wrap)
                error.pack(pady=(gap(8), gap(8)))
                self.lock_errors.append(error)
                ttk.Button(content, text='解锁预览' if preview else '解锁本次时段', style='Lock.Primary.TButton', command=lambda f=entry: self.unlock_current_window(f)).pack()
                self.later(150, lambda field=entry: field.focus_force() if field.winfo_exists() else None)
            else:
                self.label(content, '请在主锁屏窗口输入' + (' Sleepgate 退出预览。' if preview else '应急口令。'), 10, '#bbcec3', DARK, wraplength=wrap).pack()
            position_overlay(win, (x, y, width, height))
        self.update_lock()

    def hide_lock(self):
        for win in self.lock_windows:
            try:
                win.destroy()
            except tk.TclError:
                pass
        self.lock_windows.clear()
        self.lock_status.clear()
        self.lock_errors.clear()
        self.lock_entry = None
        self.preview = False
        self.lock_screens = None

    def lock_error(self, text):
        for label in self.lock_errors:
            label.configure(text=text)

    def unlock_current_window(self, entry):
        if self.preview:
            # A due real restriction always takes priority, including between ticks.
            if self.engine.status()['blocked']:
                self.tick(schedule=False)
                return
            if entry.get().strip().casefold() == 'sleepgate':
                self.hide_lock()
                self.restore()
                self.notify('预览已结束，定时设置和应急记录未改变。', color=GREEN, page='help')
            else:
                self.lock_error('预览口令不正确，请输入 Sleepgate。')
                entry.delete(0, 'end')
            return
        try:
            self.engine.unlock_current_window(entry.get())
            entry.delete(0, 'end')
            self._blocked = False
            self.hide_lock()
            self.root.deiconify()
            self.notify('本次时段已放行，不再限制；下一次计划会自动开始。', color=GREEN, page='home')
        except (ValueError, OSError) as e:
            self.lock_error(str(e))
            entry.delete(0, 'end')

    def update_lock(self):
        if not self.lock_windows:
            return
        if self.preview:
            text = '预览模式 · 不拦截快捷键 · 不影响应急记录'
        else:
            state = self.engine.status()
            text = f'本次限制至 {state["end"]:%H:%M}  ·  口令解锁只放行本次时段' if state['end'] else '正在更新状态…'
            retry = self.engine.retry_seconds()
            if retry > 0:
                text += f'  ·  {math.ceil(retry)} 秒后可再次验证'
        for label in self.lock_status:
            label.configure(text=text)
        for win in self.lock_windows:
            win.attributes('-topmost', True)
            win.lift()

    def tick(self, schedule=True):
        try:
            state = self.engine.status()
            self._blocked = state['blocked']
            self.refresh_settings_state()
            if self.preview and state['blocked']:
                self.hide_lock()
            self.update_warning()
            self.refresh_home(state)
            if self.lock_windows and monitors() != self.lock_screens:
                preview = self.preview
                value = self.lock_entry.get() if self.lock_entry else ''
                self.hide_lock()
                self.show_lock(preview=preview)
                if self.lock_entry:
                    self.lock_entry.insert(0, value)
            if state['blocked']:
                if not self.lock_windows:
                    self.show_lock()
            elif state['released']:
                if self.lock_windows and not self.preview:
                    self.hide_lock()
            else:
                if self.lock_windows and not self.preview:
                    self.hide_lock()
            if self.lock_windows:
                self.update_lock()
            if self.guard_error:
                self.notify('快捷键保护不可用：' + self.guard_error, color='#a34435', page='home')
            self.last_exception = None
        except Exception as e:
            self.last_exception = str(e)
            self.plan_status.configure(text='运行异常', fg='#a34435')
            self.notify('运行异常，请检查数据文件：' + str(e), color='#a34435', page='home')
            self.log_exception()
        finally:
            if schedule and not self.closing:
                self.later(700, self.tick)

    def log_exception(self):
        try:
            self.engine.directory.mkdir(parents=True, exist_ok=True)
            with (self.engine.directory / 'error.log').open('a', encoding='utf-8') as f:
                traceback.print_exc(file=f)
        except OSError:
            pass

    def callback_error(self, exc, value, tb):
        self.notify('操作失败：' + str(value), color='#a34435')
        try:
            with (self.engine.directory / 'error.log').open('a', encoding='utf-8') as f:
                traceback.print_exception(exc, value, tb, file=f)
        except OSError:
            pass

def main():
    parser = argparse.ArgumentParser(description='SleepGate — local bedtime gate')
    parser.add_argument('--background', action='store_true')
    parser.add_argument('--data-dir', type=Path, default=default_directory())
    parser.add_argument('--diagnose', type=Path)
    parser.add_argument('--preview', action='store_true')
    args = parser.parse_args()
    setup_dpi()
    if args.diagnose:
        from checks import run_checks
        report = run_checks(args.diagnose.parent)
        args.diagnose.parent.mkdir(parents=True, exist_ok=True)
        args.diagnose.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        return 0 if report['passed'] else 1
    set_app_identity()
    root = tk.Tk()
    root.withdraw()
    try:
        singleton = SingleInstance(str(args.data_dir))
        if singleton.existing:
            singleton.request_show()
            singleton.close()
            root.destroy()
            return 0
        engine = Engine(args.data_dir)
        app = App(root, engine, background=args.background, reopen_event=singleton)
        root.deiconify()
        if args.preview:
            app.later(150, app.start_preview)
        root.mainloop()
        singleton.close()
    except Exception as e:
        messagebox.showerror('早睡锁未能启动', f'{e}\n\n数据目录：{args.data_dir}\n本次没有启用任何新的限制。', parent=root)
        root.destroy()
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
