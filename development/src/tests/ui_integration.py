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
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import App, TimePicker, setup_dpi
from core import VERSION, Engine
from platform_windows import APP_USER_MODEL_ID, KeyboardGuard, SingleInstance, current_app_identity, monitors, position_overlay, set_app_identity, window_app_identity
from PIL import ImageGrab

BASE = Path(__file__).resolve().parents[2]
OUTPUT = BASE / 'verification' / 'typing-ui'
OUTPUT.mkdir(parents=True, exist_ok=True)
report = []

def check(name, value):
    if not value:
        raise AssertionError(name)
    report.append({'name': name, 'passed': True})

def widgets(parent):
    for child in parent.winfo_children():
        yield child
        yield from widgets(child)

def capture(root, name):
    was_topmost = root.attributes('-topmost')
    root.attributes('-topmost', True)
    root.lift()
    root.focus_force()
    root.update()
    root.after(200)
    root.update()
    box = (root.winfo_rootx(), root.winfo_rooty(), root.winfo_rootx() + root.winfo_width(), root.winfo_rooty() + root.winfo_height())
    try:
        ImageGrab.grab(bbox=box, all_screens=True).save(OUTPUT / name)
    finally:
        root.attributes('-topmost', was_topmost)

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

def choose_time(app, index, hour, minute, cancel=False):
    variable = (app.start, app.end)[index]
    before = variable.get()
    results = []
    failures = []
    def respond():
        dialog = None
        try:
            dialog = next(w for w in app.root.winfo_children() if isinstance(w, TimePicker))
            check('picker_opens_with_current_value', dialog.value() == before)
            check('picker_uses_open_source_modern_component', type(dialog.picker).__name__ == 'SpinTimePickerModern')
            check('picker_has_no_legacy_list_or_scrollbar', not any(w.winfo_class() in ('Listbox', 'Scrollbar', 'TScrollbar') for w in widgets(dialog)))
            dialog.select(dialog.hour_field, 23)
            dialog.adjust_buttons[(0, 1)].invoke()
            check('picker_hour_wraps_to_midnight', dialog.picker.hours() == 0)
            dialog.select(dialog.minute_field, 59)
            dialog.adjust_buttons[(1, 1)].invoke()
            check('picker_minute_wraps_to_zero_without_carry', dialog.picker.minutes() == 0 and dialog.picker.hours() == 0)
            dialog.adjust_buttons[(1, -1)].invoke()
            check('picker_decrement_wraps_back', dialog.picker.minutes() == 59)
            dialog.hour_field.focus_force()
            dialog.update()
            dialog.hour_field.event_generate('<MouseWheel>', delta=-120)
            check('picker_wheel_adjusts_hour', dialog.picker.hours() == 23)
            dialog.hour_field.focus_force()
            dialog.update()
            dialog.hour_field.event_generate('<Up>')
            check('picker_keyboard_adjusts_hour', dialog.picker.hours() == 0)
            dialog.select(dialog.hour_field, hour)
            dialog.select(dialog.minute_field, minute)
            dialog.update_preview()
            if hour in (0, 12):
                check('picker_midnight_or_noon_is_explicit', ('午夜' if hour == 0 else '中午') in dialog.preview_label.cget('text'))
            if index == 0 and not cancel:
                capture(dialog, 'midnight-time-picker-preview.png' if hour == 0 else 'time-picker-preview.png')
            if cancel:
                app.root.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
            else:
                dialog.confirm()
            results.append(dialog.result)
        except BaseException as error:
            failures.append(error)
            if dialog is not None and dialog.winfo_exists():
                dialog.cancel()
    app.root.after(100, respond)
    app.time_buttons[index].invoke()
    if failures:
        raise failures[0]
    check('time_picker_cancel_keeps_form' if cancel else 'time_picker_applies_exact_minute',
          variable.get() == (before if cancel else f'{hour:02d}:{minute:02d}'))
    check('time_picker_does_not_save_settings', not (app.engine.directory / 'config.json').exists())

def wait_until(root, condition):
    deadline = time.monotonic() + 3
    while not condition() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.02)
    root.update()
    return condition()

