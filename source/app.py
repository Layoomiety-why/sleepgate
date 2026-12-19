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
import time
import traceback
from functools import lru_cache
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk, messagebox

from core import VERSION, Engine, DEFAULTS, generate_password, next_start, reminder_start, minutes, validate_times
from platform_windows import APP_USER_MODEL_ID, KeyboardGuard, SingleInstance, TrayIcon, desktop_layout, monitors, position_overlay, set_autostart, set_app_identity, window_app_identity

BG = '#f2f5f3'
PAPER = '#ffffff'
INK = '#173c33'
MUTED = '#67766f'
GREEN = '#326a56'
DARK = '#142d28'
PALE = '#e8f0eb'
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
        from tktimepicker import SpinTimePickerModern, constants as time_constants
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


class ChallengeInput(tk.Canvas):
    # Both rows use the same pixel centers. No Entry/Text bindings or clipboard.
    def __init__(self, parent, scale, challenge, submit):
        super().__init__(parent, bg=DARK, highlightthickness=0, takefocus=True,
                         width=1, height=round(158 * scale), cursor='xterm')
        self.challenge = challenge
        self.submit = submit
        self.value = ''
        self.pos = 0
        self.centers = []
        self.font = tkfont.Font(root=self, family='Consolas', size=-18)
        self.bind('<Configure>', self.draw)
        self.bind('<Button-1>', self.place_cursor)
        self.bind('<KeyPress>', self.key)
        for event in ('<<Copy>>', '<<Cut>>', '<<Paste>>', '<<PasteSelection>>',
                      '<Control-v>', '<Control-V>', '<Shift-Insert>', '<Button-2>', '<Button-3>'):
            self.bind(event, lambda e: 'break')

    def place_cursor(self, event):
        self.focus_set()
        if self.centers:
            self.pos = min(range(min(len(self.value), 63) + 1),
                           key=lambda i: abs(self.centers[i] - event.x))
            if event.x > self.centers[-1]:
                self.pos = len(self.value)
            self.draw()

    def key(self, event):
        key = event.keysym
        if key in ('Return', 'KP_Enter'):
            self.submit(self)
            return 'break'
        if key in ('Left', 'Right', 'Home', 'End'):
            self.pos = {'Left': max(0, self.pos - 1), 'Right': min(len(self.value), self.pos + 1),
                        'Home': 0, 'End': len(self.value)}[key]
        elif key == 'BackSpace' and self.pos:
            self.pos -= 1
            self.value = self.value[:self.pos] + self.value[self.pos + 1:]
        elif key == 'Delete':
            self.value = self.value[:self.pos] + self.value[self.pos + 1:]
        elif len(event.char) == 1 and '!' <= event.char <= '~' and self.pos < 64:
            # Overwrite in place so correcting one character keeps the rest aligned.
            self.value = self.value[:self.pos] + event.char + self.value[self.pos + 1:]
            self.pos += 1
        else:
            return 'break'
        self.draw()
        return 'break'

    def draw(self, event=None):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 70 or h < 10:
            return
        self.delete('all')
        step = w / 71
        self.centers = [round(step * (1.75 + i + (i // 8) * .5)) for i in range(64)]
        self.font.configure(size=-max(1, int(min(step * 1.58, h * .25))))
        self.create_rectangle(1, 0, w-1, h*.36, fill='#213e37', outline='')
        self.create_rectangle(1, h*.42, w-1, h*.78, fill='#102722', outline='#91c2a9')
        for i, x in enumerate(self.centers):
            self.create_text(x, h*.18, text=self.challenge[i], font=self.font, fill='#f5f0d7')
            typed = i < len(self.value)
            color = ('#bce6c6' if self.value[i] == self.challenge[i] else '#ff9683') if typed else '#527268'
            self.create_text(x, h*.60, text=self.value[i] if typed else '·', font=self.font, fill=color)
        x = self.centers[self.pos] - step/2 if self.pos < 64 else self.centers[-1] + step/2
        self.create_line(x, h*.47, x, h*.73, fill='#bce6c6', width=2)
        self.create_text(w-2, h*.9, anchor='e', text=f'{len(self.value)} / 64',
                         font=('Consolas', -int(h*.13)), fill='#adc7ba')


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
        self.hide_when_ready = False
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
            root.iconbitmap(str(icon_path))
        root.protocol('WM_DELETE_WINDOW', self.run_background)
        root.report_callback_exception = self.callback_error
        self.configure_styles()
        self.build()
        self.load_form()
        self.pages['home'].bind('<Map>', lambda event: self.refresh_home(self.home_state))
        self.pages['settings'].bind('<Map>', lambda event: self.refresh_settings_state())
        self.taskbar_identity = window_app_identity(root, APP_USER_MODEL_ID)
        if background:
            self.later(100, self.run_background)
        self.later(300, self.tick)
        self.later(65, self.poll_events)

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
        def asset(size, draw, background=None, factor=4):
            canvas = Image.new('RGBA', tuple(self.px(v) * factor for v in size))
            draw(ImageDraw.Draw(canvas), lambda v: self.px(v) * factor)
            canvas = canvas.resize(tuple(self.px(v) for v in size), Image.Resampling.LANCZOS)
            if background:
                opaque = Image.new('RGB', canvas.size, background)
                opaque.paste(canvas, mask=canvas.getchannel('A'))
                canvas = opaque
            photo = ImageTk.PhotoImage(canvas, master=self.root)
            self.style_images.append(photo)
            return photo

        # ttk tiles the image center. A tiny translucent tile costs hundreds
        # of Windows drawing calls even on a single row of controls.
        @lru_cache(None)
        def rounded(fill, outline=None, background=None):
            return asset((160, 56), lambda d, p: d.rounded_rectangle(
                (p(1), p(1), p(159), p(55)), radius=p(7), fill=fill,
                outline=outline, width=p(1)), background, factor=2)

        tile = dict(width=self.px(28), height=self.px(28), border=self.px(8), sticky='nswe')
        style.configure('.', font=(FONT, 10), background=BG, foreground=INK)
        style.configure('TNotebook', background=BG, borderwidth=0, tabmargins=self.px((0, 0, 0, 12)))
        tab_idle, tab_selected, tab_hover = rounded(BG, background=BG), rounded('#deebe3', background=BG), rounded('#ecf1ee', background=BG)
        style.element_create('SleepGate.tab', 'image', tab_idle,
                             ('selected', tab_selected), ('active', tab_hover), padding=0, **tile)
        style.layout('TNotebook.Tab', [('SleepGate.tab', {'sticky': 'nsew', 'children': [
            ('Notebook.padding', {'sticky': 'nsew', 'children': [('Notebook.label', {'sticky': 'nsew'})]})]})])
        style.configure('TNotebook.Tab', padding=self.px((21, 9)), foreground=MUTED, relief='flat', shiftrelief=0)
        style.map('TNotebook.Tab', font=[('selected', (FONT, 10, 'bold'))], foreground=[('selected', GREEN), ('active', INK)],
                  padding=[], expand=[('selected', (0, 0, 0, 0))])
        style.layout('TNotebook', [('Notebook.client', {'sticky': 'nswe'})])
        style.configure('TNotebook', bordercolor=PAPER, lightcolor=PAPER, darkcolor=PAPER)
        style.configure('TFrame', background=BG)
        style.configure('Paper.TFrame', background=PAPER)
        for name, color in [('Hero', '#ebf3ee'), ('Choice', BG), ('Badge', '#e6f1eb'), ('Page', PAPER)]:
            # Fill once with a solid color. Only the four corners need images.
            outside = BG if name == 'Page' else PAPER
            corners = []
            for anchor in ('nw', 'ne', 'sw', 'se'):
                element = name + '.' + anchor
                def corner(draw, p):
                    draw.rectangle((0, 0, p(8), p(8)), fill=outside)
                    x = 0 if 'w' in anchor else -p(8)
                    y = 0 if 'n' in anchor else -p(8)
                    draw.ellipse((x, y, x+p(16)-1, y+p(16)-1), fill=color)
                style.element_create(element, 'image', asset((8, 8), corner), sticky=anchor)
                corners.append((element, {'sticky': anchor}))
            style.layout(name + '.TFrame', corners + [('Frame.padding', {'sticky': 'nswe'})])
            style.configure(name + '.TFrame', background=color)

        def switch(on, disabled=False):
            def draw(d, p):
                color = ('#91a49b' if on else '#d8e0dc') if disabled else (GREEN if on else '#91a099')
                d.rounded_rectangle((0, 0, p(42), p(24)), radius=p(12), fill=color)
                x = 22 if on else 4
                d.ellipse((p(x), p(4), p(x+16), p(20)), fill=PAPER)
            return asset((42, 24), draw)

        style.element_create('SleepGate.switch', 'image', switch(False),
                             ('disabled', 'selected', switch(True, True)), ('disabled', switch(False, True)),
                             ('selected', switch(True)), sticky='e')
        style.layout('TCheckbutton', [('Checkbutton.focus', {'sticky': 'nswe', 'children': [
            ('SleepGate.switch', {'side': 'right', 'sticky': 'e'}),
            ('Checkbutton.label', {'side': 'left', 'sticky': 'w'})]})])
        style.configure('TCheckbutton', background=PAPER, font=(FONT, 11))
        style.map('TCheckbutton', background=[('active', PAPER)], foreground=[('disabled', MUTED)])

        style.element_create('SleepGate.segment', 'image', rounded(BG, background=BG),
                             ('disabled', 'selected', rounded('#91a49b', background=BG)), ('selected', rounded(GREEN, background=BG)),
                             ('!disabled', 'active', rounded('#dce9e0', background=BG)), **tile)
        style.layout('Segment.TRadiobutton', [('SleepGate.segment', {'sticky': 'nswe', 'children': [
            ('Radiobutton.focus', {'sticky': 'nswe', 'children': [('Radiobutton.label', {'sticky': 'nswe'})]})]})])
        style.configure('Segment.TRadiobutton', background=BG, foreground=INK, anchor='center')
        style.map('Segment.TRadiobutton', foreground=[('selected', PAPER), ('disabled', MUTED)],
                  background=[('active', BG)])
        style.configure('Quiet.Toolbutton', background=PAPER, foreground=INK, padding=self.px((8, 6)))
        style.map('Quiet.Toolbutton', background=[('disabled', PAPER), ('active', PALE), ('!disabled', PAPER)],
                  foreground=[('disabled', MUTED)])
        style.configure('TLabel', background=PAPER)
        for field in ('TEntry', 'TSpinbox', 'TCombobox'):
            style.configure(field, fieldbackground='#f8faf9', bordercolor='#d5dfd9',
                            lightcolor='#d5dfd9', darkcolor='#d5dfd9', padding=self.px(8), arrowsize=self.px(14))
            style.map(field, bordercolor=[('focus', GREEN)])
        for name, normal, hover, pressed, foreground in (
                ('Primary', GREEN, '#3c7963', '#285743', 'white'),
                ('Secondary', PALE, '#dce9e0', '#cdded3', INK)):
            for prefix, background in (('', None), ('Paper.', PAPER)):
                element = 'SleepGate.' + prefix + name
                style.element_create(element, 'image', rounded(normal, background=background),
                                     ('disabled', rounded('#e0e5e2', background=background)),
                                     ('pressed', rounded(pressed, background=background)),
                                     ('active', rounded(hover, background=background)),
                                     ('focus', rounded(normal, '#78a28e', background)), padding=0, **tile)
                style.layout(prefix + name + '.TButton', [(element, {'sticky': 'nsew', 'children': [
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
        style.configure('About.Paper.Primary.TButton', padding=self.px((26, 11)), font=(FONT, 10))

        def monitor_icon(d, p):
            d.rounded_rectangle((p(1), p(2), p(17), p(13)), radius=p(2), outline='white', width=p(1))
            d.line((p(9), p(13), p(9), p(16)), fill='white', width=p(1))
            d.line((p(6), p(16), p(12), p(16)), fill='white', width=p(1))
            d.polygon([(p(8), p(5)), (p(12), p(8)), (p(8), p(10))], fill='white')
        self.preview_icon = asset((26, 18), monitor_icon)
        self.folder_icon = asset((23, 17), lambda d, p: d.line(
            [p(n) for n in (2, 5, 2, 3, 7, 3, 9, 5, 15, 5, 15, 14, 2, 14, 2, 5, 9, 5)], GREEN, p(1)))
        self.arrows = [asset((16, 16), lambda d, p: d.line(
            (p(3), p(y), p(8), p(16-y), p(13), p(y)), '#607c70', p(1))) for y in (6, 10)]
        style.configure('Lock.Secondary.TButton', font=(FONT, 13, 'bold'), padding=self.px((32, 11)))
        style.configure('Time.Paper.Secondary.TButton', background=PAPER, font=('Segoe UI', 18, 'bold'), padding=self.px((10, 10)))
        style.map('Time.Paper.Secondary.TButton', background=[('disabled', PAPER), ('!disabled', PAPER)])
        style.element_create('SleepGate.TimeCard', 'image', rounded(PALE), ('focus', rounded(PALE, GREEN)),
                             padding=0, **tile)
        style.layout('TimeCard.TFrame', [('SleepGate.TimeCard', {'sticky': 'nsew'})])
        style.configure('TimeCard.TFrame', background=BG)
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
        for key, title in [('home', '首页'), ('settings', '设置'), ('help', '关于')]:
            page = ttk.Frame(book, style='Page.TFrame', padding=self.px((40, 0) if key == 'help' else (38, 30, 38, 15)))
            book.add(page, text=title)
            self.pages[key] = page
            if key == 'help':
                continue
            notice = self.label(page, '', 9, MUTED, wraplength=510, justify='left')
            notice.pack(side='bottom', fill='x')
            self.notices[key] = notice
        home, schedule, about = self.pages.values()

        self.build_home(home)
        self.build_settings(schedule)
        self.build_about(about)
        for variable in (self.start, self.end, self.cutoff, self.autostart, self.reminder_choice, self.custom_reminder):
            variable.trace_add('write', self.settings_edited)

    def divider(self, parent):
        tk.Frame(parent, height=self.px(1), bg='#e8eee9').pack(fill='x')

    def action_row(self, page):
        footer = tk.Frame(page, bg=PAPER)
        footer.pack(side='bottom', fill='x')
        self.divider(footer)
        actions = tk.Frame(footer, bg=PAPER)
        actions.pack(fill='x', pady=self.px((18, 0)))
        return actions

    def build_home(self, home):
        from PIL import Image, ImageTk, ImageChops

        px = self.px
        heading = tk.Frame(home, bg=PAPER)
        heading.pack(fill='x')
        self.label(heading, '每日作息', 17, bold=True).pack(side='left')
        badge = ttk.Frame(heading, style='Badge.TFrame', padding=px((12, 4)))
        badge.pack(side='right')
        self.label(badge, '● ', 8, GREEN, '#e6f1eb').pack(side='left')
        self.plan_status = self.label(badge, '', 10, GREEN, '#e6f1eb')
        self.plan_status.pack(side='left')

        card = ttk.Frame(home, style='Hero.TFrame', height=px(178))
        card.pack(fill='x', pady=px((24, 20)))
        tint = '#ebf3ee'
        with Image.open(Path(__file__).with_name('about.png')) as art:
            hills = art.convert('RGB').resize(px((288, 96)), Image.Resampling.LANCZOS)
            self.home_art = ImageTk.PhotoImage(ImageChops.multiply(hills, Image.new('RGB', hills.size, tint)))
        tk.Label(card, image=self.home_art, bg=tint, bd=0).place(relx=1, rely=1, anchor='se', x=-px(4), y=-px(4))
        self.countdown_title = self.label(card, '', 10, MUTED, tint)
        self.countdown_title.place(x=px(28), y=px(25))
        self.countdown_value = self.label(card, '', 30, INK, tint, True)
        self.countdown_value.place(x=px(26), rely=.51, anchor='w')
        self.countdown_label = self.label(card, '', 10, MUTED, tint)
        self.countdown_label.place(x=px(28), rely=1, y=-px(24), anchor='sw')

        def detail_row(title):
            row = tk.Frame(home, bg=PAPER)
            row.pack(fill='x', pady=px((15, 19)))
            self.label(row, title, 10, MUTED).pack(side='left')
            value = self.label(row, '', 12, bold=True)
            value.pack(side='right')
            return value

        self.home_time = detail_row('每天锁屏')
        self.divider(home)
        self.home_reminder = detail_row('提前提醒')
        self.divider(home)
        self.home_cutoff = detail_row('修改截止')
        actions = self.action_row(home)
        self.home_button = ttk.Button(actions, style='Paper.Primary.TButton', command=self.open_setup)
        self.home_button.pack(side='left')
        self.disable_button = ttk.Button(actions, text='停用计划', style='Quiet.Toolbutton', command=self.disable_schedule)

    def build_settings(self, schedule):
        px = self.px
        self.start = tk.StringVar()
        self.end = tk.StringVar()
        self.cutoff = tk.StringVar()
        self.autostart = tk.BooleanVar()
        self.reminder_choice = tk.StringVar()
        self.custom_reminder = tk.StringVar()
        self.label(schedule, '作息设置', 17, bold=True).pack(anchor='w', pady=px((0, 24)))
        times = tk.Frame(schedule, bg=PAPER)
        times.pack(fill='x')
        self.time_buttons = []
        fields = [('每天开始', self.start), ('结束', self.end), ('修改截止', self.cutoff)]
        for index, (caption, variable) in enumerate(fields):
            times.columnconfigure(index, weight=1, uniform='time')
            col = tk.Frame(times, bg=PAPER)
            col.grid(row=0, column=index, sticky='ew', padx=px((6 if index else 0, 6 if index < 2 else 0)))
            heading = tk.Frame(col, bg=PAPER)
            heading.pack(fill='x', pady=px((0, 8)))
            if variable is self.end:
                self.overnight_label = self.label(heading, '', 10, MUTED, padx=0)
                self.overnight_label.pack(side='left')
            self.label(heading, caption, color=MUTED, padx=0).pack(side='left')
            button = ttk.Button(col, textvariable=variable, width=0, style='Time.Paper.Secondary.TButton', cursor='hand2',
                                command=lambda v=variable, title=caption: self.pick_time(v, title))
            button.pack(fill='x')
            self.time_buttons.append(button)
        self.time_hint = self.label(schedule, '', 10, MUTED, wraplength=510, justify='left')
        self.time_hint.pack(anchor='w', pady=px((20, 18)))
        self.divider(schedule)
        self.label(schedule, '提前提醒', 12, bold=True).pack(anchor='w', pady=px((21, 16)))
        choices = ttk.Frame(schedule, style='Choice.TFrame', padding=px(5))
        choices.pack(fill='x')
        self.reminder_buttons = []
        for i, name in enumerate(('5 分钟', '10 分钟', '15 分钟', '30 分钟', '自定义')):
            choices.columnconfigure(i, weight=1, uniform='reminder')
            button = ttk.Radiobutton(choices, text=name, value=name, variable=self.reminder_choice,
                                     style='Segment.TRadiobutton', cursor='hand2')
            button.grid(row=0, column=i, sticky='ew', ipady=px(2), padx=px(2))
            self.reminder_buttons.append(button)
        custom = tk.Frame(schedule, bg=PAPER)
        custom.pack(fill='x', pady=px((8, 0)))
        self.custom_reminder_frame = tk.Frame(custom, bg=PAPER)
        self.custom_reminder_entry = ttk.Entry(self.custom_reminder_frame, textvariable=self.custom_reminder, width=6)
        self.custom_reminder_entry.pack(side='left')
        self.label(self.custom_reminder_frame, '分钟（1–120）', 9, MUTED).pack(side='left', padx=px((8, 0)))
        self.reminder_error = self.label(custom, '', 9, '#a34435', wraplength=320, justify='left')
        self.reminder_error.pack(side='right')
        self.autostart_check = ttk.Checkbutton(schedule, text='随 Windows 登录自动运行', variable=self.autostart,
                                              cursor='hand2')
        self.autostart_check.pack(fill='x', pady=px((4, 0)))
        self.settings_actions = self.action_row(schedule)
        self.daily_duration = self.label(self.settings_actions, '', 10, MUTED)
        self.daily_duration.pack(side='left')
        self.save_button = ttk.Button(self.settings_actions, style='Paper.Primary.TButton', command=self.save)
        self.save_button.pack(side='right')

    def build_about(self, page):
        from PIL import Image, ImageTk

        px = self.px
        canvas = tk.Canvas(page, bg=PAPER, highlightthickness=0)
        scroll = ttk.Scrollbar(page, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        canvas.pack(fill='both', expand=True)
        body = tk.Frame(canvas, bg=PAPER)
        window = canvas.create_window(0, 0, anchor='nw', window=body)

        last_layout = None

        def layout(event):
            nonlocal last_layout
            width = canvas.winfo_width()
            geometry = width, canvas.winfo_height(), body.winfo_reqheight()
            if geometry == last_layout:
                return
            last_layout = geometry
            height = max(canvas.winfo_height(), body.winfo_reqheight())
            canvas.itemconfigure(window, width=width)
            canvas.configure(scrollregion=(0, 0, width, height))
            if height > canvas.winfo_height():
                scroll.place(relx=1, x=px(25), rely=0, relheight=1, anchor='ne')
            else:
                scroll.place_forget()
                canvas.yview_moveto(0)

        canvas.bind('<Configure>', layout)
        body.bind('<Configure>', layout)

        def wheel(event):
            if page.winfo_ismapped():
                canvas.yview_scroll(-int(event.delta / 120), 'units')
        self.root.bind('<MouseWheel>', wheel, add='+')

        with Image.open(Path(__file__).with_name('about.png')) as art:
            self.about_art = ImageTk.PhotoImage(art.resize(px((300, 100)), Image.Resampling.LANCZOS))
        tk.Label(body, image=self.about_art, bg=PAPER, bd=0).pack(pady=px((27, 3)))
        tk.Label(body, text='SleepGate', font=('Segoe UI', 24, 'bold'), bg=PAPER, fg=INK).pack()
        self.label(body, '到了时间，就好好休息。', 10, MUTED).pack(pady=px((1, 19)))
        self.preview_button = ttk.Button(body, text='预览锁屏', image=self.preview_icon, compound='left',
                                         style='About.Paper.Primary.TButton', width=0, command=self.start_preview)
        self.preview_button.pack(pady=px((0, 31)))
        self.label(body, '使用须知', 13, bold=True).pack(anchor='w', pady=px((0, 8)))

        self.faq_items = []
        for title, text in (
            ('关闭窗口后还会运行吗？', '会。点击 × 只会将早睡锁收进系统托盘，计划照常执行。修改截止后到本次限制结束前，不能停用计划或退出程序。'),
            ('锁屏会影响后台任务吗？', '早睡锁只遮挡桌面并限制部分快捷键，不会结束应用。下载和计算可以继续运行。'),
            ('解锁后还会再次锁屏吗？', '本次时段内不会，即使重启电脑也一样。下一个限制时段开始时，早睡锁会自动恢复锁屏。'),
        ):
            if self.faq_items:
                self.divider(body)
            group = tk.Frame(body, bg=PAPER)
            group.pack(fill='x')
            answer = self.label(group, text, 10, MUTED, anchor='w', justify='left', wraplength=560)
            group.bind('<Configure>', lambda e, a=answer: a.configure(wraplength=max(1, e.width-px(20))))
            button = tk.Button(group, text=title, anchor='w', font=(FONT, 11), fg=INK, bg=PAPER,
                               activeforeground=GREEN, activebackground=PALE, relief='flat', bd=0,
                               highlightbackground=PAPER, padx=0, pady=px(13), cursor='hand2',
                               command=lambda a=answer: self.toggle_faq(a))
            button.pack(fill='x')
            arrow = tk.Label(button, image=self.arrows[False], bg=PAPER, cursor='hand2')
            arrow.place(relx=1, rely=.5, anchor='e', x=-px(4))
            arrow.bind('<Button-1>', lambda e, b=button: b.invoke())
            button.arrow = arrow
            self.faq_items.append((button, answer))

        footer = tk.Frame(page, bg=PAPER)
        footer.pack(fill='x', side='bottom', before=canvas, pady=px((8, 18)))
        self.divider(footer)
        self.label(footer, '离线运行　·　免费　·　MIT 许可', 10, MUTED).pack(side='left', pady=px((16, 0)))
        self.folder_button = tk.Button(footer, text='数据目录', image=self.folder_icon, compound='left',
                                       bg=PAPER, fg=GREEN, font=(FONT, 10), activebackground=PALE,
                                       relief='flat', bd=0, highlightbackground=PAPER, cursor='hand2',
                                       command=self.open_data_folder)
        self.folder_button.pack(side='right', pady=px((16, 0)))
        self.notices['help'] = self.label(body, '', 9, MUTED, wraplength=480)
        self.notices['help'].pack(anchor='w')
        self.about_canvas = canvas

    def open_data_folder(self):
        try:
            self.engine.directory.mkdir(parents=True, exist_ok=True)
            os.startfile(self.engine.directory.resolve())
        except OSError as error:
            self.notify('无法打开数据目录：' + str(error), '#a34435', 'help')

    def toggle_faq(self, selected):
        for button, answer in self.faq_items:
            opened = answer is selected and not answer.winfo_manager()
            if opened:
                answer.pack(fill='x', pady=self.px((0, 12)))
            else:
                answer.pack_forget()
            button.arrow.configure(image=self.arrows[opened])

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
        if page == 'help' and hasattr(self, 'about_canvas'):
            self.about_canvas.yview_moveto(1)
        if color == GREEN:
            def expire():
                self.notice_jobs.pop(page, None)
                self.notices[page].configure(text='')
            self.notice_jobs[page] = self.root.after(3000, expire)

    def open_setup(self):
        if self.reject_locked():
            return
        self.book.select(self.pages['settings'])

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
        if getattr(self, '_loading_form', False):
            return
        self.clear_notice('settings')
        self.reminder_error.configure(text='')
        self.update_summary()
        self.refresh_settings_state()

    def refresh_settings_state(self):
        locked = self.engine.commitment_end() is not None
        enabled = self.engine.config['enabled']
        idle = enabled and not self.settings_changed()
        key = (locked, enabled, idle, self.end.get() < self.start.get(), self.reminder_choice.get() == '自定义')
        if key == getattr(self, '_settings_key', None):
            return
        self.save_button.configure(text='已保存' if idle else ('保存修改' if enabled else '保存并启用'),
                                   state='disabled' if idle else 'normal')
        self.disable_button.configure(state='normal' if enabled and not locked else 'disabled')
        if locked:
            self.save_button.configure(text='计划已锁定', state='disabled')
        for widget in getattr(self, 'time_buttons', []):
            widget.configure(state='disabled' if locked else 'normal')
        for name in ('autostart_check', 'custom_reminder_entry'):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.configure(state='disabled' if locked else 'normal')
        for button in self.reminder_buttons:
            button.configure(state='disabled' if locked else 'normal')
        if enabled:
            self.disable_button.pack(side='right')
        else:
            self.disable_button.pack_forget()
        action = '调整计划' if enabled else '设置并启用'
        self.home_button.configure(text='计划已锁定' if locked else action, state='disabled' if locked else 'normal')
        self.overnight_label.configure(text='次日' if self.end.get() < self.start.get() else '')
        if self.reminder_choice.get() == '自定义':
            self.custom_reminder_frame.pack(side='left')
        else:
            self.custom_reminder_frame.pack_forget()
        self._settings_key = key

    def load_form(self):
        c = self.engine.config
        self._loading_form = True
        try:
            self.start.set(c['start'])
            self.end.set(c['end'])
            self.cutoff.set(c['cutoff'])
            self.autostart.set(c['autostart'])
            self.custom_reminder.set(str(c['reminder_minutes']))
            self.reminder_choice.set(f"{c['reminder_minutes']} 分钟" if c['reminder_minutes'] in (5, 10, 15, 30) else '自定义')
        finally:
            self._loading_form = False
        self.clear_notice('settings')
        self.reminder_error.configure(text='')
        self.refresh_settings_state()
        self.update_summary()
        self.refresh_home(getattr(self, 'home_state', {'blocked': False, 'released': False, 'end': None}))

    @staticmethod
    def duration_text(total):
        hours, mins = divmod(total, 60)
        parts = [f'{hours} 小时'] if hours else []
        if mins:
            parts.append(f'{mins} 分钟')
        return ' '.join(parts)

    def update_summary(self):
        start, end, cutoff = self.start.get(), self.end.get(), self.cutoff.get()
        if not all((start, end, cutoff)):
            return
        day = '次日 ' if end < cutoff else ' '
        self.time_hint.configure(text=f'每天 {cutoff} 至{day}{end}，不能修改计划、停用或退出。', fg=MUTED)
        duration = self.duration_text((minutes(end) - minutes(start)) % 1440)
        self.daily_duration.configure(text=f'每天锁屏 {duration}')

    def update_home_label(self, widget, **values):
        if not hasattr(self, '_home_labels'):
            self._home_labels = {}
        previous = self._home_labels.get(widget, {})
        changes = {k: v for k, v in values.items() if previous.get(k) != v}
        if changes:
            widget.configure(**changes)
            self._home_labels[widget] = values

    def refresh_home(self, state):
        self.home_state = state
        c = self.engine.config
        suffix = '次日 ' if c['end'] < c['start'] else ''
        self.update_home_label(self.home_time, text=f"{c['start']}　—　{suffix}{c['end']}")
        reminder = minutes(c['start']) - c['reminder_minutes']
        h, m = divmod(reminder % 1440, 60)
        self.update_home_label(self.home_reminder, text=('前一天 ' if reminder < 0 else '') + f'{h:02d}:{m:02d}')
        end = self.engine.commitment_end()
        self.update_home_label(self.home_cutoff, text=f'已锁定至 {end:%m月%d日 %H:%M}' if end else f"每天 {c['cutoff']}")
        if not c['enabled']:
            title, caption = '尚未启用', '每天计划锁屏'
            value = self.duration_text((minutes(c['end']) - minutes(c['start'])) % 1440)
            detail = '启用后每天执行'
        else:
            now = self.engine.now()
            target = state['end'] if state['blocked'] else next_start(c, now)
            day = '今天' if target.date() == now.date() else '明天'
            seconds = max(0, math.ceil((target - now).total_seconds()))
            value = self.duration_text(seconds // 60) if seconds >= 60 else f'{seconds} 秒'
            if state['blocked']:
                title, caption, action = '正在限制', '距离本次结束还有', '结束'
            else:
                title = '本次已放行' if state['released'] else '计划已启用'
                caption = '距离下次锁屏还有'
                action = '恢复锁屏' if state['released'] else '开始'
            detail = f'{day} {target:%H:%M} {action}'
        self.update_home_label(self.plan_status, text=title, fg=GREEN if c['enabled'] else MUTED)
        self.update_home_label(self.countdown_title, text=caption)
        self.update_home_label(self.countdown_value, text=value, font=(FONT, 26 if len(value) > 8 else 30, 'bold'))
        self.update_home_label(self.countdown_label, text=detail)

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
            variable.set(value)

    def reject_locked(self, page='home'):
        try:
            self.engine.require_editable()
            return False
        except ValueError as error:
            self.refresh_settings_state()
            self.notify(str(error), color=MUTED, page=page)
            return True

    def save(self):
        self.clear_notice('settings')
        self.update_summary()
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
            previous = copy.deepcopy(self.engine.config)
            self.engine.require_editable()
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

    def disable_schedule(self):
        try:
            self.engine.disable()
            self._blocked = False
            self.hide_warning()
            self._last_warning = None
            self.refresh_settings_state()
            self.tick(schedule=False)
            self.notify('定时限制已停用，时间计划已保留。', color=GREEN, page='home')
        except (ValueError, OSError) as error:
            self.refresh_settings_state()
            self.notify('停用失败，原启用状态保留：' + str(error), color='#a34435', page='home')

    def run_background(self):
        self.hide_when_ready = True
        if self.tray is not None:
            if self.tray.ready.is_set() and not self.tray.error:
                self.root.withdraw()
            return
        try:
            self.tray = TrayIcon(Path(__file__).with_name('icon.ico'), self.events)
        except Exception as error:
            self.tray_failed(str(error))
            return
        self.check_tray(time.monotonic() + 3)

    def check_tray(self, deadline):
        # Keep policy checks and painting live while Windows creates the icon.
        if not self.tray.ready.is_set() and time.monotonic() < deadline:
            self.later(25, lambda: self.check_tray(deadline))
        elif self.tray.error or not self.tray.ready.is_set():
            self.tray_failed(self.tray.error or '系统托盘初始化超时')
        elif self.hide_when_ready:
            self.root.withdraw()

    def tray_failed(self, message):
        if self.tray is not None:
            self.tray.close()
            self.tray = None
        self.restore()
        self.notify('无法进入后台，窗口仍保持打开：' + message, color='#a34435')

    def restore(self):
        self.hide_when_ready = False
        self.refresh_settings_state()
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
            self.later(65, self.poll_events)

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
            content_width = min(self.px(1440), width - min(self.px(64), width // 12))
            compact = width < self.px(760) or height < self.px(780)
            gap = lambda value: self.px(round(value * (0.55 if compact else 1)))
            wrap = content_width / self.ui_scale - 16
            content = tk.Frame(win, bg=DARK)
            content.place(relx=0.5, rely=0.5, anchor='center', width=content_width)
            if not compact:
                moon = tk.Canvas(content, width=gap(64), height=gap(54), bg=DARK, highlightthickness=0)
                moon.pack(pady=(0, gap(12)))
                moon.create_oval(6, 6, 52, 52, fill='#f5f0d7', outline='')
                moon.create_oval(18, -4, 62, 40, fill=DARK, outline='')
                moon.create_text(50, 15, text='✦', fill='#bce6c6', font=('Segoe UI Symbol', 11))
                moon.scale('all', 0, 0, self.ui_scale, self.ui_scale)
            self.label(content, '锁屏预览' if preview else 'S L E E P G A T E',
                       9 if compact else 12, '#a4bcad', DARK).pack(pady=(0, gap(22)))
            self.label(content, '今天就到这里。', 22 if compact else 38, '#f5f0d7', DARK, True, wraplength=wrap).pack()
            label = self.label(content, '', 10 if compact else 15, '#d6dfa8', DARK, wraplength=wrap)
            label.pack(pady=(gap(15), gap(42)))
            self.lock_status.append(label)
            if index == 0:
                bar = tk.Frame(content, bg=DARK)
                bar.pack(fill='x', pady=(0, gap(6)))
                self.label(bar, '本次口令 · 64 位', 12, '#bbcec3', DARK).pack(side='left')
                tk.Button(bar, text='换一组', font=(FONT, 12), command=self.refresh_challenge, relief='flat',
                          bg=DARK, fg='#bce6c6', cursor='hand2').pack(side='right')
                code = generate_password() if preview else self.engine.challenge()
                entry = ChallengeInput(content, min(self.ui_scale, height / 795), code, self.unlock_current_window)
                self.lock_entry = entry
                entry.pack(fill='x')
                error = self.label(content, '', 9, '#ffc7aa', DARK, wraplength=wrap)
                error.pack(pady=(gap(8), gap(8)))
                self.lock_errors.append(error)
                ttk.Button(content, text='退出预览' if preview else '解锁本次时段',
                           style='Lock.Secondary.TButton', command=lambda f=entry: self.unlock_current_window(f)).pack()
                if not compact and not preview:
                    self.label(content, '解锁后，本次时段内不再锁屏。下次计划自动恢复。',
                               11, '#bbcec3', DARK, wraplength=wrap).pack(pady=(gap(22), 0))
                self.later(150, lambda field=entry: field.focus_force() if field.winfo_exists() else None)
            else:
                self.label(content, '请在主锁屏窗口输入口令。', 10, '#bbcec3', DARK, wraplength=wrap).pack()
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

    def refresh_challenge(self):
        field = self.lock_entry
        field.challenge = generate_password() if self.preview else self.engine.challenge(refresh=True)
        field.value, field.pos = '', 0
        field.draw()
        field.focus_set()
        self.lock_error('')

    def unlock_current_window(self, entry):
        if self.preview:
            if self.engine.status()['blocked']:
                self.tick(schedule=False)
                return
            self.hide_lock()
            self.restore()
            self.notify('预览已结束，定时设置和应急记录未改变。', color=GREEN, page='help')
            return
        if len(entry.value) != 64:
            return
        try:
            self.engine.unlock_current_window(entry.value)
        except ValueError:
            # Mismatches are shown inline, cooldown is shown in the status line.
            self.update_lock()
            return
        except OSError:
            self.lock_error('保存放行记录失败，请重试。')
            return
        self._blocked = False
        self.hide_lock()
        self.hide_when_ready = False
        self.root.deiconify()
        self.notify('本次时段已放行，下次计划自动恢复。', color=GREEN, page='home')

    def update_lock(self):
        if not self.lock_windows:
            return
        if self.preview:
            text = '预览模式 · 不拦截快捷键 · 不影响应急记录'
        else:
            state = self.engine.status()
            text = f'本次限制至 {state["end"]:%H:%M}' if state['end'] else '正在更新状态…'
            if state['blocked'] and self.lock_entry.challenge != self.engine.challenge():
                self.refresh_challenge()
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
            visible = self.root.winfo_viewable()
            if visible:
                self.refresh_settings_state()
            if self.preview and state['blocked']:
                self.hide_lock()
            self.update_warning()
            self.home_state = state
            if visible and self.pages['home'].winfo_viewable():
                self.refresh_home(state)
            if self.lock_windows and monitors() != self.lock_screens:
                preview = self.preview
                old = self.lock_entry
                self.hide_lock()
                self.show_lock(preview=preview)
                if old and (preview or self.lock_entry.challenge == old.challenge):
                    self.lock_entry.challenge = old.challenge
                    self.lock_entry.value, self.lock_entry.pos = old.value, old.pos
                    self.lock_entry.draw()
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
            self.update_home_label(self.plan_status, text='运行异常', fg='#a34435')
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
        if not args.background or args.preview:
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
