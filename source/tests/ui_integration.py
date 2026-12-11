"""Exercise the real Tk UI without enabling live desktop restrictions or autostart."""
from datetime import datetime, timedelta
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import sys
import tempfile
import tkinter as tk
from unittest.mock import patch
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import App, setup_dpi
from core import Engine, verify_password
from platform_windows import KeyboardGuard, SingleInstance, monitors, position_overlay
from PIL import ImageGrab

BASE = Path(__file__).resolve().parents[2]
OUTPUT = BASE / 'verification' / 'password-update-0.2.2'
OUTPUT.mkdir(parents=True, exist_ok=True)
TEST_PASSWORD = 'Local-UI-integration!2026'
report = []

def check(name, value):
    if not value:
        raise AssertionError(name)
    report.append({'name': name, 'passed': True})

def capture(root, name):
    root.lift()
    root.focus_force()
    root.update()
    root.after(200)
    root.update()
    box = (root.winfo_rootx(), root.winfo_rooty(), root.winfo_rootx() + root.winfo_width(), root.winfo_rooty() + root.winfo_height())
    ImageGrab.grab(bbox=box, all_screens=True).save(OUTPUT / name)

def native_rect(window):
    window.update_idletasks()
    api = ctypes.windll.user32
    api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    api.GetAncestor.restype = wintypes.HWND
    api.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    rect = wintypes.RECT()
    if not api.GetWindowRect(api.GetAncestor(window.winfo_id(), 2), ctypes.byref(rect)):
        raise ctypes.WinError()
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)

def check_coverage(app, prefix, screens):
    app.root.update()
    check(prefix + '_all_monitors', len(app.lock_windows) == len(screens))
    for i, (win, screen) in enumerate(zip(app.lock_windows, screens)):
        check(prefix + '_physical_bounds_' + str(i), native_rect(win) == screen)
        check(prefix + '_borderless_' + str(i), win.overrideredirect())
        check(prefix + '_client_fills_monitor_' + str(i),
              (win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height()) == screen)