setup_dpi()
set_app_identity()
check('native_independent_taskbar_identity', current_app_identity() == APP_USER_MODEL_ID)
(BASE / 'test-data').mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=BASE / 'test-data') as td:
    clock = [datetime(2026, 12, 10, 9)]
    ticks = [1000.0]
    engine = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
    root = tk.Tk()
    app = App(root, engine, safe_test=True)
    try:
        root.update()
        check('native_window_taskbar_identity', app.taskbar_identity == APP_USER_MODEL_ID and window_app_identity(root) == APP_USER_MODEL_ID)
        check('first_launch_disabled', not engine.config['enabled'] and not app.lock_windows)
        check('top_status_initially_disabled', app.plan_status.cget('text') == '尚未启用')
        check('disable_button_initially_disabled', app.disable_button.instate(['disabled']))
        check('disabled_schedule_offers_save', app.save_button.cget('text') == '保存并启用' and not app.save_button.instate(['disabled']))
        check('removed_enable_and_keyboard_controls', not hasattr(app, 'enabled') and not hasattr(app, 'keyboard'))
        # Inspect the predicate only; no hook is installed on this safe-test app.
        engine.config['keyboard_guard'] = False
        app.safe_test = False
        app._blocked = True
        check('legacy_false_cannot_disable_real_guard', app.guard.should_block())
        app.preview = True
        check('preview_never_blocks_shortcuts', not app.guard.should_block())
        app.preview = False
        app._blocked = False
        check('unblocked_never_blocks_shortcuts', not app.guard.should_block())
        app.safe_test = True
        check('sidebar_shows_version', app.sidebar_version.winfo_ismapped() and app.sidebar_version.cget('text') == f'v{VERSION}')
        check('three_top_tabs', [app.book.tab(tab, 'text') for tab in app.book.tabs()] == ['首页', '设置', '关于'])
        check('dpi_window_scaled_together', root.winfo_width() == app.px(1000) and root.winfo_height() == app.px(730))
        positions = []
        for index, name in enumerate(('home', 'schedule', 'about')):
            app.book.select(index)
            root.update()
            page = root.nametowidget(app.book.tabs()[index])
            positions.append((page.winfo_x(), page.winfo_y(), page.winfo_width(), page.winfo_height()))
            capture(root, name + '-preview.png')
        check('tabs_keep_same_page_bounds', all(position == positions[0] for position in positions))
        button = app.preview_button
        text_width = root.tk.call('font', 'measure', ('Microsoft YaHei UI', 10), '预览锁屏')
        check('preview_label_fits', button.cget('text') == '预览锁屏' and
              button.winfo_width() >= app.preview_icon.width() + int(text_width) + app.px(52))
        check('faq_initially_collapsed', all(not answer.winfo_manager() for button, answer in app.faq_items))
        button, answer = app.faq_items[0]
        button.invoke()
        root.update()
        check('faq_expands_on_demand', bool(answer.winfo_manager()))
        button.invoke()
        root.update()
        check('faq_collapses_again', not answer.winfo_manager())
        app.home_button.invoke()
        check('home_routes_to_settings', app.book.select() == str(app.pages['settings']))
        app.book.select(app.pages['settings'])
        root.update()
        footer = app.settings_actions
        check('settings_save_button_not_clipped', app.save_button.winfo_height() >= app.save_button.winfo_reqheight() and app.save_button.winfo_rooty() + app.save_button.winfo_height() <= root.winfo_rooty() + root.winfo_height())
        check('weekday_selection_removed', not hasattr(app, 'days'))
        schedule_children = app.pages['settings'].winfo_children()
        check('schedule_shows_daily_repetition', any('每天' in str(child.cget('text')) for child in schedule_children if 'text' in child.keys()))
        check('reminder_presets_and_default', tuple(b.cget('text') for b in app.reminder_buttons) == ('5 分钟', '10 分钟', '15 分钟', '30 分钟', '自定义') and app.reminder_choice.get() == '5 分钟')
        check('custom_reminder_hidden_for_preset', not app.custom_reminder_frame.winfo_manager())
        app.reminder_choice.set('自定义')
        root.update()
        check('custom_reminder_visible_on_selection', app.custom_reminder_entry.winfo_viewable())
        app.custom_reminder.set('2.5')
        app.save()
        check('invalid_reminder_inline_without_writing', '1—120' in app.reminder_error.cget('text') and not (Path(td) / 'config.json').exists())
        app.custom_reminder.set('47')
        app.book.select(app.pages['home'])
        app.book.select(app.pages['settings'])
        check('tab_switch_preserves_custom_draft', app.custom_reminder.get() == '47' and engine.config['reminder_minutes'] == 5)
        app.reminder_choice.set('5 分钟')
        choose_time(app, 0, 0, 3)
        choose_time(app, 0, 12, 34)
        choose_time(app, 1, 23, 59, cancel=True)
        choose_time(app, 1, 1, 12)
        app.start.set('23:00')
        app.end.set('07:00')
        check('main_window_has_no_exit_button', all('退出' not in child.cget('text') for child in footer.winfo_children()))
        check('settings_footer_only_saves', [child.cget('text') for child in footer.winfo_children() if child.winfo_class() == 'TButton'] == ['保存并启用'])
        with patch('app.TrayIcon', side_effect=RuntimeError('test tray failure')), patch.object(app, 'shutdown') as shutdown:
            root.tk.call(root.protocol('WM_DELETE_WINDOW'))
            root.update()
            check('tray_failure_keeps_window_visible', root.state() == 'normal' and shutdown.call_count == 0 and '无法进入后台' in app.notices['settings'].cget('text'))
        root.tk.call(root.protocol('WM_DELETE_WINDOW'))
        deadline = time.monotonic() + 4
        while root.state() != 'withdrawn' and time.monotonic() < deadline:
            root.update()
            time.sleep(.01)
        check('window_x_hides_to_visible_tray', root.state() == 'withdrawn' and app.tray is not None and app.tray.icon.visible and not app.closing)
        app.restore()
        app.book.select(app.pages['settings'])
        app.autostart.set(False)
        app.save()
        check('save_automatically_enables_and_normalizes_guard', engine.config['enabled'] and engine.config['keyboard_guard'])
        check('saved_status_enabled_and_button_disabled', app.plan_status.cget('text') == '计划已启用' and app.save_button.cget('text') == '已保存' and app.save_button.instate(['disabled']))
        check('enabled_schedule_offers_disable_button', not app.disable_button.instate(['disabled']))
        app.book.select(app.pages['home'])
        root.update()
        capture(root, 'enabled-preview.png')
        app.book.select(app.pages['settings'])
        before_disable = dict(engine.config)
        before_disable_state = dict(engine.state)
        before_disable_bytes = (Path(td) / 'config.json').read_bytes()
        app.start.set('23:45')
        with patch.object(engine, 'disable', side_effect=OSError('test disable write failure')):
            app.disable_button.invoke()
        check('failed_disable_keeps_enabled_status_and_file', engine.config['enabled'] and '已启用' in app.plan_status.cget('text') and (Path(td) / 'config.json').read_bytes() == before_disable_bytes)
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Disable does not need a password')), patch.object(app, 'shutdown') as shutdown, patch('app.set_autostart') as startup:
            app.disable_button.invoke()
            check('disable_does_not_exit_or_change_startup', shutdown.call_count == 0 and startup.call_count == 0 and not app.closing and app.tray.thread.is_alive())
        before_disable['enabled'] = False
        check('one_click_disable_only_changes_enabled', engine.config == before_disable and engine.state == before_disable_state)
        check('disable_preserves_unsaved_form', app.start.get() == '23:45')
        check('disabled_status_and_button_refresh_immediately', '未启用' in app.plan_status.cget('text') and app.disable_button.instate(['disabled']) and not app.save_button.instate(['disabled']))
        reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
        check('disable_persists_without_quitting', not reopened.config['enabled'] and root.state() == 'normal')
        capture(root, 'disabled-preview.png')
        app.start.set('23:00')
        app.save()
        with patch.object(engine, 'save') as write:
            app.save_button.invoke()
            app.save()
            check('unchanged_settings_do_not_write', write.call_count == 0)
        for variable, changed in ((app.start, '23:30'), (app.end, '08:00'), (app.autostart, True)):
            previous = variable.get()
            variable.set(changed)
            check('form_edit_restores_save_button', not app.save_button.instate(['disabled']) and app.save_button.cget('text') == '保存修改')
            check('unsaved_edit_keeps_saved_enabled_status', app.plan_status.cget('text') == '计划已启用')
            variable.set(previous)
            check('reverting_form_disables_save_button', app.save_button.instate(['disabled']))
        saved_bytes = (Path(td) / 'config.json').read_bytes()
        app.start.set('23:30')
        with patch.object(engine, 'save', side_effect=OSError('test settings write failure')):
            app.save()
        check('save_failure_preserves_disk_and_form', (Path(td) / 'config.json').read_bytes() == saved_bytes and app.start.get() == '23:30' and not app.save_button.instate(['disabled']))
        app.safe_test = False
        try:
            with patch('app.set_autostart', side_effect=OSError('test registry write failure')):
                app.save()
            check('autostart_failure_rolls_back_config', (Path(td) / 'config.json').read_bytes() == saved_bytes and engine.config['start'] == '23:00' and app.start.get() == '23:30')
        finally:
            app.safe_test = True
        app.load_form()
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Unexpected current-password verification')), patch.object(app, 'shutdown') as shutdown:
            root.tk.call(root.protocol('WM_DELETE_WINDOW'))
            root.update()
            check('enabled_window_x_keeps_schedule_and_process', root.state() == 'withdrawn' and engine.config['enabled'] and shutdown.call_count == 0)
            app.restore()
        clock[0] = datetime(2026, 12, 10, 22, 55)
        app.tick(schedule=False)
        check('reminder_before_lock', app.warning_window is not None)
        app.hide_warning()
        app.start_preview()
        root.update()
        check('preview', app.preview)
        clock[0] = datetime(2026, 12, 10, 23)
        app.unlock_current_window(app.lock_entry)
        root.update()
        check('real_lock_replaces_preview', not app.preview and app.lock_windows)
        check_coverage(app, 'scheduled', monitors())
        field = app.lock_entry
        field.focus_force()
        root.update()
        for event in ('<<Paste>>', '<Control-v>', '<Shift-Insert>', '<Button-3>', '<<PasteSelection>>'):
            field.event_generate(event)
            check('ignored_' + event, not field.value)
        field.event_generate('<KeyPress-a>')
        check('single_key', field.value == 'a')
        previous = field.challenge
        app.refresh_challenge()
        check('refresh', previous != field.challenge and not field.value)
        from types import SimpleNamespace
        for char in field.challenge:
            field.key(SimpleNamespace(char=char, keysym=''))
        check('typed_all', field.value == field.challenge)
        field.event_generate('<Return>')
        check('released', not app.lock_windows and engine.status()['released'])
        clock[0] += timedelta(hours=2)
        check('restart_after_midnight', Engine(td, now=lambda: clock[0]).status()['released'])
        clock[0] += timedelta(days=1)
        check('next_window_locked', engine.status()['blocked'])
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
    finally:
        app.shutdown()
        check('shutdown_cancels_pending_callbacks', not app.jobs)
