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
from app import App, PasswordInput, SaveConfirmation, TimePicker, setup_dpi
from core import VERSION, Engine, hash_password, verify_password
from platform_windows import APP_USER_MODEL_ID, KeyboardGuard, SingleInstance, current_app_identity, monitors, position_overlay, set_app_identity, window_app_identity, unprotect_password
from PIL import ImageGrab

BASE = Path(__file__).resolve().parents[2]
OUTPUT = BASE / 'verification' / 'four-pages-0.4.0'
OUTPUT.mkdir(parents=True, exist_ok=True)
TEST_PASSWORD = 'Local-UI-integration!2026'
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

def save(app, cancel=False, exercise_rejections=False):
    results = []
    failures = []
    def respond():
        dialog = None
        try:
            dialogs = [w for w in app.root.winfo_children() if isinstance(w, SaveConfirmation)]
            if len(dialogs) != 1:
                raise AssertionError('Expected one save confirmation dialog')
            dialog = dialogs[0]
            if exercise_rejections:
                dialog.confirm()
                check('save_without_backup_ack_stays_open', dialog.winfo_exists() and not dialog.result)
                check('enabling_requires_password_verification', dialog.require_password and isinstance(dialog.entry, PasswordInput))
                dialog.entry.insert(0, TEST_PASSWORD)
                dialog.confirm()
                check('correct_password_still_requires_backup_ack', dialog.winfo_exists() and not dialog.result)
                dialog.entry.delete(0, 'end')
                dialog.backed_up.set(True)
                dialog.confirm()
                check('empty_backup_password_cannot_enable', dialog.winfo_exists() and not dialog.result and '请输入' in dialog.error.cget('text'))
                dialog.entry.insert(0, 'wrong-backup-password')
                dialog.confirm()
                check('wrong_backup_password_cannot_enable', dialog.winfo_exists() and not dialog.result and '不一致' in dialog.error.cget('text'))
                dialog.entry.delete(0, 'end')
                dialog.entry.insert(0, TEST_PASSWORD.swapcase())
                dialog.confirm()
                check('backup_password_match_is_case_sensitive', dialog.winfo_exists() and not dialog.result)
                capture(dialog, 'save-confirmation-error-preview.png')
            if cancel:
                if not exercise_rejections:
                    capture(dialog, 'save-confirmation-preview.png')
                app.root.tk.call(dialog.protocol('WM_DELETE_WINDOW'))
            else:
                dialog.backed_up.set(True)
                if dialog.require_password:
                    check('initial_verification_input_is_empty', dialog.entry.get() == '')
                    dialog.entry.insert(0, TEST_PASSWORD)
                    dialog.update()
                    check('full_backup_password_visible', dialog.entry.text.bbox('1.0') is not None and dialog.entry.text.bbox('1.63') is not None)
                    check('enable_confirmation_actions_not_clipped', dialog.confirm_button.winfo_height() >= dialog.confirm_button.winfo_reqheight() and dialog.confirm_button.winfo_rooty() + dialog.confirm_button.winfo_height() <= dialog.winfo_rooty() + dialog.winfo_height())
                    capture(dialog, 'enable-confirmation-filled-preview.png')
                dialog.confirm()
                if dialog.winfo_exists():
                    dialog.cancel()
            results.append(dialog.result)
        except BaseException as error:
            failures.append(error)
            if dialog is not None and dialog.winfo_exists():
                dialog.cancel()
    app.root.after(100, respond)
    app.save()
    if failures:
        raise failures[0]
    check('save_dialog_cancelled' if cancel else 'save_dialog_confirmed', results == [not cancel])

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
    clock = [datetime(2026, 12, 10, 22, 45)]
    ticks = [1000.0]
    engine = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
    root = tk.Tk()
    app = App(root, engine, safe_test=True)
    try:
        clipboard_before = root.clipboard_get()
    except tk.TclError:
        clipboard_before = None
    try:
        root.update()
        check('native_window_taskbar_identity', app.taskbar_identity == APP_USER_MODEL_ID and window_app_identity(root) == APP_USER_MODEL_ID)
        check('first_launch_disabled', not engine.config['enabled'] and not app.lock_windows)
        check('top_status_initially_disabled', app.plan_status.cget('text') == '尚未启用')
        check('disable_button_initially_disabled', app.disable_button.instate(['disabled']))
        check('disabled_schedule_offers_save', app.save_button.cget('text') == '保存并启用' and not app.save_button.instate(['disabled']))
        check('removed_enable_and_keyboard_controls', not hasattr(app, 'enabled') and not hasattr(app, 'keyboard'))
        check('missing_password_cannot_be_copied', app.copy_password_button.instate(['disabled']))
        with patch.object(app, 'confirm_save') as confirmation:
            app.save_button.invoke()
            check('missing_password_does_not_enable', not engine.config['enabled'] and confirmation.call_count == 0)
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
        check('decorative_sidebar_only_has_moon', len(app.decoration.winfo_children()) == 1 and app.decoration.winfo_children()[0].winfo_class() == 'Canvas')
        check('four_top_tabs', [app.book.tab(tab, 'text') for tab in app.book.tabs()] == ['首页', '设置', '应急口令', '说明与帮助'])
        check('dpi_window_scaled_together', root.winfo_width() == app.px(1000) and root.winfo_height() == app.px(730))
        positions = []
        for index, name in enumerate(('home', 'schedule', 'security', 'about')):
            app.book.select(index)
            root.update()
            page = root.nametowidget(app.book.tabs()[index])
            positions.append((page.winfo_x(), page.winfo_y(), page.winfo_width(), page.winfo_height()))
            capture(root, name + '-preview.png')
        check('tabs_keep_same_page_bounds', all(position == positions[0] for position in positions))
        check('faq_initially_collapsed', all(not answer.winfo_manager() for button, answer in app.faq_items))
        button, answer = app.faq_items[0]
        button.invoke()
        root.update()
        check('faq_expands_on_demand', bool(answer.winfo_manager()))
        button.invoke()
        root.update()
        check('faq_collapses_again', not answer.winfo_manager())
        app.home_button.invoke()
        check('missing_password_home_routes_to_password', app.book.select() == str(app.pages['password']))
        app.book.select(app.pages['settings'])
        root.update()
        footer = app.settings_actions
        check('settings_save_button_not_clipped', app.save_button.winfo_height() >= app.save_button.winfo_reqheight() and app.save_button.winfo_rooty() + app.save_button.winfo_height() <= root.winfo_rooty() + root.winfo_height())
        check('weekday_selection_removed', not hasattr(app, 'days'))
        schedule_children = app.pages['settings'].winfo_children()
        check('schedule_shows_daily_repetition', any(str(child.cget('text')) == '每天' for child in schedule_children if 'text' in child.keys()))
        check('reminder_presets_and_default', tuple(app.reminder_combo.cget('values')) == ('5 分钟', '10 分钟', '15 分钟', '30 分钟', '自定义') and app.reminder_choice.get() == '5 分钟')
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
        choose_time(app, 1, 0, 12)
        app.start.set('23:00')
        app.end.set('07:00')
        check('main_window_has_no_exit_button', all('退出' not in child.cget('text') for child in footer.winfo_children()))
        check('settings_footer_only_saves', [child.cget('text') for child in footer.winfo_children()] == ['保存并启用'])
        with patch('app.TrayIcon', side_effect=RuntimeError('test tray failure')), patch.object(app, 'shutdown') as shutdown:
            root.tk.call(root.protocol('WM_DELETE_WINDOW'))
            root.update()
            check('tray_failure_keeps_window_visible', root.state() == 'normal' and shutdown.call_count == 0 and '无法进入后台' in app.notices['settings'].cget('text'))
        root.tk.call(root.protocol('WM_DELETE_WINDOW'))
        root.update()
        check('window_x_hides_to_visible_tray', root.state() == 'withdrawn' and app.tray is not None and app.tray.icon.visible and not app.closing)
        app.restore()
        # Legacy digest-only profiles remain valid until the user requests a replacement.
        legacy = dict(engine.config)
        legacy['password'] = hash_password(TEST_PASSWORD)
        engine.save(legacy)
        app.refresh_password()
        check('legacy_password_is_not_silently_replaced', verify_password(TEST_PASSWORD, engine.config['password']) and '旧版' in app.current_password.get())
        check('legacy_page_says_password_is_set', app.password_hint.cget('text') == '已设置口令')
        check('legacy_digest_cannot_be_copied', app.copy_password_button.instate(['disabled']))
        app.update_password_button.invoke()
        TEST_PASSWORD = app.current_password.get()
        check('first_update_automatically_saves_64_characters', len(TEST_PASSWORD) == 64 and verify_password(TEST_PASSWORD, engine.config['password']))
        check('current_password_is_borderless_label', app.password_display.winfo_class() == 'Label' and app.password_display.cget('borderwidth') == 0)
        check('password_page_has_no_textbox', not hasattr(app, 'password_entry'))
        app.copy_password_button.invoke()
        check('copy_password_matches_current_value', root.clipboard_get() == TEST_PASSWORD and app.copy_password_button.cget('text') == '已复制')
        app.refresh_password()
        check('no_repeat_or_manual_password_fields', not hasattr(app, 'repeat_entry') and not hasattr(app, 'new_password'))
        app.book.select(app.pages['password'])
        root.update()
        check('entire_64_character_line_fits', app.password_font.measure(TEST_PASSWORD) <= app.password_display.winfo_width())
        capture(root, 'security-preview.png')
        root.geometry(f'{app.px(920)}x{app.px(690)}')
        root.update()
        check('password_fits_minimum_window', app.password_font.measure(TEST_PASSWORD) <= app.password_display.winfo_width())
        check('minimum_window_footer_not_clipped', all(w.winfo_rooty() + w.winfo_height() <= root.winfo_rooty() + root.winfo_height() for w in footer.winfo_children()))
        capture(root, 'security-minimum-preview.png')
        root.geometry(f'{app.px(1000)}x{app.px(730)}')
        root.update()
        app.book.select(app.pages['settings'])
        saved_bytes = (Path(td) / 'config.json').read_bytes()
        app.autostart.set(False)
        with patch.object(engine, 'save', wraps=engine.save) as write:
            save(app, cancel=True)
            check('cancel_save_does_not_write_settings', write.call_count == 0 and (Path(td) / 'config.json').read_bytes() == saved_bytes)
            before_state = dict(engine.state)
            with patch.object(engine, 'authenticate', side_effect=AssertionError('Backup verification must not use lock authentication')):
                save(app, cancel=True, exercise_rejections=True)
            check('rejected_confirmation_does_not_write_or_rate_limit', write.call_count == 0 and engine.state == before_state)
        save(app)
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
        save(app)
        with patch.object(app, 'confirm_save') as confirmation, patch.object(engine, 'save') as write:
            app.save_button.invoke()
            app.save()
            check('unchanged_settings_do_not_confirm_or_write', confirmation.call_count == 0 and write.call_count == 0)
        for variable, changed in ((app.start, '23:30'), (app.end, '08:00'), (app.autostart, True)):
            previous = variable.get()
            variable.set(changed)
            check('form_edit_restores_save_button', not app.save_button.instate(['disabled']) and app.save_button.cget('text') == '保存修改')
            check('unsaved_edit_keeps_saved_enabled_status', app.plan_status.cget('text') == '计划已启用')
            variable.set(previous)
            check('reverting_form_disables_save_button', app.save_button.instate(['disabled']))
        saved_bytes = (Path(td) / 'config.json').read_bytes()
        app.start.set('23:30')
        save(app, cancel=True)
        check('cancel_preserves_existing_saved_configuration', (Path(td) / 'config.json').read_bytes() == saved_bytes and engine.config['start'] == '23:00')
        check('cancel_retains_edit_and_enabled_status', app.start.get() == '23:30' and not app.save_button.instate(['disabled']) and '已启用' in app.plan_status.cget('text'))
        with patch.object(engine, 'save', side_effect=OSError('test settings write failure')):
            save(app)
        check('save_failure_preserves_disk_and_form', (Path(td) / 'config.json').read_bytes() == saved_bytes and app.start.get() == '23:30' and not app.save_button.instate(['disabled']))
        app.safe_test = False
        try:
            with patch('app.set_autostart', side_effect=OSError('test registry write failure')):
                save(app)
            check('autostart_failure_rolls_back_config', (Path(td) / 'config.json').read_bytes() == saved_bytes and engine.config['start'] == '23:00' and app.start.get() == '23:30')
        finally:
            app.safe_test = True
        app.load_form()
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Unexpected current-password verification')), patch.object(app, 'shutdown') as shutdown:
            root.tk.call(root.protocol('WM_DELETE_WINDOW'))
            root.update()
            check('enabled_window_x_keeps_schedule_and_process', root.state() == 'withdrawn' and engine.config['enabled'] and shutdown.call_count == 0)
            app.restore()
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Unexpected current-password verification')):
            app.start.set('23:30')
            save(app)
            check('enabled_schedule_edit_after_confirmation', engine.config['start'] == '23:30')
            app.start.set('23:00')
            before_config = dict(engine.config)
            before_state = dict(engine.state)
            # Updating the password must not commit unrelated edits in the form.
            app.start.set('22:30')
            app.update_password_button.invoke()
            generated = app.current_password.get()
            check('generated_64_characters_shown_immediately', len(generated) == 64 and app.password_display.cget('text') == generated)
            check('replace_password_while_enabled_without_old_password', engine.config['enabled'] and verify_password(generated, engine.config['password']))
            check('old_password_no_longer_valid', not verify_password(TEST_PASSWORD, engine.config['password']))
            check('update_preserves_saved_plan_and_unsaved_form', engine.config['start'] == before_config['start'] and app.start.get() == '22:30' and {k: v for k, v in engine.config.items() if k != 'password'} == {k: v for k, v in before_config.items() if k != 'password'})
            check('update_preserves_release_and_failure_state', engine.state == before_state)
            check('password_update_keeps_dirty_save_button', not app.save_button.instate(['disabled']))
            app.start.set('23:00')
            reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
            check('replacement_password_persisted', verify_password(generated, reopened.config['password']))
            check('restart_can_display_the_same_password', unprotect_password(reopened.config['password']['protected']) == generated)
            check('generated_plaintext_not_in_config', generated not in (Path(td) / 'config.json').read_text(encoding='utf-8'))
            saved_bytes = (Path(td) / 'config.json').read_bytes()
            for failure in ('save', 'encrypt'):
                with patch.object(engine, 'save', side_effect=OSError('test write failure')) if failure == 'save' else patch('app.protect_password', side_effect=OSError('test encryption failure')):
                    app.update_password_button.invoke()
                check('failed_' + failure + '_retains_password_and_disk', app.current_password.get() == generated and (Path(td) / 'config.json').read_bytes() == saved_bytes and verify_password(generated, engine.config['password']))
            protected = engine.config['password']['protected']
            engine.config['password']['protected'] = 'invalid-ciphertext'
            app.refresh_password()
            check('corrupt_display_record_falls_back_without_changing_password', '无法显示' in app.current_password.get() and verify_password(generated, engine.config['password']))
            check('corrupt_record_cannot_copy_error_message', app.copy_password_button.instate(['disabled']) and app.display_password is None)
            engine.config['password']['protected'] = protected
            app.refresh_password()
            TEST_PASSWORD = generated
            save(app)
            app.disable_button.invoke()
            check('disabled_profile_offers_save_to_reenable', not engine.config['enabled'] and not app.save_button.instate(['disabled']) and '未启用' in app.plan_status.cget('text'))
            disabled_bytes = (Path(td) / 'config.json').read_bytes()
            with patch.object(engine, 'save', side_effect=OSError('test enable failure')):
                save(app)
            check('failed_enable_remains_disabled', not engine.config['enabled'] and '未启用' in app.plan_status.cget('text') and (Path(td) / 'config.json').read_bytes() == disabled_bytes)
            save(app)
            check('reenable_schedule_after_confirmation', engine.config['enabled'])
            with patch.object(app, 'confirm_save', wraps=app.confirm_save) as confirmation:
                app.save()
                check('unchanged_enabled_settings_skip_confirmation', confirmation.call_count == 0)
        app.load_form()
        app.tick(schedule=False)
        app.book.select(app.pages['home'])
        root.update()
        capture(root, 'main-preview.png')
        clock[0] = datetime(2026, 12, 10, 22, 54, 59)
        app.tick(schedule=False)
        check('no_warning_before_five_minute_threshold', app.warning_window is None)
        root.iconify()
        root.update()
        check('window_is_really_minimized', root.state() == 'iconic')
        clock[0] = datetime(2026, 12, 10, 22, 55)
        check('minimized_timer_shows_five_minute_warning', wait_until(root, lambda: app.warning_window is not None and app.warning_window.winfo_viewable()))
        check('warning_does_not_restore_main_window', root.state() == 'iconic')
        check('warning_starts_at_five_minutes', app.warning_countdown.cget('text') == '05:00')
        app.restore()
        app.disable_button.invoke()
        check('disable_closes_pending_warning', app.warning_window is None and not engine.config['enabled'])
        save(app)
        check('reenable_can_show_five_minute_warning_again', app.warning_window is not None and engine.config['enabled'])
        root.iconify()
        root.update()
        capture(app.warning_window, 'five-minute-reminder-preview.png')
        warning = app.warning_window
        clock[0] += timedelta(seconds=1)
        app.tick(schedule=False)
        check('warning_countdown_updates_without_duplicate', app.warning_window is warning and app.warning_countdown.cget('text') == '04:59')
        root.tk.call(warning.protocol('WM_DELETE_WINDOW'))
        app.tick(schedule=False)
        check('dismissed_warning_does_not_repeat_or_disable', app.warning_window is None and engine.config['enabled'])
        clock[0] = datetime(2026, 12, 10, 23, 0)
        check('minimized_timer_automatically_creates_lock', wait_until(root, lambda: len(app.lock_windows) == len(monitors()) and app._blocked))
        check_coverage(app, 'scheduled', monitors())
        app.lock_entry.insert(0, TEST_PASSWORD)
        check('scheduled_password_input_is_visible', app.lock_entry.text.winfo_class() == 'Text' and app.lock_entry.get() == TEST_PASSWORD)
        root.update()
        check('scheduled_all_64_characters_visible', app.lock_entry.text.bbox('1.0') is not None and app.lock_entry.text.bbox('1.63') is not None)
        capture(app.lock_windows[0], 'scheduled-lock-preview.png')
        app.lock_entry.delete(0, 'end')
        app.restore()
        blocked_state_before_disable = dict(engine.state)
        app.disable_button.invoke()
        check('disable_immediately_removes_real_lock', not app.lock_windows and not app._blocked and not engine.config['enabled'])
        check('disable_real_lock_preserves_authentication_state', engine.state == blocked_state_before_disable)
        save(app)
        check('verified_reenable_during_window_locks_again', engine.config['enabled'] and app._blocked and bool(app.lock_windows))
        entry = tk.Entry(root)
        entry.insert(0, 'incorrect')
        app.unlock_current_window(entry)
        check('wrong_password_stays_blocked', engine.status()['blocked'] and app.lock_errors[0].cget('text'))
        entry.insert(0, TEST_PASSWORD)
        app.unlock_current_window(entry)
        check('correct_password_releases_only_current_window', not app.lock_windows and not app._blocked and engine.status()['released'] and engine.config['enabled'])
        clock[0] += timedelta(minutes=15)
        ticks[0] += 900
        app.tick(schedule=False)
        check('no_fifteen_minute_relock', not app.lock_windows and engine.status()['released'])
        clock[0] = datetime(2026, 12, 11, 0, 5)
        app.tick(schedule=False)
        check('midnight_keeps_current_window_released', not app.lock_windows and engine.status()['released'])
        clock[0] = datetime(2026, 12, 11, 23, 0)
        app.tick(schedule=False)
        check('next_night_automatically_locks_again', app._blocked and bool(app.lock_windows) and engine.config['enabled'])
        entry.insert(0, TEST_PASSWORD)
        app.unlock_current_window(entry)
        engine.disable()
        app.load_form()
        app.tick(schedule=False)
        check('disabled_fixture_has_no_lock', not engine.config['enabled'] and not app.lock_windows)
        clock[0] = datetime(2026, 12, 10, 22, 55)
        app.tick(schedule=False)
        check('disabled_schedule_never_warns', app.warning_window is None)
        app.start_preview()
        root.update()
        check_coverage(app, 'preview', monitors())
        app.lock_entry.insert(0, 'Sleepgate')
        check('preview_password_input_is_visible', app.lock_entry.get() == 'Sleepgate')
        capture(app.lock_windows[0], 'lock-preview.png')
        app.lock_entry.delete(0, 'end')
        check('preview_has_real_password_entry', app.preview and isinstance(app.lock_entry, PasswordInput))
        check('preview_mark_and_password_hint_visible', {'锁屏预览', '输入 Sleepgate 退出预览'}.issubset({w.cget('text') for w in widgets(app.lock_windows[0]) if w.winfo_class() == 'Label'}))
        check('preview_has_no_end_button', not any('结束预览' in w.cget('text') for w in widgets(app.lock_windows[0]) if w.winfo_class() == 'TButton'))
        preview_config = (Path(td) / 'config.json').read_bytes()
        preview_state = (Path(td) / 'state.json').read_bytes()
        preview_close_reasons = []
        original_hide_lock = app.hide_lock
        def track_preview_close():
            if app.preview:
                preview_close_reasons.append(''.join(traceback.format_stack(limit=8)))
            original_hide_lock()
        with patch.object(app, 'hide_lock', side_effect=track_preview_close), patch.object(engine, 'authenticate', side_effect=AssertionError('Preview used real authentication')), patch.object(engine, 'unlock_current_window', side_effect=AssertionError('Preview used real release')):
            for _ in range(6):
                app.lock_entry.insert(0, TEST_PASSWORD)
                app.unlock_current_window(app.lock_entry)
            check('real_password_cannot_unlock_preview', app.preview and bool(app.lock_errors[0].cget('text')))
            for win in app.lock_windows:
                win.focus_force()
                root.update()
                win.event_generate('<Escape>')
                win.event_generate('<Alt-F4>')
                root.tk.call(win.protocol('WM_DELETE_WINDOW'))
                root.update()
            check('preview_rejects_escape_alt_f4_and_close', app.preview and len(app.lock_windows) == len(monitors()))
            deadline = time.monotonic() + 21
            while time.monotonic() < deadline:
                root.update()
                time.sleep(0.02)
            (OUTPUT / 'preview-lifetime-check.json').write_text(json.dumps({'passed':app.preview and bool(app.lock_windows),'schedule_enabled':engine.config['enabled'],'close_reasons':preview_close_reasons},indent=2),encoding='utf-8')
            check('preview_remains_after_21_actual_seconds', app.preview and bool(app.lock_windows))
            app.lock_entry.delete(0, 'end')
            app.lock_entry.insert(0, '  sLeEpGaTe  ')
            button = next(w for w in widgets(app.lock_windows[0]) if w.winfo_class() == 'TButton' and w.cget('text') == '解锁预览')
            button.invoke()
            root.update()
            check('preview_correct_password_button_cleans_all_monitors', not app.lock_windows and not app.preview)
        check('preview_preserves_config_and_failure_release_state', (Path(td) / 'config.json').read_bytes() == preview_config and (Path(td) / 'state.json').read_bytes() == preview_state)
        app.start_preview()
        app.lock_entry.focus_force()
        root.update()
        app.lock_entry.insert(0, 'Sleepgate')
        app.lock_entry.event_generate('<Return>')
        root.update()
        check('preview_enter_unlocks', not app.lock_windows)
        synthetic = [(0, 0, 800, 600), (-1024, -120, 1024, 768)]
        with patch('app.monitors', return_value=synthetic):
            app.start_preview()
            check_coverage(app, 'simulated_negative_secondary', synthetic)
            check('preview_only_primary_has_input', sum(w.winfo_class() == 'Text' for win in app.lock_windows for w in widgets(win)) == 1)
            app.lock_windows[1].focus_force()
            root.update()
            app.lock_windows[1].event_generate('<Escape>')
            root.update()
            check('secondary_escape_cannot_close_preview', len(app.lock_windows) == 2)
            app.lock_entry.insert(0, 'Sleepgate')
            app.unlock_current_window(app.lock_entry)
            check('preview_primary_unlock_cleans_secondary', not app.lock_windows)
            app.start_preview()
        app.tick(schedule=False)
        check_coverage(app, 'preview_monitor_change', monitors())
        check('monitor_change_preserves_preview_mode_and_entry', app.preview and app.lock_entry is not None)
        app.lock_entry.insert(0, 'Sleepgate')
        app.unlock_current_window(app.lock_entry)
        clock[0] = datetime(2026, 12, 12, 22, 45)
        save(app)
        app.start_preview()
        clock[0] = datetime(2026, 12, 12, 23, 0)
        app.tick(schedule=False)
        check('real_schedule_replaces_preview', not app.preview and app._blocked and bool(app.lock_windows))
        app.lock_entry.insert(0, 'Sleepgate')
        app.unlock_current_window(app.lock_entry)
        check('preview_password_cannot_unlock_real_schedule', engine.status()['blocked'] and bool(app.lock_windows))
        app.lock_entry.insert(0, TEST_PASSWORD)
        app.unlock_current_window(app.lock_entry)
        check('real_password_unlocks_replacement', not app.lock_windows and engine.status()['released'])
        # Also cover a click arriving after the boundary but before the next tick.
        clock[0] = datetime(2026, 12, 13, 22, 45)
        app.start_preview()
        old_entry = app.lock_entry
        old_entry.insert(0, 'Sleepgate')
        clock[0] = datetime(2026, 12, 13, 23, 0)
        app.unlock_current_window(old_entry)
        check('preview_unlock_at_start_boundary_becomes_real_lock', not app.preview and engine.status()['blocked'] and app.lock_entry is not old_entry)
        app.lock_entry.insert(0, TEST_PASSWORD)
        app.unlock_current_window(app.lock_entry)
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
        clock[0] = datetime(2026, 12, 12, 22, 45)
        app.run_background()
        root.update()
        check('background_removes_taskbar_window', root.state() == 'withdrawn' and app.tray is not None)
        check('native_tray_icon_visible', app.tray.icon.visible)
        clock[0] = datetime(2026, 12, 12, 22, 55)
        check('tray_timer_shows_next_night_warning', wait_until(root, lambda: app.warning_window is not None and app.warning_window.winfo_viewable()))
        check('warning_keeps_main_window_in_tray', root.state() == 'withdrawn')
        clock[0] = datetime(2026, 12, 12, 23, 0)
        check('tray_timer_automatically_creates_lock', wait_until(root, lambda: bool(app.lock_windows) and app._blocked))
        check('warning_closes_when_lock_starts', app.warning_window is None)
        check_coverage(app, 'tray_scheduled', monitors())
        clock[0] = datetime(2026, 12, 13, 7, 0)
        check('tray_timer_automatically_ends_lock', wait_until(root, lambda: not app.lock_windows and not app._blocked))
        app.events.put('open')
        app.poll_events()
        root.update()
        check('tray_open_restores_window', root.state() == 'normal')
        tray_thread = app.tray.thread
        with patch.object(engine, 'disable', side_effect=OSError('test write failure')):
            app.run_background()
            check('quit_refuses_to_lose_disable_on_write_failure', app.quit() is False and not app.closing and root.state() == 'normal' and engine.config['enabled'])
        before_config = dict(engine.config)
        before_state = (Path(td) / 'state.json').read_bytes()
        clock[0] = datetime(2026, 12, 13, 23, 5)
        root.clipboard_clear()
        if clipboard_before is not None:
            root.clipboard_append(clipboard_before)
        with patch.object(engine, 'authenticate', side_effect=AssertionError('Unexpected current-password verification')):
            app.events.put('quit')
            app.poll_events()
            check('enabled_tray_exit_without_password', app.closing and not tray_thread.is_alive())
        reopened = Engine(td, now=lambda: clock[0], monotonic=lambda: ticks[0])
        before_config['enabled'] = False
        check('explicit_exit_preserves_plan_and_password', reopened.config == before_config)
        check('next_launch_stays_disabled_even_during_scheduled_time', not reopened.config['enabled'] and not reopened.status()['blocked'])
        check('explicit_exit_preserves_emergency_state', (Path(td) / 'state.json').read_bytes() == before_state)
    finally:
        try:
            root.clipboard_clear()
            if clipboard_before is not None:
                root.clipboard_append(clipboard_before)
        except tk.TclError:
            pass  # The explicit-exit test already destroyed the application.
        app.shutdown()
        check('shutdown_cancels_pending_callbacks', not app.jobs)

