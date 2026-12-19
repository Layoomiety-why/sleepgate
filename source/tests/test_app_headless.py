"""Controller tests using Tcl variables only: no Tk windows, tray, hooks or input."""
import copy
from datetime import datetime, timedelta
from pathlib import Path
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import App, GREEN
from core import Engine


class View:
    def __init__(self):
        self.values = {}
        self.visible = False

    def configure(self, **values):
        self.values.update(values)

    def cget(self, key):
        return self.values.get(key)

    def pack(self, **kwargs):
        self.visible = True

    def pack_forget(self):
        self.visible = False

    def destroy(self):
        self.visible = False


class AppControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.clock = datetime(2026, 12, 10, 9, 0)
        self.engine = Engine(self.temp.name, now=lambda: self.clock)
        self.tcl = tk.Tcl()  # useTk=False; never loads Tk or creates a native window.
        a = self.app = App.__new__(App)
        a.engine = self.engine
        a.root = Mock()
        a.root.grab_current.return_value = None
        a.start = tk.StringVar(self.tcl)
        a.end = tk.StringVar(self.tcl)
        a.cutoff = tk.StringVar(self.tcl)
        a.autostart = tk.BooleanVar(self.tcl)
        a.reminder_choice = tk.StringVar(self.tcl)
        a.custom_reminder = tk.StringVar(self.tcl)
        for name in ('save_button', 'disable_button', 'home_button', 'overnight_label',
                     'home_reminder', 'home_cutoff', 'daily_duration', 'countdown_title', 'countdown_value',
                     'custom_reminder_frame', 'reminder_error', 'plan_status', 'home_time', 'countdown_label'):
            setattr(a, name, View())
        a.reminder_buttons = []
        a.notice_jobs = {}
        a.time_hint = View()
        a.notices = {key: View() for key in ('home', 'settings', 'help')}
        a.tick = Mock()  # A successful save must not schedule windows in this suite.
        a.safe_test = True
        a.lock_windows = []
        a._blocked = False
        a.warning_window = a.warning_start = a.warning_countdown = a._last_warning = None
        a.px = lambda value: value
        a.show_warning = Mock(side_effect=self.show_warning)
        a.load_form()
        for variable in (a.start, a.end, a.cutoff, a.autostart, a.reminder_choice, a.custom_reminder):
            variable.trace_add('write', a.settings_edited)

    def show_warning(self, start):
        self.app.warning_window = View()
        self.app.warning_start = start
        self.app.warning_countdown = View()

    def enable(self):
        candidate = copy.deepcopy(self.engine.config)
        candidate.update(enabled=True)
        self.engine.save(candidate)
        self.app.load_form()

    def test_initial_action_and_saved_home_ignore_drafts(self):
        a = self.app
        self.assertEqual(a.save_button.cget('text'), '保存并启用')
        self.assertEqual(a.home_button.cget('text'), '设置并启用')
        self.assertFalse(a.disable_button.visible)
        self.assertIn('23:00', a.home_time.cget('text'))
        a.start.set('22:50')
        a.reminder_choice.set('30 分钟')
        a.refresh_home(self.engine.status())
        self.assertIn('23:00', a.home_time.cget('text'))
        self.assertEqual(self.engine.config['reminder_minutes'], 5)

    def test_all_reminder_choices_persist_and_reopen(self):
        self.enable()
        for minutes in (5, 10, 15, 30, 1, 47, 120):
            with self.subTest(minutes=minutes):
                a = self.app
                a.reminder_choice.set('自定义')
                a.custom_reminder.set(str(minutes))
                a.save()
                self.assertEqual(Engine(self.temp.name).config['reminder_minutes'], minutes)
                a.load_form()
                self.assertEqual(a.reminder_choice.get(), f'{minutes} 分钟' if minutes in (5, 10, 15, 30) else '自定义')
                self.assertEqual(a.custom_reminder_frame.visible, minutes not in (5, 10, 15, 30))

    def test_invalid_drafts_never_confirm_or_write_and_error_survives_refresh(self):
        self.enable()
        a = self.app
        original = (Path(self.temp.name) / 'config.json').read_bytes()
        a.reminder_choice.set('自定义')
        for raw in ('', '0', '-1', '121', '2.5', 'hello', ' 10 ', '１２'):
            with self.subTest(raw=raw):
                a.custom_reminder.set(raw)
                a.save()
                a.refresh_settings_state()
                self.assertIn('1—120', a.reminder_error.cget('text'))
                self.assertEqual((Path(self.temp.name) / 'config.json').read_bytes(), original)
        a.custom_reminder.set('10')
        self.assertEqual(a.reminder_error.cget('text'), '')

    def test_saved_button_and_overnight_marker(self):
        self.enable()
        a = self.app
        self.assertEqual(a.save_button.cget('text'), '已保存')
        a.reminder_choice.set('10 分钟')
        self.assertEqual(a.save_button.cget('text'), '保存修改')
        a.reminder_choice.set('5 分钟')
        self.assertEqual(a.save_button.cget('state'), 'disabled')
        self.assertEqual(a.overnight_label.cget('text'), '次日')
        a.start.set('06:00')
        self.assertEqual(a.overnight_label.cget('text'), '')

    def test_write_failure_keep_saved_reminder_and_draft(self):
        self.enable()
        a = self.app
        a.reminder_choice.set('30 分钟')
        original = (Path(self.temp.name) / 'config.json').read_bytes()
        with patch.object(self.engine, 'save', side_effect=OSError('test write failure')):
            a.save()
        self.assertEqual(self.engine.config['reminder_minutes'], 5)
        self.assertEqual(a.reminder_choice.get(), '30 分钟')
        self.assertEqual((Path(self.temp.name) / 'config.json').read_bytes(), original)

    def test_autostart_failure_rolls_back_reminder(self):
        self.enable()
        a = self.app
        a.reminder_choice.set('15 分钟')
        a.safe_test = False
        original = (Path(self.temp.name) / 'config.json').read_bytes()
        with patch('app.set_autostart', side_effect=OSError('test registry failure')):
            a.save()
        self.assertEqual((Path(self.temp.name) / 'config.json').read_bytes(), original)
        self.assertEqual(a.reminder_choice.get(), '15 分钟')

    def test_home_shows_release_and_next_day_recovery(self):
        self.enable()
        self.clock = datetime(2026, 12, 10, 23, 10)
        self.engine.unlock_current_window(self.engine.challenge())
        self.app.refresh_home(self.engine.status())
        self.assertEqual(self.app.plan_status.cget('text'), '本次已放行')
        self.assertIn('明天 23:00', self.app.countdown_label.cget('text'))
        self.clock = datetime(2026, 12, 11, 0, 10)
        self.app.refresh_home(self.engine.status())
        self.assertIn('今天 23:00', self.app.countdown_label.cget('text'))

    def test_home_navigation_preserves_draft(self):
        a = self.app
        a.book = Mock()
        a.pages = {'settings': 'settings-page'}
        a.open_setup()
        a.book.select.assert_called_with('settings-page')
        self.enable()
        a.custom_reminder.set('47')
        a.reminder_choice.set('自定义')
        a.open_setup()
        a.book.select.assert_called_with('settings-page')
        self.assertEqual(a.custom_reminder.get(), '47')

    def test_runtime_reminder_uses_saved_value_and_does_not_repeat(self):
        self.clock = datetime(2026, 12, 10, 22, 40)
        self.engine.commitment_end = lambda: None  # Reminder-only unit; lock policy tested separately.
        self.enable()
        a = self.app
        a.reminder_choice.set('30 分钟')
        a.update_warning()
        a.show_warning.assert_not_called()
        a.save()
        a.update_warning()
        a.show_warning.assert_called_once()
        self.assertEqual(a.warning_countdown.cget('text'), '20:00')
        a.hide_warning()
        a.reminder_choice.set('自定义')
        a.custom_reminder.set('120')
        a.save()
        a.update_warning()
        self.clock += timedelta(minutes=1)
        a.update_warning()
        a.show_warning.assert_called_once()
        self.assertTrue(self.engine.config['enabled'])

    def test_warning_threshold_change_and_arrival_close_existing_popup(self):
        self.clock = datetime(2026, 12, 10, 22, 40)
        self.engine.commitment_end = lambda: None  # Reminder-only unit; lock policy tested separately.
        self.enable()
        a = self.app
        a.reminder_choice.set('30 分钟')
        a.save()
        a.update_warning()
        a.reminder_choice.set('5 分钟')
        a.save()
        a.update_warning()
        self.assertIsNone(a.warning_window)
        self.clock = datetime(2026, 12, 10, 22, 55)
        a.update_warning()
        a.show_warning.assert_called_once()  # Same start already notified.
        a.disable_schedule()
        self.assertFalse(self.engine.config['enabled'])
        a.save()
        a.update_warning()
        self.assertEqual(a.show_warning.call_count, 2)
        self.clock = datetime(2026, 12, 10, 23)
        a._blocked = True
        a.update_warning()
        self.assertIsNone(a.warning_window)

    def test_picker_rejects_each_conflict_without_changing_draft(self):
        a = self.app
        a.ui_scale = 1
        a.hide_warning = Mock()
        with patch('app.TimePicker') as picker:
            for field, value in [(a.start, '12:00'), (a.end, '12:00'),
                                 (a.cutoff, '23:00'), (a.cutoff, '23:01')]:
                before = a.form_settings()
                picker.return_value.show.return_value = value
                a.pick_time(field, 'test')
                self.assertEqual(a.form_settings(), before)
                self.assertIn('截止时间', a.time_hint.cget('text'))
            picker.return_value.show.return_value = '22:59'
            a.pick_time(a.cutoff, 'test')
            self.assertEqual(a.cutoff.get(), '22:59')
            self.assertIn('每天 22:59 至次日 07:00', a.time_hint.cget('text'))

    def test_success_timer_is_per_page_and_cannot_clear_new_error(self):
        a = self.app
        a.root.after.side_effect = ['first', 'second']
        a.notify('saved', GREEN, 'settings')
        self.assertEqual(a.root.after.call_args.args[0], 3000)
        a.notify('updated', GREEN, 'help')
        expire = a.root.after.call_args.args[1]
        a.notify('error', '#a34435', 'settings')
        a.root.after_cancel.assert_called_once_with('first')
        expire()
        self.assertEqual(a.notices['help'].cget('text'), '')
        self.assertEqual(a.notices['settings'].cget('text'), 'error')
        a.start.set('22:30')
        self.assertEqual(a.notices['settings'].cget('text'), '')

    def test_crossing_saved_cutoff_cannot_postpone_it(self):
        self.enable()
        a = self.app
        a.cutoff.set('15:35')
        a.save()
        self.assertEqual(self.engine.config['cutoff'], '15:35')
        self.clock = datetime(2026, 12, 10, 15, 34)
        a.cutoff.set('19:00')
        self.clock += timedelta(minutes=1)
        a.safe_test = False
        with patch('app.set_autostart') as startup:
            a.save()
            startup.assert_not_called()
        self.assertEqual(Engine(self.temp.name).config['cutoff'], '15:35')
        self.assertEqual(a.home_button.cget('state'), 'disabled')

    def test_midnight_summary_and_previous_day_reminder(self):
        self.engine.config.update(start='00:05', end='08:15', cutoff='22:00', reminder_minutes=15)
        a = self.app
        a.load_form()
        self.assertEqual(a.home_reminder.cget('text'), '前一天 23:50')
        self.assertEqual(a.daily_duration.cget('text'), '每天锁屏 8 小时 10 分钟')
        self.assertIn('22:00 至次日 08:15', a.time_hint.cget('text'))
        a.end.set('08:05')
        self.assertEqual(a.daily_duration.cget('text'), '每天锁屏 8 小时')
        self.assertIn('08:15', a.home_time.cget('text'))

    def test_same_day_summary_and_countdown(self):
        self.engine.config.update(start='10:00', end='10:25', cutoff='09:30', enabled=True)
        a = self.app
        a.load_form()
        self.assertEqual(a.countdown_value.cget('text'), '1 小时')
        self.assertEqual(a.daily_duration.cget('text'), '每天锁屏 25 分钟')
        self.assertIn('09:30 至 10:25', a.time_hint.cget('text'))
        self.clock += timedelta(minutes=59, seconds=58)
        a.refresh_home(a.home_state)
        self.assertEqual(a.countdown_value.cget('text'), '2 秒')

    def test_unchanged_refresh_skips_widget_writes(self):
        a = self.app
        with patch.object(a.save_button, 'configure') as save, patch.object(a.countdown_value, 'configure') as countdown:
            a.refresh_settings_state()
            a.refresh_home(self.engine.status())
            save.assert_not_called()
            countdown.assert_not_called()

    def test_hidden_tick_keeps_policy_and_skips_paint(self):
        a = self.app
        self.enable()
        self.clock = datetime(2026, 12, 10, 23, 10)
        a.preview = False
        a.guard_error = None
        a.root.winfo_viewable.return_value = False
        a.show_lock = Mock()
        a.refresh_settings_state = Mock()
        a.refresh_home = Mock()
        App.tick(a, schedule=False)
        self.assertIsNone(a.last_exception)
        a.show_lock.assert_called_once()
        a.refresh_settings_state.assert_not_called()
        a.refresh_home.assert_not_called()

    def test_tray_pending_does_not_block_or_hide_reopened_window(self):
        a = self.app
        a.tray = None
        a.events = Mock()
        a.later = Mock()
        with patch('app.TrayIcon') as tray:
            tray.return_value.ready.is_set.return_value = False
            tray.return_value.error = None
            a.run_background()
            a.run_background()
            tray.assert_called_once()
            a.later.assert_called_once()
            a.restore()
            a.tray.ready.is_set.return_value = True
            a.later.call_args.args[1]()
            a.root.withdraw.assert_not_called()
            a.run_background()
            a.root.withdraw.assert_called_once()

    def test_tray_timeout_keeps_window_available(self):
        a = self.app
        a.tray = Mock(error=None)
        a.tray.ready.is_set.return_value = False
        a.notify = Mock()
        a.check_tray(0)
        self.assertIsNone(a.tray)
        a.root.deiconify.assert_called_once()
        a.notify.assert_called_once()

    def test_faq_toggle_does_not_change_settings(self):
        button, answer = View(), View()
        answer.winfo_manager = lambda: 'pack' if answer.visible else ''
        button.arrow = View()
        self.app.arrows = [0, 1]
        self.app.faq_items = [(button, answer)]
        self.app.toggle_faq(answer)
        self.assertTrue(answer.visible)
        self.app.toggle_faq(answer)
        self.assertFalse(answer.visible)
        self.assertFalse((Path(self.temp.name) / 'config.json').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