for scale in (1.0, 1.5, 2.0):
    with tempfile.TemporaryDirectory(dir=BASE / 'test-data') as td:
        root = tk.Tk()
        px = lambda value: round(value * scale)
        screens = [(0, 0, px(1200), px(800))]
        with patch('app.desktop_layout', return_value=(scale, (0, 0, 2880, 1704))), patch('app.monitors', side_effect=lambda: list(screens)):
            probe = App(root, Engine(td), safe_test=True)
            try:
                root.update()
                for key, page in probe.pages.items():
                    probe.book.select(page)
                    root.update()
                    capture(root, f'page-{key}-{int(scale * 100)}.png')
                    check('dpi_page_stays_inside_window', page.winfo_rootx() >= root.winfo_rootx() and page.winfo_rootx() + page.winfo_width() <= root.winfo_rootx() + root.winfo_width())
                probe.book.select(probe.pages['settings'])
                probe.reminder_choice.set('自定义')
                probe.custom_reminder.set('120')
                root.update()
                check('dpi_custom_and_save_not_clipped', all(widget.winfo_viewable() and widget.winfo_height() >= widget.winfo_reqheight() and widget.winfo_rooty() + widget.winfo_height() <= root.winfo_rooty() + root.winfo_height() for widget in (probe.custom_reminder_entry, probe.save_button)))
                capture(root, f'custom-reminder-{int(scale * 100)}.png')
                probe.load_form()
                dialog = TimePicker(root, '00:00', '开始时间', scale)
                dialog.deiconify()
                root.update()
                check('dpi_picker_uses_padded_digits', dialog.hour_field.cget('text') == '00' and dialog.minute_field.cget('text') == '00')
                capture(dialog, f'time-picker-{int(scale * 100)}.png')
                dialog.cancel()
                probe.show_lock(preview=True)
                root.update()
                for width in (1200, 800):
                    screens[:] = [(0, 0, px(width), px(720))]
                    probe.tick(schedule=False)
                    root.update()
                    field = probe.lock_entry
                    check('aligned_64_columns', len(set(field.centers)) == 64 and
                          0 < field.centers[0] < field.centers[-1] < field.winfo_width())
                    capture(probe.lock_windows[0], f'lock-{width}-{int(scale * 100)}.png')
                probe.unlock_current_window(field)
                check('layout_probe_did_not_write_configuration', not (Path(td) / 'config.json').exists())
            finally:
                probe.shutdown()
                check('layout_probe_cancels_pending_callbacks', not probe.jobs)

(OUTPUT / 'ui-verification.json').write_text(json.dumps({'passed': True, 'version': VERSION, 'safe_test': True, 'app_user_model_id': current_app_identity(), 'monitors': monitors(), 'checks': report}, indent=2, ensure_ascii=False), encoding='utf-8')
print(json.dumps({'passed': True, 'checks': len(report)}, ensure_ascii=False))
