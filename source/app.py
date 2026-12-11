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
import tkinter as tk
from tkinter import ttk, messagebox

from core import VERSION, Engine, DEFAULTS, generate_password, hash_password, strong_password, verify_password, next_start, minutes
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
        tk.Label(self, text='24 小时制 · 滚轮或上下键选择，精确到分钟', font=(FONT, 9), fg=MUTED, bg=BG).pack(anchor='w', padx=px(26))
        self.preview_label = tk.Label(self, font=(FONT, 23, 'bold'), fg=GREEN, bg=BG)
        self.preview_label.pack(pady=(px(16), px(12)))
        card = tk.Frame(self, bg=PAPER, padx=px(22), pady=px(14))
        card.pack(fill='x', padx=px(26))
        self.hour_list = self.minute_list = None
        for heading, count in [('小时', 24), ('分钟', 60)]:
            column = tk.Frame(card, bg=PAPER)
            column.pack(side='left', expand=True, padx=px(10))
            tk.Label(column, text=heading, font=(FONT, 10), bg=PAPER, fg=MUTED).pack(pady=(0, px(8)))
            row = tk.Frame(column, bg=PAPER)
            row.pack()
            choices = tk.Listbox(row, height=5, width=5, font=(FONT, 20), selectmode='browse', exportselection=False,
                                 bg='#f8faf9', fg=INK, selectbackground=GREEN, selectforeground='white',
                                 activestyle='none', borderwidth=0, highlightthickness=0)
            choices.pack(side='left')
            for number in range(count):
                choices.insert('end', f'  {number:02d}')
            scrollbar = ttk.Scrollbar(row, orient='vertical', command=choices.yview)
            scrollbar.pack(side='right', fill='y')
            choices.configure(yscrollcommand=scrollbar.set)
            choices.bind('<<ListboxSelect>>', lambda event: self.update_preview())
            choices.bind('<MouseWheel>', lambda event, widget=choices: self.step(widget, 0 if event.delta == 0 else -int(event.delta / 120) or (-1 if event.delta > 0 else 1)))
            choices.bind('<Up>', lambda event, widget=choices: self.step(widget, -1))
            choices.bind('<Down>', lambda event, widget=choices: self.step(widget, 1))
            if count == 24:
                self.hour_list = choices
            else:
                self.minute_list = choices
        total = minutes(value)
        self.select(self.hour_list, total // 60)
        self.select(self.minute_list, total % 60)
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
        widget.selection_clear(0, 'end')
        widget.selection_set(index)
        widget.activate(index)
        widget.yview_moveto(max(0, index - 2) / widget.size())
        widget.see(index)

    def step(self, widget, amount):
        self.select(widget, (int(widget.curselection()[0]) + amount) % widget.size())
        self.update_preview()
        return 'break'

    def value(self):
        return f'{int(self.hour_list.curselection()[0]):02d}:{int(self.minute_list.curselection()[0]):02d}'

    def update_preview(self):
        if self.hour_list is None or self.minute_list is None or not self.hour_list.curselection() or not self.minute_list.curselection():
            return
        hour = int(self.hour_list.curselection()[0])
        period = '午夜' if hour == 0 else '中午' if hour == 12 else '凌晨' if hour < 6 else '上午' if hour < 12 else '下午' if hour < 18 else '晚上'
        self.preview_label.configure(text=self.value() + ' · ' + period)

    def show(self):
        self.deiconify()
        self.wait_visibility()
        self.grab_set()
        self.hour_list.focus_set()
        self.wait_window()
        return self.result

    def confirm(self):
        self.result = self.value()
        self.cancel()

    def cancel(self):
        self.grab_release()
        self.destroy()


class SaveConfirmation(tk.Toplevel):
    """Check that the user can retrieve the password that will take effect."""
    def __init__(self, parent, record, replacing, scale):
        super().__init__(parent)
        self.withdraw()
        self.parent = parent
        self.record = record
        self.result = False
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
        label(header, '保存之前，先留好口令', 18, bg=BG, bold=True).pack(anchor='w')
        label(header, '先备份，再核对。确认后才会写入设置。', 10, MUTED, BG).pack(anchor='w', pady=(px(7), 0))
        card = tk.Frame(self, bg=PAPER, padx=px(22), pady=px(20))
        card.pack(fill='x', padx=px(28))
        label(card, '01  把口令保存在其他地方', 11, GREEN, bold=True).pack(anchor='w')
        label(card, '请先保存到手机、密码管理器或其他可找回的位置。\n软件只保存摘要，无法替你找回原文。',
              9, MUTED).pack(anchor='w', pady=(px(8), px(10)))
        self.backed_up = tk.BooleanVar(value=False)
        ttk.Checkbutton(card, text='我已将本次口令保存到其他位置', variable=self.backed_up, cursor='hand2').pack(anchor='w')
        tk.Frame(card, height=px(1), bg=PALE).pack(fill='x', pady=px(18))
        label(card, '02  粘贴并核对本次口令', 11, GREEN, bold=True).pack(anchor='w')
        explanation = '你正在设置新口令，请粘贴本次的新口令。' if replacing else '本次沿用已有口令，请从你的备份中复制后粘贴。'
        label(card, explanation, 9, MUTED).pack(anchor='w', pady=(px(8), px(10)))
        self.entry = ttk.Entry(card, show='•', font=(FONT, 11), width=48)
        self.entry.pack(fill='x')
        options = tk.Frame(card, bg=PAPER)
        options.pack(fill='x', pady=(px(8), 0))
        self.visible = tk.BooleanVar(value=False)
        ttk.Checkbutton(options, text='显示口令', variable=self.visible, cursor='hand2',
                        command=lambda: self.entry.configure(show='' if self.visible.get() else '•')).pack(side='left')
        label(options, '支持 Ctrl+V 粘贴', 9, MUTED).pack(side='right')
        self.error = label(card, '', 9, '#a34435', height=2, wraplength=px(430))
        self.error.pack(fill='x', pady=(px(8), 0))
        actions = tk.Frame(self, bg=BG)
        actions.pack(fill='x', padx=px(28), pady=px(20))
        self.confirm_button = ttk.Button(actions, text='核对并保存', style='Primary.TButton', cursor='hand2', command=self.confirm)
        self.confirm_button.pack(side='right')
        ttk.Button(actions, text='取消', style='Secondary.TButton', cursor='hand2', command=self.cancel).pack(side='right', padx=px(10))
        self.bind('<Escape>', lambda event: self.cancel())
        self.bind('<Return>', lambda event: self.confirm())
        self.update_idletasks()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        _, (left, top, available_width, available_height) = desktop_layout()
        x = max(left, min(parent.winfo_rootx() + (parent.winfo_width() - width) // 2, left + available_width - width))
        y = max(top, min(parent.winfo_rooty() + (parent.winfo_height() - height) // 2, top + available_height - height))
        self.geometry(f'{width}x{height}{x:+d}{y:+d}')

    def show(self):
        self.deiconify()
        self.wait_visibility()
        self.grab_set()
        self.entry.focus_set()
        self.wait_window()
        return self.result

    def confirm(self):
        if not self.backed_up.get():
            self.error.configure(text='请先把口令保存在其他位置，并勾选备份确认。')
            return
        if not verify_password(self.entry.get(), self.record):
            self.error.configure(text='口令核对不一致，请从备份中重新粘贴。设置尚未保存。')
            self.entry.focus_set()
            self.entry.selection_range(0, 'end')
            return
        self.finish(True)

    def cancel(self):
        self.finish(False)

    def finish(self, result):
        self.result = result
        self.entry.delete(0, 'end')
        self.record = None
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
        self.tray = None
        self.events = queue.Queue()
        self.reopen_event = reopen_event
        self.lock_windows = []
        self.lock_status = []
        self.lock_errors = []
        self.preview = False
        self.preview_deadline = 0
        self._blocked = False
        self._last_warning = None
        self.warning_window = None
        self.warning_start = None
        self.warning_countdown = None
        self.guard = KeyboardGuard(lambda: self._blocked and self.engine.config['keyboard_guard'] and not self.safe_test)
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
            root.after(100, self.run_background)
        root.after(300, self.tick)
        root.after(150, self.poll_events)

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
        for field in ('TEntry', 'TSpinbox'):
            style.configure(field, fieldbackground='#f8faf9', bordercolor='#d5dfd9',
                            lightcolor='#d5dfd9', darkcolor='#d5dfd9', padding=self.px(8), arrowsize=self.px(14))
            style.map(field, bordercolor=[('focus', GREEN)])
        for name, normal, hover, pressed, foreground in (
                ('Primary', GREEN, '#3c7963', '#285743', 'white'),
                ('Secondary', PALE, '#dce9e0', '#cdded3', INK)):
            element = 'SleepGate.' + name
            style.element_create(element, 'image', rounded(normal),
                                 ('pressed', rounded(pressed)), ('active', rounded(hover)),
                                 ('focus', rounded(normal, '#78a28e')), border=self.px(8), padding=0, sticky='nsew')
            style.layout(name + '.TButton', [(element, {'sticky': 'nsew', 'children': [
                ('Button.padding', {'sticky': 'nsew', 'children': [('Button.label', {'sticky': 'nsew'})]})]})])
            style.configure(name + '.TButton', foreground=foreground, padding=self.px((16, 11)),
                            font=(FONT, 10, 'bold' if name == 'Primary' else 'normal'), anchor='center',
                            relief='flat', shiftrelief=0)
        style.configure('Paper.Secondary.TButton', background=PAPER)
        style.configure('Lock.Secondary.TButton', background=DARK)
        style.configure('Lock.Primary.TButton', background=DARK)
        style.configure('Time.Secondary.TButton', background=PAPER, font=(FONT, 20), padding=self.px((14, 10)))

    def label(self, parent, text, size=10, color=INK, bg=PAPER, bold=False, **kwargs):
        if 'wraplength' in kwargs:
            kwargs['wraplength'] = self.px(kwargs['wraplength'])
        return tk.Label(parent, text=text, font=(FONT, size, 'bold' if bold else 'normal'), fg=color, bg=bg, **kwargs)

    def build(self):
        sidebar = tk.Frame(self.root, bg=DARK, width=self.px(256))
        sidebar.pack(side='left', fill='y')
        sidebar.pack_propagate(False)
        moon = tk.Canvas(sidebar, width=self.px(100), height=self.px(100), bg=DARK, highlightthickness=0)
        moon.pack(anchor='w', padx=self.px(30), pady=self.px((35, 8)))
        moon.create_oval(10, 10, 81, 81, fill='#e3dbaa', outline='')
        moon.create_oval(35, 0, 92, 59, fill=DARK, outline='')
        moon.create_oval(78, 22, 82, 26, fill='#91ab8f', outline='')
        moon.scale('all', 0, 0, self.ui_scale, self.ui_scale)
        self.label(sidebar, '早睡锁', 24, 'white', DARK, True).pack(anchor='w', padx=self.px(30))
        self.label(sidebar, 'S L E E P G A T E', 10, '#9fbaac', DARK).pack(anchor='w', padx=self.px(32), pady=self.px((7, 28)))
        self.sidebar_time = self.label(sidebar, '23:00', 37, '#f5f1d7', DARK, True)
        self.sidebar_time.pack(anchor='w', padx=self.px(29))
        self.sidebar_end = self.label(sidebar, '至次日 07:00', 11, '#baccc1', DARK)
        self.sidebar_end.pack(anchor='w', padx=self.px(32), pady=self.px((0, 25)))
        tk.Frame(sidebar, height=1, bg='#375048').pack(fill='x', padx=self.px(30))
        self.status_label = self.label(sidebar, '尚未启用', 13, '#d5dfb6', DARK, True, justify='left', wraplength=200)
        self.status_label.pack(anchor='w', padx=self.px(30), pady=self.px((24, 10)))
        self.countdown_label = self.label(sidebar, '设置好后，再保存启用。', 10, '#baccc1', DARK, wraplength=195, justify='left')
        self.countdown_label.pack(anchor='w', padx=self.px(30))
        self.label(sidebar, f'离线运行 · 免费\nv{VERSION}', 9, '#92aaa0', DARK, justify='left').pack(side='bottom', anchor='w', padx=self.px(30), pady=self.px(28))

        area = tk.Frame(self.root, bg=BG)
        area.pack(side='left', fill='both', expand=True, padx=self.px(28), pady=self.px(25))
        self.label(area, '到点，把夜晚留给休息。', 20, INK, BG, True).pack(anchor='w')
        self.label(area, '自动限制电脑交互，后台程序继续运行。', 10, MUTED, BG).pack(anchor='w', pady=self.px((8, 20)))
        book = self.book = ttk.Notebook(area)
        book.pack(fill='both', expand=True)
        schedule = ttk.Frame(book, style='Paper.TFrame', padding=self.px(22))
        security = ttk.Frame(book, style='Paper.TFrame', padding=self.px(22))
        about = ttk.Frame(book, style='Paper.TFrame', padding=self.px(22))
        book.add(schedule, text='时间与规则')
        book.add(security, text='应急口令')
        book.add(about, text='运行说明')

        self.enabled = tk.BooleanVar()
        self.start = tk.StringVar()
        self.end = tk.StringVar()
        self.days = [tk.BooleanVar() for _ in range(7)]
        self.autostart = tk.BooleanVar()
        self.keyboard = tk.BooleanVar()
        self.new_password = tk.StringVar()
        self.repeat_password = tk.StringVar()
        self.show_password = tk.BooleanVar()

        ttk.Checkbutton(schedule, text='启用定时限制（保存后生效）', variable=self.enabled).pack(anchor='w', pady=self.px((0, 20)))
        times = tk.Frame(schedule, bg=PAPER)
        times.pack(fill='x')
        self.time_buttons = []
        for caption, variable in [('开始时间', self.start), ('结束时间', self.end)]:
            col = tk.Frame(times, bg=PAPER)
            col.pack(side='left', padx=self.px((0, 28)))
            self.label(col, caption, color=MUTED).pack(anchor='w', pady=self.px((0, 7)))
            button = ttk.Button(col, textvariable=variable, width=8, style='Time.Secondary.TButton', cursor='hand2',
                                command=lambda v=variable, title=caption: self.pick_time(v, title))
            button.pack(anchor='w')
            self.time_buttons.append(button)
        self.label(schedule, '点击选择时间 · 00:00 是午夜，12:00 是中午。\n结束早于开始时，自动跨到次日。', 9, MUTED, justify='left').pack(anchor='w', pady=self.px((10, 18)))
        self.label(schedule, '在哪些天的晚上开始', 10, INK, bold=True).pack(anchor='w', pady=self.px((0, 8)))
        week = tk.Frame(schedule, bg=PAPER)
        week.pack(anchor='w')
        for i, text in enumerate(('一', '二', '三', '四', '五', '六', '日')):
            ttk.Checkbutton(week, text=text, variable=self.days[i]).pack(side='left', padx=self.px((0, 11)))
        self.label(schedule, '口令解锁后，本次时段不再限制；下一次计划自动恢复。', 9, MUTED).pack(anchor='w', pady=self.px((18, 14)))
        ttk.Checkbutton(schedule, text='随 Windows 登录自动运行', variable=self.autostart).pack(anchor='w', pady=self.px(5))
        ttk.Checkbutton(schedule, text='限制期间拦截 Alt+Tab、Win 键等常用切换快捷键', variable=self.keyboard).pack(anchor='w', pady=self.px(5))
        self.label(schedule, '锁屏覆盖所有显示器；关闭主窗口后仍在托盘继续运行。', 9, MUTED, wraplength=590, justify='left').pack(anchor='w', pady=self.px((17, 0)))

        self.password_hint = self.label(security, '', 11, INK, bold=True)
        self.password_hint.pack(anchor='w', pady=self.px((0, 14)))
        self.label(security, '新口令（保留空白则沿用原口令）', color=MUTED).pack(anchor='w', pady=self.px((0, 6)))
        self.password_entry = ttk.Entry(security, textvariable=self.new_password, show='•', width=50)
        self.password_entry.pack(fill='x')
        self.label(security, '再次输入', color=MUTED).pack(anchor='w', pady=self.px((14, 6)))
        self.repeat_entry = ttk.Entry(security, textvariable=self.repeat_password, show='•', width=50)
        self.repeat_entry.pack(fill='x')
        controls = tk.Frame(security, bg=PAPER)
        controls.pack(fill='x', pady=self.px(13))
        ttk.Checkbutton(controls, text='显示口令', variable=self.show_password, command=self.toggle_password).pack(side='left')
        ttk.Button(controls, text='生成 64 位随机口令', style='Paper.Secondary.TButton', command=self.generate).pack(side='right')
        self.label(security, '至少 16 位，包含字母、数字、符号中的两类；\n或使用至少 24 位的长口令。', 9, MUTED, justify='left').pack(anchor='w', pady=self.px((0, 15)))
        self.label(security, '建议把随机口令存在离床较远的位置。\n需要时可以取用，也让顺手解锁多一道门槛。', 10, INK, justify='left').pack(anchor='w', pady=self.px((0, 15)))
        self.label(security, '随机生成 64 位，混合大小写字母、数字和符号。\n每次保存前需确认已备份，并核对本次生效的口令。\n忘记旧口令可设置新口令，本机仅保存加盐摘要。', 9, MUTED, justify='left').pack(anchor='w')

        body = ('1. 首次启动默认关闭限制；设置口令并保存后才会生效。\n\n'
                '2. 保存前请备份并核对即将生效的口令，支持粘贴。\n   最小化或收进托盘后，到点仍会自动限制。\n\n'
                '3. 到点全屏遮挡，后台下载、计算和未保存文件保持运行。\n   没有强制关机，也不结束你的工作程序。\n\n'
                '4. 点 X 只收进托盘。需退出时，右键托盘月亮图标选择\n   “退出并停用定时限制”；下次需手动重新启用。\n\n'
                '5. 到点前五分钟会弹出提醒。锁屏后输对口令，\n   本次时段不再限制，下一次计划仍会自动开始。')
        self.label(about, body, 10, INK, justify='left').pack(anchor='w')
        self.label(about, '数据位置：' + str(self.engine.directory), 9, MUTED, wraplength=580, justify='left').pack(anchor='w', pady=self.px((20, 0)))

        self.notice = self.label(area, '首次使用：先设应急口令，再保存并启用。', 9, MUTED, BG, wraplength=650, justify='left')
        self.notice.pack(anchor='w', pady=self.px((13, 9)))
        actions = tk.Frame(area, bg=BG)
        actions.pack(fill='x')
        ttk.Button(actions, text='保存设置', style='Primary.TButton', command=self.save).pack(side='left')
        ttk.Button(actions, text='预览锁屏 · 20 秒', style='Secondary.TButton', command=self.start_preview).pack(side='left', padx=self.px(12))
        ttk.Button(actions, text='后台运行', style='Secondary.TButton', command=self.run_background).pack(side='left')
        # Reserve footer space before the expanding page, including on smaller displays.
        actions.pack_configure(side='bottom', before=book)
        self.notice.pack_configure(side='bottom', before=book)

    def load_form(self):
        c = self.engine.config
        self.enabled.set(c['enabled'])
        self.start.set(c['start'])
        self.end.set(c['end'])
        self.autostart.set(c['autostart'])
        self.keyboard.set(c['keyboard_guard'])
        for i, var in enumerate(self.days):
            var.set(i in c['days'])
        self.password_hint.configure(text='已设置应急口令' if c.get('password') else '尚未设置应急口令')

    def toggle_password(self):
        for entry in (self.password_entry, self.repeat_entry):
            entry.configure(show='' if self.show_password.get() else '•')

    def pick_time(self, variable, caption):
        self.hide_warning()
        value = TimePicker(self.root, variable.get(), caption, self.ui_scale).show()
        if value is not None:
            variable.set(value)

    def generate(self):
        value = generate_password()
        self.new_password.set(value)
        self.repeat_password.set(value)
        self.show_password.set(True)
        self.toggle_password()
        self.notice.configure(text='已生成口令。请先妥善保存，再点击“保存设置”。', fg=GREEN)

    def save(self):
        try:
            candidate = copy.deepcopy(self.engine.config)
            candidate.update(enabled=self.enabled.get(), start=self.start.get(), end=self.end.get(),
                             days=[i for i, v in enumerate(self.days) if v.get()],
                             autostart=self.autostart.get(), keyboard_guard=self.keyboard.get())
            if self.new_password.get():
                if self.new_password.get() != self.repeat_password.get():
                    raise ValueError('两次输入的口令不一致。')
                candidate['password'] = hash_password(self.new_password.get())
            elif self.repeat_password.get():
                raise ValueError('请输入新口令，或将两个口令框都留空。')
            from core import validate
            validate(candidate)
            if not candidate.get('password'):
                raise ValueError('请先在“应急口令”设置口令，再确认备份并保存。')
            if not self.confirm_save(candidate):
                self.notice.configure(text='已取消保存，当前设置未改变。', fg=MUTED)
                return
            previous = copy.deepcopy(self.engine.config)
            self.engine.save(candidate)
            try:
                if not self.safe_test:
                    set_autostart(candidate['enabled'] and candidate['autostart'])
            except OSError:
                self.engine.save(previous)
                raise
            self.new_password.set('')
            self.repeat_password.set('')
            self.load_form()
            self.notice.configure(text='设置已保存。' + ('定时限制已启用。' if candidate['enabled'] else '当前未启用限制。'), fg=GREEN)
            self.tick(schedule=False)
        except (ValueError, OSError) as e:
            self.notice.configure(text=str(e), fg='#a34435')

    def confirm_save(self, candidate):
        return SaveConfirmation(self.root, candidate['password'], bool(self.new_password.get()), self.ui_scale).show()

    def run_background(self):
        try:
            if self.tray is None:
                self.tray = TrayIcon(Path(__file__).with_name('icon.ico'), self.events)
            self.root.withdraw()
        except Exception as e:
            self.restore()
            self.notice.configure(text='无法进入后台，窗口仍保持打开：' + str(e), fg='#a34435')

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
            self.root.after(150, self.poll_events)

    def quit(self):
        try:
            self.engine.disable()
        except (ValueError, OSError) as e:
            self.restore()
            self.notice.configure(text='无法停用定时限制，程序仍在运行：' + str(e), fg='#a34435')
            return False
        self.shutdown()
        return True

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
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
        start = next_start(self.engine.config, now)
        seconds = (start - now).total_seconds() if start is not None else 0
        due = 0 < seconds <= 300 and not self.lock_windows and not self._blocked
        if self.warning_window is not None and (not due or self.warning_start != start):
            self.hide_warning()
        if due and start != self._last_warning and self.root.grab_current() is None:
            self.show_warning(start)
            self._last_warning = start
        if self.warning_countdown is not None:
            self.warning_countdown.configure(text=format_duration(seconds))

    def start_preview(self):
        if self.lock_windows:
            return
        self.preview_deadline = time.monotonic() + 20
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
            win.protocol('WM_DELETE_WINDOW', self.hide_lock if preview else lambda: None)
            if preview:
                win.bind('<Escape>', lambda e: self.hide_lock())
                win.bind('<Alt-F4>', lambda e: self.hide_lock())
            content = tk.Frame(win, bg=DARK)
            content.place(relx=0.5, rely=0.5, anchor='center')
            self.label(content, 'S L E E P G A T E', 10, '#a4bcad', DARK).pack(pady=self.px((0, 22)))
            self.label(content, '今天就到这里。', 34, '#f5f0d7', DARK, True).pack()
            self.label(content, '电脑替你守住时间，接下来安心休息。', 12, '#bbcec3', DARK).pack(pady=self.px((17, 18)))
            label = self.label(content, '', 11, '#d6dfa8', DARK)
            label.pack(pady=self.px((0, 20)))
            self.lock_status.append(label)
            if preview:
                self.label(content, '全屏预览 · 不拦截快捷键 · 20 秒后自动关闭', 10, '#bbcec3', DARK).pack(pady=self.px((0, 18)))
                ttk.Button(content, text='结束预览（也可按 Esc）', style='Lock.Secondary.TButton', command=self.hide_lock).pack()
            elif index == 0:
                self.label(content, '输入口令，本次时段不再限制；下次计划自动恢复。', 10, '#bbcec3', DARK).pack(pady=self.px((0, 10)))
                entry = ttk.Entry(content, show='•', width=40, font=(FONT, 12))
                entry.pack(ipady=self.px(3))
                entry.bind('<Return>', lambda e, field=entry: self.unlock_current_window(field))
                error = self.label(content, '', 9, '#ffc7aa', DARK, wraplength=600)
                error.pack(pady=self.px((8, 8)))
                self.lock_errors.append(error)
                ttk.Button(content, text='解锁本次时段', style='Lock.Primary.TButton', command=lambda f=entry: self.unlock_current_window(f)).pack()
                win.after(150, entry.focus_force)
            else:
                self.label(content, '请在主锁屏窗口输入应急口令。', 10, '#bbcec3', DARK).pack()
            position_overlay(win, (x, y, width, height))
        if preview:
            self.lock_windows[0].after_idle(self.lock_windows[0].focus_force)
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
        self.preview = False
        self.lock_screens = None

    def lock_error(self, text):
        for label in self.lock_errors:
            label.configure(text=text)

    def unlock_current_window(self, entry):
        try:
            self.engine.unlock_current_window(entry.get())
            entry.delete(0, 'end')
            self._blocked = False
            self.hide_lock()
            self.root.deiconify()
            self.notice.configure(text='本次时段已放行，不再限制；下一次计划会自动开始。', fg=GREEN)
        except (ValueError, OSError) as e:
            self.lock_error(str(e))
            entry.delete(0, 'end')

    def update_lock(self):
        if not self.lock_windows:
            return
        if self.preview:
            text = '正式启用后，按你保存的时段自动运行。'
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
            c = self.engine.config
            self.update_warning()
            self.sidebar_time.configure(text=c['start'])
            suffix = '次日 ' if c['end'] < c['start'] else ''
            self.sidebar_end.configure(text='至' + suffix + c['end'])
            if self.preview and time.monotonic() >= self.preview_deadline:
                self.hide_lock()
            if self.lock_windows and monitors() != self.lock_screens:
                preview = self.preview
                self.hide_lock()
                self.show_lock(preview=preview)
            if state['blocked']:
                self.status_label.configure(text='正在限制')
                self.countdown_label.configure(text=f'本次至 {state["end"]:%H:%M}\n输入口令可应急放行。')
                if not self.lock_windows:
                    self.show_lock()
            elif state['released']:
                self.status_label.configure(text='本次时段已放行')
                self.countdown_label.configure(text='本次不再限制。\n下一次计划自动开始。')
                if self.lock_windows and not self.preview:
                    self.hide_lock()
            else:
                self.status_label.configure(text='计划已启用' if c['enabled'] else '尚未启用')
                self.countdown_label.configure(text='到点自动限制。\n当前可正常使用。' if c['enabled'] else '设置好后，再保存启用。')
                if self.lock_windows and not self.preview:
                    self.hide_lock()
            if self.lock_windows:
                self.update_lock()
            if self.guard_error:
                self.notice.configure(text='快捷键保护不可用：' + self.guard_error, fg='#a34435')
            self.last_exception = None
        except Exception as e:
            self.last_exception = str(e)
            self.notice.configure(text='运行异常，请检查数据文件：' + str(e), fg='#a34435')
            self.log_exception()
        finally:
            if schedule and not self.closing:
                self.root.after(700, self.tick)

    def log_exception(self):
        try:
            self.engine.directory.mkdir(parents=True, exist_ok=True)
            with (self.engine.directory / 'error.log').open('a', encoding='utf-8') as f:
                traceback.print_exc(file=f)
        except OSError:
            pass

    def callback_error(self, exc, value, tb):
        self.notice.configure(text='操作失败：' + str(value), fg='#a34435')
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
            root.after(150, app.start_preview)
        root.mainloop()
        singleton.close()
    except Exception as e:
        messagebox.showerror('早睡锁未能启动', f'{e}\n\n数据目录：{args.data_dir}\n本次没有启用任何新的限制。', parent=root)
        root.destroy()
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
