#![windows_subsystem = "windows"]
mod about;
mod checks;
mod overlay;
mod platform;
mod policy;
mod theme;
mod ui;
mod update;
mod update_key;
use chrono::{Local, NaiveDateTime};
use overlay::VIEW;
use platform::*;
use policy::{Engine, Result};
use serde_json::{json, Value};
use std::{
    env,
    mem::{size_of, zeroed},
    path::PathBuf,
    ptr::{null, null_mut},
};
use ui::*;
use windows_sys::Win32::{
    Foundation::*,
    Graphics::Gdi::*,
    System::{LibraryLoader::GetModuleHandleW, Threading::*},
    UI::{
        Controls::{EM_GETSEL, EM_SETLIMITTEXT, EM_SETSEL},
        HiDpi::*,
        Input::KeyboardAndMouse::*,
        Shell::*,
        WindowsAndMessaging::*,
    },
};
const TRAY: u32 = WM_APP + 1;
const ACTION: u32 = WM_APP + 2;
fn w(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}
fn error() -> String {
    std::io::Error::last_os_error().to_string()
}
unsafe fn module() -> HINSTANCE {
    GetModuleHandleW(null())
}
unsafe fn icon() -> HICON {
    LoadIconW(module(), 1 as _)
}
unsafe fn window(
    class: &str,
    title: &str,
    style: u32,
    ex: u32,
    x: i32,
    y: i32,
    width: i32,
    height: i32,
) -> HWND {
    CreateWindowExW(
        ex,
        w(class).as_ptr(),
        w(title).as_ptr(),
        style,
        x,
        y,
        width,
        height,
        null_mut(),
        null_mut(),
        module(),
        null(),
    )
}
// Keep synchronous window callbacks independent of mutable application state.
unsafe extern "system" fn proc(h: HWND, m: u32, a: usize, b: isize) -> isize {
    match m {
        WM_LBUTTONDOWN if !GetDlgItem(h, 21).is_null() => {
            // Blank space should commit an edit just like tabbing to a different control.
            SetFocus(h);
            0
        }
        WM_ACTIVATE
            if a & 0xffff == WA_INACTIVE as usize
                && (21..=23).contains(&GetWindowLongPtrW(h, GWLP_USERDATA)) =>
        {
            PostMessageW(h, ACTION, 69, 0);
            0
        }
        WM_CTLCOLOREDIT | WM_CTLCOLORSTATIC if (21..=23).contains(&GetDlgCtrlID(b as HWND)) => {
            SetTextColor(a as _, theme::rgb(theme::INK));
            SetBkColor(a as _, theme::rgb(theme::FIELD));
            SetDCBrushColor(a as _, theme::rgb(theme::FIELD));
            GetStockObject(DC_BRUSH) as _
        }
        WM_COMMAND | WM_CLOSE | WM_DISPLAYCHANGE | TRAY => {
            PostMessageW(
                h,
                ACTION,
                if m == WM_CLOSE {
                    100
                } else if m == TRAY {
                    101
                } else if m == WM_DISPLAYCHANGE {
                    102
                } else {
                    a
                },
                b,
            );
            0
        }
        WM_DRAWITEM if b != 0 => {
            theme::draw(&*(b as *const _));
            1
        }
        WM_PAINT if !GetDlgItem(h, 1).is_null() && !GetDlgItem(h, 2).is_null() => {
            let mut ps = zeroed();
            let dc = BeginPaint(h, &mut ps);
            theme::backdrop(h, dc);
            EndPaint(h, &ps);
            0
        }
        WM_PRINTCLIENT if !GetDlgItem(h, 1).is_null() => {
            theme::backdrop(h, a as _);
            0
        }
        WM_ERASEBKGND if !GetDlgItem(h, 1).is_null() => 1,
        WM_CTLCOLORSTATIC => {
            SetTextColor(a as _, 0x493e20);
            SetBkColor(a as _, 0xffffff);
            GetStockObject(WHITE_BRUSH) as _
        }
        _ => DefWindowProcW(h, m, a, b),
    }
}
unsafe extern "system" fn lock_proc(h: HWND, m: u32, a: usize, b: isize) -> isize {
    match m {
        WM_SETFOCUS | WM_INPUTLANGCHANGE => {
            overlay::english_only(h);
            DefWindowProcW(h, m, a, b)
        }
        WM_INPUTLANGCHANGEREQUEST | WM_IME_CHAR | WM_IME_COMPOSITION => 0,
        WM_PAINT => {
            let mut ps = zeroed();
            let dc = BeginPaint(h, &mut ps);
            overlay::paint(h, dc);
            EndPaint(h, &ps);
            0
        }
        WM_PRINTCLIENT => {
            overlay::paint(h, a as _);
            0
        }
        WM_ERASEBKGND => 1,
        WM_CLOSE | WM_SYSCOMMAND if m == WM_CLOSE || a & 0xfff0 == SC_CLOSE as usize => 0,
        WM_DRAWITEM if b != 0 => {
            theme::draw(&*(b as *const _));
            1
        }
        WM_COMMAND => {
            SetFocus(h);
            proc(h, m, a, b)
        }
        _ => DefWindowProcW(h, m, a, b),
    }
}
fn countdown(n: i64) -> String {
    format!("{:02}:{:02}:{:02}", n / 3600, n / 60 % 60, n % 60)
}
struct App {
    e: Engine,
    h: HWND,
    popup: HWND,
    reminded: [Option<NaiveDateTime>; 2],
    sandbox: bool,
    tray: bool,
    screens: Vec<HWND>,
    preview: bool,
    hook: HHOOK,
    event: HANDLE,
    updates: update::Settings,
    replacement: Option<update::Replacement>,
}
#[derive(Debug, PartialEq)]
enum Startup {
    Background,
    Main,
    About,
}

