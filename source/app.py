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
from tkinter import ttk, messagebox, simpledialog

from core import VERSION, Engine, DEFAULTS, generate_password, hash_password, strong_password
from platform_windows import KeyboardGuard, SingleInstance, TrayIcon, desktop_layout, monitors, position_overlay, set_autostart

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
        root.protocol('WM_DELETE_WINDOW', self.quit)
        root.report_callback_exception = self.callback_error
        self.configure_styles()
        self.build()
        self.load_form()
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
        self.emergency_minutes = tk.StringVar()
        self.max_emergencies = tk.StringVar()
        self.autostart = tk.BooleanVar()
        self.keyboard = tk.BooleanVar()
        self.new_password = tk.StringVar()
        self.repeat_password = tk.StringVar()
        self.show_password = tk.BooleanVar()

        ttk.Checkbutton(schedule, text='启用定时限制（保存后生效）', variable=self.enabled).pack(anchor='w', pady=self.px((0, 20)))
        times = tk.Frame(schedule, bg=PAPER)
        times.pack(fill='x')
        for caption, variable in [('开始时间', self.start), ('结束时间', self.end)]:
            col = tk.Frame(times, bg=PAPER)
            col.pack(side='left', padx=self.px((0, 28)))
            self.label(col, caption, color=MUTED).pack(anchor='w', pady=self.px((0, 7)))
            ttk.Entry(col, textvariable=variable, width=13, font=(FONT, 17)).pack(anchor='w')
        self.label(schedule, '结束早于开始时，自动跨到次日。', 9, MUTED).pack(anchor='w', pady=self.px((10, 18)))
        self.label(schedule, '在哪些天的晚上开始', 10, INK, bold=True).pack(anchor='w', pady=self.px((0, 8)))
        week = tk.Frame(schedule, bg=PAPER)
        week.pack(anchor='w')
        for i, text in enumerate(('一', '二', '三', '四', '五', '六', '日')):
            ttk.Checkbutton(week, text=text, variable=self.days[i]).pack(side='left', padx=self.px((0, 11)))
        limits = tk.Frame(schedule, bg=PAPER)
        limits.pack(fill='x', pady=self.px((20, 17)))
        self.label(limits, '每次应急放行').pack(side='left')
        ttk.Spinbox(limits, from_=1, to=120, width=5, textvariable=self.emergency_minutes).pack(side='left', padx=self.px(9))
        self.label(limits, '分钟，每个夜间时段最多').pack(side='left')
        ttk.Spinbox(limits, from_=1, to=10, width=4, textvariable=self.max_emergencies).pack(side='left', padx=self.px(9))
        self.label(limits, '次').pack(side='left')
        ttk.Checkbutton(schedule, text='随 Windows 登录自动运行', variable=self.autostart).pack(anchor='w', pady=self.px(5))
        ttk.Checkbutton(schedule, text='限制期间拦截 Alt+Tab、Win 键等常用切换快捷键', variable=self.keyboard).pack(anchor='w', pady=self.px(5))
        self.label(schedule, '锁屏覆盖所有显示器；应急结束后会自动重新限制。', 9, MUTED, wraplength=590, justify='left').pack(anchor='w', pady=self.px((17, 0)))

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
        ttk.Button(controls, text='生成 32 位复杂口令', style='Paper.Secondary.TButton', command=self.generate).pack(side='right')
        self.label(security, '至少 16 位，包含字母、数字、符号中的两类；\n或使用至少 24 位的长口令。', 9, MUTED, justify='left').pack(anchor='w', pady=self.px((0, 15)))
        self.label(security, '建议把随机口令存在离床较远的位置。\n需要时可以取用，也让顺手解锁多一道门槛。', 10, INK, justify='left').pack(anchor='w', pady=self.px((0, 15)))
        self.label(security, '只在本机保存加盐口令摘要，不保存明文。\n请自行保存口令：忘记后没有在线找回功能。', 9, MUTED, justify='left').pack(anchor='w')

        body = ('1. 首次启动默认关闭限制；设置口令并保存后才会生效。\n\n'
                '2. 右上角 X 和“退出程序”都会真正退出。若需继续定时\n   运行，请点“后台运行”收进托盘，任务栏不留窗口。\n\n'
                '3. 到点全屏遮挡，后台下载、计算和未保存文件保持运行。\n   没有强制关机，也不结束你的工作程序。\n\n'
                '4. 这是个人自律工具。Windows 安全界面、管理员结束\n   进程或修改系统时间，仍可能绕过限制。\n\n'
                '5. 锁屏里保留“验证口令后停用”，用于持续处理急事。\n   临时放行次数按整段夜间计算，跨过午夜不会重置。')
        self.label(about, body, 10, INK, justify='left').pack(anchor='w')
        self.label(about, '数据位置：' + str(self.engine.directory), 9, MUTED, wraplength=580, justify='left').pack(anchor='w', pady=self.px((20, 0)))

        self.notice = self.label(area, '首次使用：先设应急口令，再保存并启用。', 9, MUTED, BG, wraplength=650, justify='left')
        self.notice.pack(anchor='w', pady=self.px((13, 9)))
        actions = tk.Frame(area, bg=BG)
        actions.pack(fill='x')
        ttk.Button(actions, text='保存设置', style='Primary.TButton', command=self.save).pack(side='left')
        ttk.Button(actions, text='预览锁屏 · 20 秒', style='Secondary.TButton', command=self.start_preview).pack(side='left', padx=self.px(12))
        ttk.Button(actions, text='后台运行', style='Secondary.TButton', command=self.run_background).pack(side='left')
        ttk.Button(actions, text='退出程序', style='Secondary.TButton', command=self.quit).pack(side='right')
        # Reserve footer space before the expanding page, including on smaller displays.
        actions.pack_configure(side='bottom', before=book)
        self.notice.pack_configure(side='bottom', before=book)

    def load_form(self):
        c = self.engine.config
        self.enabled.set(c['enabled'])
        self.start.set(c['start'])
        self.end.set(c['end'])
        self.emergency_minutes.set(str(c['emergency_minutes']))
        self.max_emergencies.set(str(c['max_emergencies']))
        self.autostart.set(c['autostart'])
        self.keyboard.set(c['keyboard_guard'])
        for i, var in enumerate(self.days):
            var.set(i in c['days'])
        self.password_hint.configure(text='已设置应急口令' if c.get('password') else '尚未设置应急口令')

    def toggle_password(self):
        for entry in (self.password_entry, self.repeat_entry):
            entry.configure(show='' if self.show_password.get() else '•')

    def generate(self):
        value = generate_password()
        self.new_password.set(value)
        self.repeat_password.set(value)
        self.show_password.set(True)
        self.toggle_password()
        self.notice.configure(text='已生成口令。请先妥善保存，再点击“保存设置”。', fg=GREEN)

    def ask_auth(self, title):
        retry = self.engine.retry_seconds()
        if retry > 0:
            messagebox.showerror('稍后再试', f'连续尝试过多，请 {math.ceil(retry)} 秒后再试。', parent=self.root)
            return False
        value = simpledialog.askstring(title, '请输入当前应急口令：', show='•', parent=self.root)
        if value is None:
            return False
        if not self.engine.authenticate(value):
            messagebox.showerror('口令不正确', '口令不正确，设置未改变。', parent=self.root)
            return False
        return True

    def save(self):
        try:
            candidate = copy.deepcopy(self.engine.config)
            candidate.update(enabled=self.enabled.get(), start=self.start.get(), end=self.end.get(),
                             days=[i for i, v in enumerate(self.days) if v.get()],
                             emergency_minutes=int(self.emergency_minutes.get()),
                             max_emergencies=int(self.max_emergencies.get()),
                             autostart=self.autostart.get(), keyboard_guard=self.keyboard.get())
            if self.new_password.get():
                if self.new_password.get() != self.repeat_password.get():
                    raise ValueError('两次输入的口令不一致。')
                candidate['password'] = hash_password(self.new_password.get())
            elif self.repeat_password.get():
                raise ValueError('请输入新口令，或将两个口令框都留空。')
            from core import validate
            validate(candidate)
            if self.engine.config['enabled'] and not self.ask_auth('修改计划需要口令'):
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
                self.restore()
                self.quit()
        if not self.closing:
            self.root.after(150, self.poll_events)

    def quit(self):
        if self.engine.config['enabled'] and not self.ask_auth('退出需要口令'):
            return
        self.shutdown()

    def shutdown(self):
        if self.closing:
            return
        self.closing = True
        self._blocked = False
        self.guard.close()
        if self.tray is not None:
            self.tray.close()
            self.tray = None
        self.hide_lock()
        self.root.destroy()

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
                self.label(content, '遇到急事？输入应急口令后立即临时放行。', 10, '#bbcec3', DARK).pack(pady=self.px((0, 10)))
                entry = ttk.Entry(content, show='•', width=40, font=(FONT, 12))
                entry.pack(ipady=self.px(3))
                entry.bind('<Return>', lambda e, field=entry: self.emergency(field))
                error = self.label(content, '', 9, '#ffc7aa', DARK, wraplength=600)
                error.pack(pady=self.px((8, 8)))
                self.lock_errors.append(error)
                ttk.Button(content, text=f'应急放行 {self.engine.config["emergency_minutes"]} 分钟', style='Lock.Primary.TButton', command=lambda f=entry: self.emergency(f)).pack()
                tk.Button(content, text='验证口令后停用限制', fg='#b7c8c0', bg=DARK, activebackground=DARK, activeforeground='white', relief='flat', bd=0, cursor='hand2', font=(FONT, 9), command=lambda f=entry: self.disable_from_lock(f)).pack(pady=self.px((14, 0)))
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

    def emergency(self, entry):
        try:
            self.engine.emergency(entry.get())
            entry.delete(0, 'end')
            self._blocked = False
            self.hide_lock()
            self.root.deiconify()
            self.notice.configure(text='临时放行已开始，时间结束后会自动重新限制。', fg=GREEN)
        except (ValueError, OSError) as e:
            self.lock_error(str(e))
            entry.delete(0, 'end')

    def disable_from_lock(self, entry):
        try:
            if not self.engine.authenticate(entry.get()):
                self.lock_error('口令不正确或尝试过于频繁。')
                entry.delete(0, 'end')
                return
            candidate = copy.deepcopy(self.engine.config)
            candidate['enabled'] = False
            previous = copy.deepcopy(self.engine.config)
            self.engine.save(candidate)
            try:
                if not self.safe_test:
                    set_autostart(False)
            except OSError:
                self.engine.save(previous)
                raise
            self._blocked = False
            self.hide_lock()
            self.load_form()
            self.root.deiconify()
            self.notice.configure(text='已验证口令并停用限制。需要时请重新启用。', fg=GREEN)
        except (ValueError, OSError) as e:
            self.lock_error(str(e))

    def update_lock(self):
        if not self.lock_windows:
            return
        if self.preview:
            text = '正式启用后，按你保存的时段自动运行。'
        else:
            state = self.engine.status()
            text = f'本次限制至 {state["end"]:%H:%M}  ·  应急已用 {state["used"]}/{self.engine.config["max_emergencies"]} 次' if state['end'] else '正在更新状态…'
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
            elif state['grace_seconds'] > 0:
                self.status_label.configure(text='应急放行中')
                self.countdown_label.configure(text=f'剩余 {format_duration(state["grace_seconds"])}\n结束后自动恢复限制。')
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