with tempfile.TemporaryDirectory(dir=BASE / 'test-data') as td:
    clock = [datetime(2026, 12, 11, 0, 5)]
    initial = Engine(td, now=lambda: clock[0])
    initial.save({**initial.config, 'enabled': True, 'password': hash_password(TEST_PASSWORD)})
    for phase, expected_blocked in (('before_unlock', True), ('after_unlock', False), ('next_night', True)):
        if phase == 'next_night':
            clock[0] = datetime(2026, 12, 12, 23, 5)
        root = tk.Tk()
        probe = App(root, Engine(td, now=lambda: clock[0]), safe_test=True, background=True)
        try:
            root.update()
            probe.tick(schedule=False)
            root.update()
            check('background_restart_' + phase, bool(probe.lock_windows) == expected_blocked and probe._blocked == expected_blocked)
            if phase == 'before_unlock':
                probe.lock_entry.insert(0, TEST_PASSWORD)
                probe.unlock_current_window(probe.lock_entry)
                check('restart_probe_password_releases_window', probe.engine.status()['released'] and not probe.lock_windows)
        finally:
            probe.shutdown()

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
                try:
                    old_clipboard = root.clipboard_get()
                except tk.TclError:
                    old_clipboard = None
                dialog = TimePicker(root, '00:00', '开始时间', scale)
                dialog.deiconify()
                root.update()
                check('dpi_picker_uses_padded_digits', dialog.hour_field.cget('text') == '00' and dialog.minute_field.cget('text') == '00')
                capture(dialog, f'time-picker-{int(scale * 100)}.png')
                dialog.cancel()
                confirmation = SaveConfirmation(root, scale, hash_password(TEST_PASSWORD))
                confirmation.deiconify()
                root.update()
                confirmation.entry.insert(0, TEST_PASSWORD)
                root.update()
                check('dpi_enable_confirmation_shows_all_64', confirmation.entry.text.bbox('1.0') is not None and confirmation.entry.text.bbox('1.63') is not None)
                check('dpi_enable_confirmation_button_not_clipped', confirmation.confirm_button.winfo_height() >= confirmation.confirm_button.winfo_reqheight() and confirmation.confirm_button.winfo_rooty() + confirmation.confirm_button.winfo_height() <= confirmation.winfo_rooty() + confirmation.winfo_height())
                capture(confirmation, f'enable-confirmation-{int(scale * 100)}.png')
                confirmation.backed_up.set(True)
                confirmation.entry.focus_force()
                root.update()
                confirmation.entry.event_generate('<Return>')
                root.update()
                check('dpi_enable_confirmation_enter_verifies', confirmation.result)
                root.withdraw()
                probe.show_lock(preview=True)
                root.update()
                field = probe.lock_entry
                value = TEST_PASSWORD
                check('layout_test_uses_64_characters', len(value) == 64)
                for char in value:
                    field.insert('end', char)
                    root.update()
                check('typed_64_characters_unchanged', field.get() == value)
                check('wide_input_is_one_line', (field.text.count('1.0', 'end-1c', 'displaylines') or (0,))[0] == 0)
                check('wide_first_and_last_characters_visible', field.text.bbox('1.0') is not None and field.text.bbox('1.63') is not None)
                check('input_counter_matches_length', field.counter.cget('text') == '已输入 64 位')
                field.focus_force()
                root.update()
                field.text.event_generate('<Control-a>')
                field.text.event_generate('<<Copy>>')
                root.update()
                check('copy_has_no_visual_wrap_characters', root.clipboard_get() == value)
                field.text.event_generate('<<Paste>>')
                root.update()
                check('paste_replaces_selection_without_truncation', field.get() == value)
                field.delete(0, 1)
                field.insert(0, value[0])
                root.update()
                check('editing_keeps_password_order', field.get() == value)
                capture(probe.lock_windows[0], f'wide-password-{int(scale * 100)}.png')
                screens[:] = [(0, 0, px(470), px(640))]
                probe.tick(schedule=False)
                root.update()
                field = probe.lock_entry
                check('relayout_preserves_entered_password', field.get() == value)
                check('narrow_input_wraps_into_multiple_lines', (field.text.count('1.0', 'end-1c', 'displaylines') or (0,))[0] >= 1)
                check('narrow_first_and_last_characters_visible', field.text.bbox('1.0') is not None and field.text.bbox('1.63') is not None)
                check('narrow_no_vertical_scroll_for_64', field.text.yview() == (0.0, 1.0))
                check('wrapping_does_not_change_password', field.get() == value and '\n' not in field.get())
                button = next(w for w in widgets(probe.lock_windows[0]) if w.winfo_class() == 'TButton' and w.cget('text') == '解锁预览')
                check('narrow_input_and_unlock_button_fit_screen', field.winfo_rooty() >= 0 and button.winfo_rooty() + button.winfo_height() <= screens[0][3])
                capture(probe.lock_windows[0], f'narrow-password-{int(scale * 100)}.png')
                field.delete(0, 'end')
                field.insert(0, 'Sleepgate')
                field.focus_force()
                root.update()
                field.event_generate('<Return>')
                root.update()
                check('adaptive_input_enter_submits_preview', not probe.lock_windows and not probe.preview)
                check('layout_probe_did_not_write_configuration', not (Path(td) / 'config.json').exists())
            finally:
                root.clipboard_clear()
                if old_clipboard is not None:
                    root.clipboard_append(old_clipboard)
                probe.shutdown()
                check('layout_probe_cancels_pending_callbacks', not probe.jobs)

(OUTPUT / 'ui-verification.json').write_text(json.dumps({'passed': True, 'version': VERSION, 'safe_test': True, 'app_user_model_id': current_app_identity(), 'monitors': monitors(), 'checks': report}, indent=2, ensure_ascii=False), encoding='utf-8')
print(json.dumps({'passed': True, 'checks': len(report)}, ensure_ascii=False))