setup_dpi()
(BASE / 'test-data').mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=BASE / 'test-data') as td:
    clock = [datetime(2026, 12, 10, 22, 45)]
    ticks = [1000.0]
    engine = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
    root = tk.Tk()
    app = App(root, engine, safe_test=True)
    try:
        root.update()
        check('first_launch_disabled', not engine.config['enabled'] and not app.lock_windows)
        check('footer_controls_visible', app.notice.winfo_rooty() + app.notice.winfo_height() < root.winfo_rooty() + root.winfo_height())
        footer = app.notice.master.winfo_children()[-1]
        check('footer_buttons_not_clipped', all(w.winfo_height() >= w.winfo_reqheight() and
              w.winfo_rooty() + w.winfo_height() <= root.winfo_rooty() + root.winfo_height()
              for w in footer.winfo_children()))
        check('sidebar_time_fits_width', app.sidebar_time.winfo_reqwidth() < app.px(240))
        check('dpi_window_scaled_together', root.winfo_width() == app.px(1000) and root.winfo_height() == app.px(730))
        # Selecting a tab must not move or shrink its label or the page below it.
        positions = []
        for index in range(3):
            app.book.select(index)
            root.update()
            positions.append([(child.winfo_x(), child.winfo_y(), child.winfo_width(), child.winfo_height())
                              for child in [root.nametowidget(app.book.tabs()[index])]])
            capture(root, ('schedule', 'security', 'about')[index] + '-preview.png')
        check('tabs_keep_same_page_bounds', positions[0] == positions[1] == positions[2])
        app.book.select(0)
        days = [child for child in root.nametowidget(app.book.tabs()[0]).winfo_children()
                if child.winfo_class() == 'Frame'][1].winfo_children()
        days[0].invoke()
        check('weekday_click_toggles_off', not app.days[0].get())
        # <<Invoke>> follows ttk's keyboard activation binding without depending
        # on whichever desktop window the user currently has focused.
        days[0].event_generate('<<Invoke>>')
        root.update()
        check('weekday_keyboard_activation_toggles_on', app.days[0].get())
        with patch.object(app, 'shutdown') as shutdown:
            root.tk.call(root.protocol('WM_DELETE_WINDOW'))
            check('window_x_really_exits_when_disabled', shutdown.call_count == 1)
        app.new_password.set(TEST_PASSWORD)
        app.repeat_password.set(TEST_PASSWORD)
        app.autostart.set(False)
        app.save()
        check('save_password_without_enabling', bool(engine.config['password']) and not engine.config['enabled'])
        app.enabled.set(True)
        app.save()
        check('explicit_enable', engine.config['enabled'])
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Unexpected current-password verification')), patch.object(app, 'shutdown') as shutdown:
            root.tk.call(root.protocol('WM_DELETE_WINDOW'))
            check('enabled_window_x_exits_without_password', shutdown.call_count == 1)
            footer.winfo_children()[-1].invoke()
            check('enabled_exit_button_exits_without_password', shutdown.call_count == 2)
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Unexpected current-password verification')):
            app.start.set('23:30')
            app.save()
            check('enabled_schedule_edit_without_password', engine.config['start'] == '23:30')
            app.start.set('23:00')
            app.generate()
            generated = app.new_password.get()
            check('generated_64_characters_in_both_fields', len(generated) == 64 and app.repeat_password.get() == generated)
            check('generated_password_shown_for_saving', app.show_password.get() and app.password_entry.cget('show') == '')
            app.save()
            check('replace_password_while_enabled_without_old_password', engine.config['enabled'] and verify_password(generated, engine.config['password']))
            check('old_password_no_longer_valid', not verify_password(TEST_PASSWORD, engine.config['password']))
            reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
            check('replacement_password_persisted', verify_password(generated, reopened.config['password']))
            check('generated_plaintext_not_in_config', generated not in (Path(td) / 'config.json').read_text(encoding='utf-8'))
            app.new_password.set(TEST_PASSWORD)
            app.repeat_password.set(TEST_PASSWORD)
            app.save()
            app.enabled.set(False)
            app.save()
            check('disable_schedule_without_password', not engine.config['enabled'])
            app.enabled.set(True)
            app.save()
            check('reenable_schedule_without_password', engine.config['enabled'])
        app.load_form()
        app.tick(schedule=False)
        capture(root, 'main-preview.png')
        clock[0] = datetime(2026, 12, 10, 23, 0)
        app.tick(schedule=False)
        root.update()
        check('scheduled_overlay_created', len(app.lock_windows) == len(monitors()) and app._blocked)
        check_coverage(app, 'scheduled', monitors())
        entry = tk.Entry(root)
        entry.insert(0, 'incorrect')
        app.emergency(entry)
        check('wrong_password_stays_blocked', engine.status()['blocked'] and app.lock_errors[0].cget('text'))
        entry.insert(0, TEST_PASSWORD)
        app.emergency(entry)
        check('correct_password_lifts_overlay', not app.lock_windows and not app._blocked and engine.status()['used'] == 1)
        clock[0] += timedelta(minutes=15)
        ticks[0] += 900
        app.tick(schedule=False)
        check('expiry_recreates_overlay', len(app.lock_windows) == len(monitors()) and app._blocked)
        entry.insert(0, TEST_PASSWORD)
        app.emergency(entry)
        check('quota_rejection_shown_in_ui', engine.status()['blocked'] and '次数' in app.lock_errors[0].cget('text'))
        entry.insert(0, TEST_PASSWORD)
        app.disable_from_lock(entry)
        check('verified_admin_stop', not engine.config['enabled'] and not app.lock_windows)
        app.start_preview()
        root.update()
        check_coverage(app, 'preview', monitors())
        capture(app.lock_windows[0], 'lock-preview.png')
        check('preview_is_closeable', app.preview)
        app.lock_windows[0].focus_force()
        app.lock_windows[0].event_generate('<Escape>')
        root.update()
        check('preview_escape_cleans_all_monitors', not app.lock_windows)
        app.start_preview()
        app.preview_deadline = time.monotonic() - 1
        app.tick(schedule=False)
        check('preview_timeout_cleans_all_monitors', not app.lock_windows)
        synthetic = [(0, 0, 800, 600), (-1024, -120, 1024, 768)]
        with patch('app.monitors', return_value=synthetic):
            app.start_preview()
            check_coverage(app, 'simulated_negative_secondary', synthetic)
            app.lock_windows[1].focus_force()
            app.lock_windows[1].event_generate('<Escape>')
            root.update()
            check('preview_escape_from_secondary', not app.lock_windows)
            app.start_preview()
            deadline = app.preview_deadline
        app.tick(schedule=False)
        check_coverage(app, 'preview_monitor_change', monitors())
        check('monitor_change_preserves_preview_deadline', app.preview_deadline == deadline)
        app.hide_lock()
        check('no_ui_callback_error', app.last_exception is None)
        # Native Windows hooks are installed with blocking permanently FALSE.
        guard = KeyboardGuard(lambda: False)
        guard.install()
        check('native_keyboard_hook_install', bool(guard.handle))
        guard.close()
        check('native_keyboard_hook_uninstall', guard.handle is None)
        screens = monitors()
        check('native_monitor_enumeration', bool(screens))
        w = tk.Toplevel(root)
        w.overrideredirect(True)
        for x, y, width, height in screens:
            rect = (x + 20, y + 20, 220, 140)
            position_overlay(w, rect)
            root.update()
            native = wintypes.RECT()
            api = ctypes.windll.user32
            api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
            api.GetAncestor.restype = wintypes.HWND
            api.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
            handle = api.GetAncestor(w.winfo_id(), 2)
            api.GetWindowRect(handle, ctypes.byref(native))
            check('absolute_monitor_position_' + str(x), (native.left, native.top, native.right - native.left, native.bottom - native.top) == rect)
        w.destroy()
        first = SingleInstance(td)
        second = SingleInstance(td)
        check('native_duplicate_launch_guard', not first.existing and second.existing)
        second.request_show()
        check('second_launch_requests_show', first.consume_show())
        check('show_signal_is_consumed_once', not first.consume_show())
        first.close()
        second.close()
        check('live_profile_untouched', not (Path(td).parent / 'config.json').exists())
        app.run_background()
        root.update()
        check('background_removes_taskbar_window', root.state() == 'withdrawn' and app.tray is not None)
        check('native_tray_icon_visible', app.tray.icon.visible)
        app.events.put('open')
        app.poll_events()
        root.update()
        check('tray_open_restores_window', root.state() == 'normal')
        tray_thread = app.tray.thread
        app.enabled.set(True)
        app.save()
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Unexpected current-password verification')):
            app.events.put('quit')
            app.poll_events()
            check('enabled_tray_exit_without_password', app.closing and not tray_thread.is_alive())
    finally:
        app.shutdown()

(OUTPUT / 'ui-verification.json').write_text(json.dumps({'passed': True, 'monitors': monitors(), 'checks': report}, indent=2, ensure_ascii=False), encoding='utf-8')
print(json.dumps({'passed': True, 'checks': len(report)}, ensure_ascii=False))
