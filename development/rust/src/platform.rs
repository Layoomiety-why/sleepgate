use super::*;
use sha2::{Digest, Sha256};
use windows_sys::Win32::System::Registry::*;

pub const APP_ID: &str = "SleepGate.Desktop";

// windows-sys exposes SHGetPropertyStoreForWindow but not IPropertyStore's methods.
// A window store applies SetValue immediately. VT_EMPTY removes the property on exit.
pub unsafe fn window_app_id(h: HWND, id: Option<&str>) {
    use std::ffi::c_void;
    use windows_sys::core::GUID;
    use windows_sys::Win32::System::{Com::StructuredStorage::PROPVARIANT, Variant::VT_LPWSTR};
    use windows_sys::Win32::UI::Shell::PropertiesSystem::{SHGetPropertyStoreForWindow, PROPERTYKEY};
    #[repr(C)]
    struct PropertyStoreVtbl {
        query_interface: usize,
        add_ref: usize,
        release: unsafe extern "system" fn(*mut c_void) -> u32,
        get_count: usize,
        get_at: usize,
        get_value: usize,
        set_value: unsafe extern "system" fn(*mut c_void, *const PROPERTYKEY, *const PROPVARIANT) -> i32,
    }
    let iid = GUID::from_u128(0x886d8eeb_8cf2_4446_8d02_cdba1dbdcf99);
    let key = PROPERTYKEY {
        fmtid: GUID::from_u128(0x9f4c2855_9f79_4b39_a8d0_e1d42de1d5f3),
        pid: 5, // PKEY_AppUserModel_ID
    };
    let mut store = null_mut();
    if SHGetPropertyStoreForWindow(h, &iid, &mut store) < 0 || store.is_null() {
        return; // The process AppUserModelID still applies.
    }
    let methods = &**store.cast::<*const PropertyStoreVtbl>();
    let mut value: PROPVARIANT = zeroed();
    let mut text = id.map(w);
    if let Some(s) = &mut text {
        value.Anonymous.Anonymous.vt = VT_LPWSTR;
        value.Anonymous.Anonymous.Anonymous.pwszVal = s.as_mut_ptr();
    }
    (methods.set_value)(store, &key, &value);
    (methods.release)(store);
}

pub unsafe fn singleton(dir: &std::path::Path) -> Result<HANDLE> {
    let hash = format!("{:x}", Sha256::digest(dir.to_string_lossy().as_bytes()));
    let name = format!("Local\\SleepGate-{}", &hash[..20]);
    let mutex = CreateMutexW(null(), 0, w(&name).as_ptr());
    let existing = GetLastError() == ERROR_ALREADY_EXISTS;
    if mutex.is_null() {
        return Err(error());
    }
    let event = CreateEventW(null(), 0, 0, w(&(name + "-show")).as_ptr());
    if event.is_null() {
        return Err(error());
    }
    if existing {
        if SetEvent(event) == 0 {
            return Err(error());
        }
        std::process::exit(0)
    }
    // Both kernel handles live for the entire process.
    Ok(event)
}
pub unsafe fn save_settings(e: &mut Engine, c: Value, sandbox: bool) -> Result<()> {
    let now = Local::now().naive_local();
    e.check_changes(&c,now)?;
    if sandbox || c["autostart"] == e.cfg["autostart"] {
        return e.save(c, now);
    }
    let mut key = null_mut();
    let name = w("SleepGate");
    let status = RegOpenKeyExW(
        HKEY_CURRENT_USER,
        w(r"Software\Microsoft\Windows\CurrentVersion\Run").as_ptr(),
        0,
        KEY_QUERY_VALUE | KEY_SET_VALUE,
        &mut key,
    );
    if status != 0 {
        return Err(std::io::Error::from_raw_os_error(status as i32).to_string());
    }
    let result = (|| {
        let mut kind = 0;
        let mut old = vec![0u8; 65536];
        let mut size = old.len() as u32;
        let query = RegQueryValueExW(
            key,
            name.as_ptr(),
            null_mut(),
            &mut kind,
            old.as_mut_ptr(),
            &mut size,
        );
        if query != 0 && query != ERROR_FILE_NOT_FOUND {
            return Err("无法读取登录启动项".into());
        }
        let set = |data: Option<(*const u8, u32, u32)>| {
            if let Some((bytes, len, ty)) = data {
                RegSetValueExW(key, name.as_ptr(), 0, ty, bytes, len) == 0
            } else {
                matches!(
                    RegDeleteValueW(key, name.as_ptr()),
                    0 | ERROR_FILE_NOT_FOUND
                )
            }
        };
        let cmd = w(&format!(
            "\"{}\" --background",
            std::env::current_exe()
                .map_err(|e| e.to_string())?
                .display()
        ));
        if !set((c["autostart"] == true).then_some((
            cmd.as_ptr().cast(),
            cmd.len() as u32 * 2,
            REG_SZ,
        ))) {
            return Err("无法设置登录启动项".into());
        }
        if let Err(msg) = e.save(c, Local::now().naive_local()) {
            if !set((query == 0).then_some((old.as_ptr(), size, kind))) {
                return Err(format!("{msg}，登录启动项回滚失败"));
            }
            return Err(msg);
        }
        Ok(())
    })();
    RegCloseKey(key);
    result
}
pub unsafe fn tray(h: HWND, action: u32) -> bool {
    let mut n: NOTIFYICONDATAW = zeroed();
    n.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
    n.hWnd = h;
    n.uID = 1;
    n.uFlags = NIF_ICON | NIF_MESSAGE | NIF_TIP;
    n.hIcon = icon();
    n.uCallbackMessage = TRAY;
    let tip = w("早睡锁 SleepGate");
    n.szTip[..tip.len()].copy_from_slice(&tip);
    Shell_NotifyIconW(action, &n) != 0
}
fn notification(h: HWND, cutoff: bool, target: NaiveDateTime, now: NaiveDateTime) -> NOTIFYICONDATAW {
    let mut n: NOTIFYICONDATAW = unsafe { zeroed() };
    n.cbSize = size_of::<NOTIFYICONDATAW>() as u32;
    n.hWnd = h;
    n.uID = 1;
    n.uFlags = NIF_INFO;
    n.dwInfoFlags = NIIF_INFO | NIIF_RESPECT_QUIET_TIME;
    let title = w(if cutoff {
        "SleepGate · 修改截止提醒"
    } else {
        "SleepGate · 锁屏提醒"
    });
    let time = target.format("%H:%M");
    let message = w(&match (cutoff, now >= target) {
        (true, true) => format!("{time} 已截止修改，本次结束后可调整计划。"),
        (true, false) => format!("{time} 后将无法修改计划、停用或退出。"),
        (false, true) => format!("{time} 已到锁屏时间。"),
        (false, false) => format!("{time} 将开始锁屏，请及时保存工作。"),
    });
    n.szInfoTitle[..title.len()].copy_from_slice(&title);
    n.szInfo[..message.len()].copy_from_slice(&message);
    n
}
pub unsafe fn notify(h: HWND, cutoff: bool, target: NaiveDateTime, now: NaiveDateTime) -> bool {
    Shell_NotifyIconW(NIM_MODIFY, &notification(h, cutoff, target, now)) != 0
}