fn startup(background: bool, updated: bool) -> Startup {
    // Older updaters also pass --background when starting a new release.
    if updated {
        Startup::About
    } else if background {
        Startup::Background
    } else {
        Startup::Main
    }
}

#[test]
fn update_reopens_about_even_from_older_updaters() {
    assert_eq!(startup(true, true), Startup::About);
    assert_eq!(startup(false, true), Startup::About);
    assert_eq!(startup(true, false), Startup::Background);
    assert_eq!(startup(false, false), Startup::Main);
}

impl App {
    unsafe fn show(&self) {
        let h = self
            .screens
            .first()
            .copied()
            .unwrap_or(if self.popup.is_null() {
                self.h
            } else {
                self.popup
            });
        if h == self.h {
            let t = Local::now().naive_local();
            home(h, &self.e, t, false, self.e.locked(t));
        }
        ShowWindow(h, SW_RESTORE);
        SetForegroundWindow(h);
        SetFocus(h);
    }
    unsafe fn close_overlay(&mut self) {
        if !self.hook.is_null() {
            UnhookWindowsHookEx(self.hook);
            self.hook = null_mut();
        }
        for x in self.screens.drain(..) {
            DestroyWindow(x);
        }
        self.preview = false;
        VIEW.set(Default::default());
    }
    unsafe fn open(&mut self, preview: bool) -> Result<()> {
        let hits = self.e.recent(Local::now().naive_local());
        let target = if preview {
            policy::challenge(hits)?
        } else {
            self.e.challenge.clone()
        };
        self.dismiss();
        self.close_overlay();
        self.preview = preview;
        VIEW.set(overlay::View {
            preview,
            hits,
            target,
            ..Default::default()
        });
        self.screens = overlay::create(preview)?;
        if !preview && !self.sandbox {
            self.hook = SetWindowsHookExW(WH_KEYBOARD_LL, Some(guard), module(), 0);
            if self.hook.is_null() {
                return Err("快捷键保护启动失败".into());
            }
        }
        Ok(())
    }
    unsafe fn update_guard(&self) -> Result<()> {
        if self.sandbox {
            return Err("测试模式不安装更新".into());
        }
        self.e.allow_update(Local::now().naive_local())?;
        if !self.screens.is_empty() || dirty(self.h, &self.e.cfg) {
            return Err("请先关闭预览或处理计划草稿".into());
        }
        Ok(())
    }
    unsafe fn poll_update(&mut self) {
        if self.popup.is_null() || GetWindowLongPtrW(self.popup, GWLP_USERDATA) != 7 {
            return;
        }
        if self.updates.installing
            && self.e.locked(Local::now().naive_local())
        {
            self.updates = Default::default();
            self.updates.state = update::State::Error("已到截止时间，取消更新".into());
        }
        if let Some(data) = self.updates.poll() {
            let install = || -> Result<update::Replacement> {
                self.update_guard()?;
                let exe = env::current_exe().map_err(|e| e.to_string())?;
                let pending = update::replace(&exe, &data).map_err(|e| e.to_string())?;
                if let Err(reason) = self.update_guard() {
                    pending.restore().map_err(|e| e.to_string())?;
                    return Err(reason);
                }
                Ok(pending)
            };
            match install() {
                Ok(pending) => {
                    self.replacement = Some(pending);
                    return;
                }
                Err(reason) => self.updates.state = update::State::Error(reason),
            }
        }
        label(self.popup, 77, &self.updates.status());
    }
    unsafe fn dismiss(&mut self) {
        self.updates = Default::default();
        if !self.popup.is_null() {
            EnableWindow(self.h, 1);
            DestroyWindow(self.popup);
            self.popup = null_mut();
        }
    }
    unsafe fn tick(&mut self) -> Result<()> {
        let now = Local::now();
        let epoch = now.timestamp_millis() as f64 / 1000.;
        let t = now.naive_local();
        let result = self.e.blocked(t, epoch);
        let blocked = result
            .as_ref()
            .copied()
            .unwrap_or_else(|_| self.e.active(t, "start"));
        if blocked
            && (self.screens.is_empty()
                || self.preview
                || VIEW.with_borrow(|v| v.target.len() != self.e.challenge.len()))
        {
            self.open(false)?
        }
        if !blocked && !self.preview && !self.screens.is_empty() {
            self.close_overlay()
        }

        let end = self.e.next(t, "end");
        let locked = self.e.locked(t);
        if !self.popup.is_null() && GetWindowLongPtrW(self.popup, GWLP_USERDATA) != 7 {
            if locked {
                self.dismiss();
            } else {
                picker_limits(self.h, self.popup, &self.e);
            }
        }
        if !self.screens.is_empty() {
            let retry = self.e.retry(epoch);
            let (full, status_changed) = VIEW.with_borrow_mut(|v| {
                let old_status = std::mem::take(&mut v.status);
                let old_hits = v.hits;
                let replaced = !v.preview && v.target != self.e.challenge;
                if replaced {
                    v.target = self.e.challenge.clone();
                    v.typed.clear();
                    v.pos = 0
                }
                if !v.preview {
                    v.hits = self.e.recent(t);
                }
                v.status = if result.is_err() {
                    "状态写入失败，正在重试".into()
                } else if self.preview {
                    "预览模式，按 Enter 返回".into()
                } else if retry > 0 {
                    format!("请等待 {retry} 秒再试")
                } else {
                    format!(
                        "本次限制至 {}    剩余 {}",
                        end.format("%H:%M"),
                        countdown((end - t).num_seconds() + 1)
                    )
                };
                (replaced || old_hits != v.hits, old_status != v.status)
            });
            for &h in &self.screens {
                if full {
                    InvalidateRect(h, null(), 0);
                } else if status_changed {
                    overlay::status_changed(h);
                }
                SetWindowPos(
                    h,
                    HWND_TOPMOST,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                );
            }
        }
        if self.tray && !self.sandbox {
            for (i, last) in self.reminded.iter_mut().enumerate() {
                let cutoff = i == 1;
                if let Some(target) = self.e.reminder(t, cutoff) {
                    if *last != Some(target) && notify(self.h, cutoff, target, t) {
                        *last = Some(target);
                    }
                }
            }
        }
        if IsWindowVisible(self.h) != 0 {
            home(self.h, &self.e, t, blocked, locked);
            if current(self.h) == 2 {
                summary(self.h, &self.e);
            }
        }
        result.map(|_| ())
    }
    unsafe fn action(&mut self, owner: HWND, a: usize, b: isize) -> Result<()> {
        let h = self.h;
        let now = Local::now();
        let t = now.naive_local();
        let id = (a & 65535) as i32;
        if owner == self.popup && !self.popup.is_null() {
            let field = GetWindowLongPtrW(owner, GWLP_USERDATA) as i32;
            if field == 7 {
                match id {
                    71 | 73 => about::page(owner, id),
                    77 => {
                        let guard = if matches!(self.updates.state, update::State::Available(_)) {
                            self.update_guard()
                        } else { Ok(()) };
                        if let Err(reason) = guard {
                            self.updates.state = update::State::Error(reason);
                        } else {
                            self.updates.start();
                        }
                        label(owner, 77, &self.updates.status());
                    }
                    78 | 79 => {
                        let url = format!("{}{}", update::REPO, if id == 79 { "/releases" } else { "" });
                        ShellExecuteW(owner, w("open").as_ptr(), w(&url).as_ptr(), null(), null(), SW_SHOWNORMAL);
                    }
                    100 | 2 | 76 => self.dismiss(),
                    _ => {}
                }
                return Ok(());
            }
            match id {
                61..=64 | 110..=145 => {
                    if id >= 110 {
                        let value = if id < 134 { id - 110 } else { (id - 134) * 5 };
                        label(
                            owner,
                            if id < 134 { 65 } else { 66 },
                            &format!("{value:02}"),
                        );
                    } else {
                        let s = format!("{}:{}", text(owner, 65), text(owner, 66));
                        let delta = match id {
                            61 => 60,
                            62 => 1,
                            63 => -60,
                            _ => -1,
                        };
                        let next = adjust_time(&s, delta)?;
                        label(owner, 65, &next[..2]);
                        label(owner, 66, &next[3..]);
                    }
                    picker_limits(h, owner, &self.e);
                    for i in 110..=145 {
                        InvalidateRect(GetDlgItem(owner, i), null(), 0);
                    }
                }
                69 => {
                    picker_limits(h, owner, &self.e);
                    if IsWindowEnabled(GetDlgItem(owner, 69)) == 0 {
                        self.dismiss();
                        return Ok(());
                    }
                    let s = format!("{}:{}", text(owner, 65), text(owner, 66));
                    self.dismiss();
                    if self.e.locked(t) {
                        return Err("计划已锁定".into());
                    }
                    label(h, field, &s);
                    summary(h, &self.e);
                    label(h, 6, "");
                }
                100 | 68 => self.dismiss(),
                _ => {}
            }
            return Ok(());
        }
        if owner != h && !self.screens.contains(&owner) {
            return Ok(());
        }
        match id {
            14 if self.e.locked(t) => return Ok(()),
            1..=2 | 14 => {
                page(h, if id == 14 { 2 } else { id });
                if IsWindowVisible(h) == 0 {
                    self.show()
                }
            }
            9 | 13 => {
                if self.e.enabled() {
                    let mut c = self.e.cfg.clone();
                    c["enabled"] = json!(false);
                    self.e.save(c, t)?;
                }
                if id == 9 {
                    PostQuitMessage(0)
                } else {
                    summary(h, &self.e);
                    label(h, 6, "已停用计划，其他设置已保留。")
                }
            }
            44..=46 if self.popup.is_null() && !self.e.locked(t) => {
                let (_, k, _, _) = TIME_FIELDS[(id - 44) as usize];
                self.popup = picker(h, id - 23, self.e.cfg[k].as_str().unwrap())?;
                picker_limits(h, self.popup, &self.e);
            }
            21..=23 if a >> 16 == EN_SETFOCUS as usize => {
                SendMessageW(GetDlgItem(h, id), EM_SETSEL as _, 0, -1);
            }
            21..=23 if a >> 16 == EN_CHANGE as usize => summary(h, &self.e),
            21..=23 if a >> 16 == EN_KILLFOCUS as usize => {
                if let Ok(value) = parse_time(&text(h, id)) {
                    label(h, id, &value)
                }
                summary(h, &self.e);
            }
            24 | 29 if a >> 16 == EN_SETFOCUS as usize => {
                label(h, if id == 24 { 47 } else { 48 }, "")
            }
            24 | 29 if a >> 16 == EN_KILLFOCUS as usize => {
                let (key, flag, err) = if id == 24 {
                    ("reminder_minutes", "reminder_enabled", 47)
                } else {
                    ("cutoff_reminder_minutes", "cutoff_reminder_enabled", 48)
                };
                if self.e.cfg[flag] != true {
                    return Ok(());
                }
                if let Some(value) = lead_minutes(&text(h, id)) {
                    label(h, err, "");
                    if self.e.cfg[key] != value {
                        let mut c = self.e.cfg.clone();
                        c[key] = json!(value);
                        if let Err(msg) = self.e.save(c, t) {
                            label(h, id, &self.e.cfg[key].to_string());
                            return Err(msg);
                        }
                    }
                    label(h, id, &value.to_string());
                } else {
                    label(h, err, "可填 1～120 分钟");
                }
            }
            25 | 41 | 42 => {
                let key = match id {
                    25 => "autostart",
                    41 => "reminder_enabled",
                    _ => "cutoff_reminder_enabled",
                };
                let mut c = self.e.cfg.clone();
                let on = c[key] != true;
                c[key] = json!(on);
                save_settings(&mut self.e, c, self.sandbox)?;
                label(h, id, if on { "1" } else { "0" });
                if id != 25 {
                    let (field, k, err) = if id == 41 {
                        (24, "reminder_minutes", 47)
                    } else {
                        (29, "cutoff_reminder_minutes", 48)
                    };
                    label(h, field, &self.e.cfg[k].to_string());
                    label(h, err, "");
                    refresh_reminder(h, id);
                }
            }
            26 => {
                if self.e.enabled() && !dirty(h, &self.e.cfg) {
                    return Ok(());
                }
                let c = form(h, &self.e, t)?;
                self.e.save(c, t)?;
                reset_times(h, &self.e);
                label(h, 28, "计划已保存");
                SetTimer(h, 2, 2000, None);
            }
            19 if self.screens.is_empty() => self.open(true)?,
            7 if self.popup.is_null() && self.screens.is_empty() => {
                self.popup = about::open(h)?;
            }
            80 | 81 if self.screens.contains(&owner) => {
                if self.preview && self.e.blocked(t, now.timestamp_millis() as f64 / 1000.)? {
                    return self.tick();
                }
                if id == 81 {
                    let hits = VIEW.with_borrow(|v| v.hits);
                    if hits >= 4 || VIEW.with_borrow(|v| v.target.is_empty()) {
                        return self.tick();
                    }
                    let target = policy::challenge(hits)?;
                    if !self.preview {
                        self.e.challenge = target.clone()
                    }
                    VIEW.set(overlay::View {
                        preview: self.preview,
                        hits,
                        target,
                        ..Default::default()
                    });
                    for &screen in &self.screens {
                        InvalidateRect(screen, null(), 0);
                    }
                } else if self.preview {
                    self.close_overlay();
                    self.show();
                } else {
                    let input = VIEW.with_borrow(|v| v.typed.clone());
                    if !input.is_empty()
                        && input.len() == self.e.challenge.len()
                        && self
                            .e
                            .unlock(&input, t, now.timestamp_millis() as f64 / 1000.)?
                    {
                        self.close_overlay();
                    }
                }
            }
            100 if owner == h => {
                if self.tray || self.sandbox {
                    reset_times(h, &self.e);
                    ShowWindow(h, SW_HIDE);
                } else {
                    return Err("托盘不可用，请最小化窗口".into());
                }
            }
            101 => match b as u32 {
                WM_LBUTTONUP => self.show(),
                WM_RBUTTONUP => menu(h),
                _ => {}
            },
            102 if owner == h && !self.screens.is_empty() => {
                let new = overlay::create(self.preview)?;
                for old in self.screens.drain(..) {
                    DestroyWindow(old);
                }
                self.screens = new;
            }
            _ => return Ok(()),
        }
        self.tick()
    }
    unsafe fn run(&mut self, mode: Startup, preview: bool) -> Result<()> {
        let restart = RegisterWindowMessageW(w("TaskbarCreated").as_ptr());
        self.tray = !self.sandbox && tray(self.h, NIM_ADD);
        if SetTimer(self.h, 1, 1000, None) == 0 {
            return Err(error());
        }
        if let Err(s) = self.tick() {
            label(self.h, 6, &s)
        }
        // Reconcile persisted releases and the current time before showing
        // settings or letting a preview replace a live restriction.
        if self.screens.is_empty() {
            if mode != Startup::Background {
                self.show();
                if mode == Startup::About && !preview {
                    match about::open(self.h) {
                        Ok(popup) => self.popup = popup,
                        Err(reason) => label(self.h, 6, &reason),
                    }
                }
            }
            if preview {
                self.open(true)?;
                if let Err(s) = self.tick() {
                    label(self.h, 6, &s)
                }
            }
        }
        if mode == Startup::About {
            update::ready();
        }
        let mut m: MSG = zeroed();
        while GetMessageW(&mut m, null_mut(), 0, 0) > 0 {
            let parent = GetAncestor(m.hwnd, GA_ROOT);
            let result = if m.message == WM_TIMER && m.hwnd == self.h && m.wParam == 2 {
                KillTimer(self.h, 2);
                if text(self.h, 28) == "计划已保存" {
                    label(self.h, 28, "");
                }
                Ok(())
            } else if m.message == WM_TIMER && m.hwnd == self.h {
                if WaitForSingleObject(self.event, 0) == 0 {
                    self.show()
                }
                if !self.tray && !self.sandbox {
                    self.tray = tray(self.h, NIM_ADD)
                }
                self.poll_update();
                if self.replacement.is_some() {
                    break;
                }
                self.tick()
            } else if m.message == restart && m.hwnd == self.h && !self.sandbox {
                self.tray = tray(self.h, NIM_ADD);
                Ok(())
            } else if m.message == ACTION {
                self.action(m.hwnd, m.wParam, m.lParam)
            } else if !self.popup.is_null()
                && parent == self.popup
                && GetWindowLongPtrW(parent, GWLP_USERDATA) == 7
                && m.message == WM_KEYDOWN
                && matches!(m.wParam, 13 | 27)
            {
                let id = if m.wParam == 27 {
                    100
                } else {
                    GetDlgCtrlID(m.hwnd)
                };
                self.action(parent, id as usize, 0)
            } else if !self.popup.is_null()
                && parent == self.popup
                && GetWindowLongPtrW(parent, GWLP_USERDATA) != 7
                && (m.message == WM_MOUSEWHEEL
                    || (m.message == WM_KEYDOWN && matches!(m.wParam, 13 | 27 | 38 | 40)))
            {
                let minute = !matches!(GetDlgCtrlID(m.hwnd), 65 | 110..=133);
                let up = if m.message == WM_MOUSEWHEEL {
                    ((m.wParam >> 16) as i16) > 0
                } else {
                    m.wParam == 38
                };
                let id = match (m.message, m.wParam) {
                    (WM_KEYDOWN, 13) => match GetDlgCtrlID(m.hwnd) {
                        i @ (62 | 64 | 68 | 110..=145) => i as usize,
                        _ => 69,
                    },
                    (WM_KEYDOWN, 27) => 68,
                    _ => 61 + minute as usize + if up { 0 } else { 2 },
                };
                self.action(parent, id, 0)
            } else if parent == self.h
                && m.message == WM_KEYDOWN
                && m.wParam == 13
                && matches!(GetDlgCtrlID(m.hwnd), 24 | 29)
            {
                SetFocus(GetDlgItem(
                    self.h,
                    if GetDlgCtrlID(m.hwnd) == 24 { 41 } else { 42 },
                ));
                Ok(())
            } else if parent == self.h
                && m.message == WM_KEYDOWN
                && (21..=23).contains(&GetDlgCtrlID(m.hwnd))
                && matches!(m.wParam, 13 | 27 | 38 | 40)
            {
                let field = GetDlgCtrlID(m.hwnd);
                if m.wParam == 13 || m.wParam == 27 {
                    if m.wParam == 27 {
                        let (_, k, _, _) = TIME_FIELDS[(field - 21) as usize];
                        label(self.h, field, self.e.cfg[k].as_str().unwrap());
                    }
                    SetFocus(GetDlgItem(self.h, field + 23));
                } else {
                    let hours = SendMessageW(m.hwnd, EM_GETSEL as _, 0, 0) & 65535 < 3;
                    let delta = if hours { 60 } else { 1 };
                    if let Ok(s) = adjust_time(
                        &text(self.h, field),
                        if m.wParam == 38 { delta } else { -delta },
                    ) {
                        label(self.h, field, &s);
                        SendMessageW(
                            m.hwnd,
                            EM_SETSEL as _,
                            if hours { 0 } else { 3 },
                            if hours { 2 } else { 5 },
                        );
                        summary(self.h, &self.e);
                    }
                }
                Ok(())
            } else if self.screens.contains(&parent)
                && (matches!(m.message, WM_CHAR | WM_KEYDOWN)
                    || m.message == WM_LBUTTONDOWN && parent == m.hwnd)
            {
                // Do not translate a second time through the active system IME.
                if m.message == WM_CHAR {
                    continue;
                }
                let (msg, key) = if m.message == WM_KEYDOWN {
                    overlay::key_event(m.wParam, m.lParam)
                } else {
                    (m.message, m.wParam)
                };
                let id = overlay::input(parent, &self.screens, msg, key, m.lParam);
                if id != 0 {
                    self.action(parent, id, 0)
                } else {
                    Ok(())
                }
            } else {
                if (parent != self.h && parent != self.popup) || IsDialogMessageW(parent, &m) == 0 {
                    TranslateMessage(&m);
                    DispatchMessageW(&m);
                }
                Ok(())
            };
            if let Err(s) = result {
                label(self.h, 6, &s);
                if self.screens.is_empty() {
                    if IsWindowVisible(self.h) == 0 {
                        self.show()
                    }
                } else {
                    VIEW.with_borrow_mut(|v| v.note = "操作失败，请重试".into());
                    for &screen in &self.screens {
                        InvalidateRect(screen, null(), 0);
                    }
                }
            }
        }
        self.close_overlay();
        window_app_id(self.h, None);
        if self.tray {
            tray(self.h, NIM_DELETE);
        }
        Ok(())
    }
}
const FORMAL_DATA: &str = r"F:\ProgramData\SleepGate";