#[test]
fn notification_payloads() {
    let t = "2026-10-01T00:25:00".parse::<NaiveDateTime>().unwrap();
    for cutoff in [false, true] {
        for ahead in [false, true] {
            let now = if ahead { t - chrono::Duration::minutes(35) } else { t };
            let n = notification(null_mut(), cutoff, t, now);
            let title = String::from_utf16_lossy(&n.szInfoTitle);
            let message = String::from_utf16_lossy(&n.szInfo);
            assert!(title.contains(if cutoff { "修改截止" } else { "锁屏" }));
            assert!(message.contains("00:25"));
            assert_eq!(message.contains("已"), !ahead);
            assert_eq!(n.uFlags, NIF_INFO);
            assert_eq!(n.uID, 1);
        }
    }
}
pub unsafe fn menu(h: HWND) {
    let m = CreatePopupMenu();
    let mut p = zeroed();
    GetCursorPos(&mut p);
    AppendMenuW(m, MF_STRING, 2, w("打开设置").as_ptr());
    AppendMenuW(m, MF_STRING, 9, w("退出并停用定时限制").as_ptr());
    SetForegroundWindow(h);
    TrackPopupMenu(m, TPM_RIGHTBUTTON, p.x, p.y, 0, h, null());
    DestroyMenu(m);
}
pub unsafe extern "system" fn guard(code: i32, msg: usize, data: isize) -> isize {
    if code >= 0 {
        let k = &*(data as *const KBDLLHOOKSTRUCT);
        if matches!(k.vkCode, 0x5b | 0x5c)
            || (k.flags & 0x20 != 0 && matches!(k.vkCode, 9 | 27 | 115))
            || (k.vkCode == 27 && GetAsyncKeyState(17) < 0)
        {
            return 1;
        }
    }
    CallNextHookEx(null_mut(), code, msg, data)
}
pub unsafe fn monitors() -> Vec<RECT> {
    unsafe extern "system" fn collect(_: HMONITOR, _: HDC, r: *mut RECT, l: isize) -> i32 {
        (*(l as *mut Vec<RECT>)).push(*r);
        1
    }
    let mut screens: Vec<RECT> = vec![];
    EnumDisplayMonitors(
        null_mut(),
        null(),
        Some(collect),
        &mut screens as *mut _ as isize,
    );
    screens
}