fn data_root(exe: &std::path::Path) -> Result<PathBuf> {
    if exe.parent().is_some_and(|dir| {
        dir.as_os_str()
            .eq_ignore_ascii_case(r"F:\Program Files\SleepGate")
    }) {
        return Ok(PathBuf::from(FORMAL_DATA));
    }
    Ok(PathBuf::from(env::var_os("LOCALAPPDATA").ok_or("未找到本地数据目录")?).join("SleepGate"))
}

#[test]
fn installed_data_root() {
    for exe in [
        r"F:\Program Files\SleepGate\SleepGate.exe",
        r"f:\program files\sleepgate\SleepGate.exe",
    ] {
        assert_eq!(data_root(exe.as_ref()).unwrap(), PathBuf::from(FORMAL_DATA));
    }
    assert_eq!(
        data_root(r"D:\Portable\SleepGate.exe".as_ref()).unwrap(),
        PathBuf::from(env::var_os("LOCALAPPDATA").unwrap()).join("SleepGate")
    );
}

unsafe fn start() -> Result<()> {
    let args: Vec<_> = env::args_os().collect();
    let arg = |s: &str| args.iter().position(|x| x == s);
    let path = |i: usize| args.get(i + 1).map(PathBuf::from).ok_or("缺少路径");
    if let Some(i) = arg("--diagnose") {
        return policy::atomic(&path(i)?, &checks::run()?);
    }
    let default = data_root(&env::current_exe().map_err(|e| e.to_string())?)?;
    let sandbox = arg("--data-dir").is_some();
    let dir = if let Some(i) = arg("--data-dir") {
        std::path::absolute(path(i)?).map_err(|e| e.to_string())?
    } else {
        default.clone()
    };
    let alias = sandbox && dir.canonicalize().is_ok_and(|p| {
        [&default, &PathBuf::from(FORMAL_DATA)]
            .iter()
            .any(|root| root.canonicalize().is_ok_and(|q| p == q))
    });
    if alias {
        return Err("测试目录不能指向正式数据目录".into());
    }
    // Settings accept only digits and ':' and the overlay handles physical keys.
    // Opt this UI thread out of IME composition before creating any windows.
    // Keep the per-overlay fallback for systems where this call fails.
    windows_sys::Win32::UI::Input::Ime::ImmDisableIME(GetCurrentThreadId());
    SetCurrentProcessExplicitAppUserModelID(w(APP_ID).as_ptr());
    let (mutex, event) = singleton(&dir)?;
    let e = Engine::load(dir)?;
    SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_SYSTEM_AWARE);
    for (name, callback) in [
        ("SleepGateNative", proc as WindowProc),
        ("SleepGateAbout", about::procedure as WindowProc),
        ("SleepGateOverlay", lock_proc as WindowProc),
    ] {
        let class_name = w(name);
        let class = WNDCLASSW {
            lpfnWndProc: Some(callback),
            hInstance: module(),
            hIcon: icon(),
            hCursor: LoadCursorW(null_mut(), IDC_ARROW),
            hbrBackground: GetStockObject(WHITE_BRUSH) as _,
            lpszClassName: class_name.as_ptr(),
            ..zeroed()
        };
        if RegisterClassW(&class) == 0 {
            return Err(error());
        }
    }
    let h = setup(&e)?;
    // Override any launcher grouping before the first ShowWindow.
    use windows_sys::Win32::System::Com::{
        CoInitializeEx, CoUninitialize, COINIT_APARTMENTTHREADED,
    };
    let com = CoInitializeEx(null(), COINIT_APARTMENTTHREADED as u32);
    window_app_id(h, Some(APP_ID));
    for kind in [ICON_BIG, ICON_SMALL] {
        SendMessageW(h, WM_SETICON, kind as _, icon() as _);
    }
    let mut app = App {
        updates: Default::default(),
        replacement: None,
        h,
        popup: null_mut(),
        e,
        sandbox,
        tray: false,
        reminded: [None; 2],
        screens: vec![],
        preview: false,
        hook: null_mut(),
        event,
    };
    let mode = startup(arg("--background").is_some(), args.get(1).is_some_and(|a| a == "--update-start"));
    let result = app.run(mode, arg("--preview").is_some());
    if let Some(pending) = app.replacement.take() {
        app.dismiss();
        DestroyWindow(h);
        CloseHandle(event);
        CloseHandle(mutex);
        pending.restart().map_err(|e| e.to_string())?;
    }
    if com >= 0 {
        CoUninitialize();
    }
    result
}
type WindowProc = unsafe extern "system" fn(HWND, u32, usize, isize) -> isize;
fn main() {
    unsafe {
        if let Err(s) = start() {
            if !env::args_os()
                .any(|x| x == "--diagnose" || x == "--data-dir" || x == "--background")
            {
                MessageBoxW(
                    null_mut(),
                    w(&s).as_ptr(),
                    w("早睡锁未能启动").as_ptr(),
                    MB_ICONERROR,
                );
            }
            std::process::exit(1)
        }
    }
}
