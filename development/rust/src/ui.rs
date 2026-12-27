use super::*;
pub unsafe fn font(height: i32, name: &str, weight: i32) -> HFONT {
    CreateFontW(
        -height,
        0,
        0,
        0,
        weight,
        0,
        0,
        0,
        1,
        0,
        0,
        5,
        0,
        w(name).as_ptr(),
    )
}
pub unsafe fn control(
    h: HWND,
    id: i32,
    class: &str,
    title: &str,
    style: u32,
    x: i32,
    y: i32,
    width: i32,
    height: i32,
    f: HFONT,
) -> HWND {
    let b = CreateWindowExW(
        0,
        w(class).as_ptr(),
        w(title).as_ptr(),
        WS_CHILD | WS_VISIBLE | style,
        x,
        y,
        width,
        height,
        h,
        id as _,
        module(),
        null(),
    );
    SendMessageW(b, WM_SETFONT, f as _, 1);
    b
}
pub unsafe fn label(h: HWND, id: i32, s: &str) {
    let b = GetDlgItem(h, id);
    if text(h, id) != s {
        SetWindowTextW(b, w(s).as_ptr());
        InvalidateRect(b, null(), 0);
    }
}
pub unsafe fn text(h: HWND, id: i32) -> String {
    let mut buf = [0u16; 256];
    let n = GetDlgItemTextW(h, id, buf.as_mut_ptr(), 256);
    String::from_utf16_lossy(&buf[..n as usize])
}

pub unsafe fn current(h: HWND) -> i32 {
    (1..=2)
        .find(|&i| IsWindowEnabled(GetDlgItem(h, i)) == 0)
        .unwrap_or(1)
}
pub unsafe fn selection(h: HWND) -> i32 {
    GetWindowLongPtrW(GetDlgItem(h, 24), GWLP_USERDATA) as i32
}
pub unsafe fn select(h: HWND, id: i32) {
    SetWindowLongPtrW(GetDlgItem(h, 24), GWLP_USERDATA, id as _);
    if id < 48 {
        label(h, 24, ["5", "10", "15", "30"][(id - 44) as usize]);
    }
    ShowWindow(
        GetDlgItem(h, 24),
        if id == 48 && current(h) == 2 {
            SW_SHOW
        } else {
            SW_HIDE
        },
    );
    for i in 44..=48 {
        InvalidateRect(GetDlgItem(h, i), null(), 0);
    }
    if id == 48 && IsWindowVisible(h) != 0 {
        SetFocus(GetDlgItem(h, 24));
        SendMessageW(GetDlgItem(h, 24), EM_SETSEL as _, 0, -1);
    }
}
pub unsafe fn page(h: HWND, p: i32) {
    let visible = IsWindowVisible(h) != 0;
    if visible {
        SendMessageW(h, WM_SETREDRAW, 0, 0);
    }
    for id in 10..50 {
        let b = GetDlgItem(h, id);
        if b.is_null() {
            continue;
        }
        let show = if id == 24 {
            p == 2 && selection(h) == 48
        } else {
            id / 10 == p || id / 10 == 4 && p == 2
        };
        ShowWindow(b, if show { SW_SHOW } else { SW_HIDE });
    }
    for id in 1..=2 {
        EnableWindow(GetDlgItem(h, id), (id != p) as i32);
    }
    label(h, 6, "");
    if visible {
        SendMessageW(h, WM_SETREDRAW, 1, 0);
    }
    RedrawWindow(h, null(), null_mut(), RDW_INVALIDATE | RDW_ALLCHILDREN);
}
fn duration(m: i64) -> String {
    match (m / 60, m % 60) {
        (0, m) => format!("{m} 分钟"),
        (h, 0) => format!("{h} 小时"),
        (h, m) => format!("{h} 小时 {m} 分钟"),
    }
}
pub unsafe fn home(h: HWND, e: &Engine, t: NaiveDateTime, blocked: bool, locked: bool) {
    let next = e.next(t, "start");
    let end = e.next(t, "end");
    let target = if blocked { end } else { next };
    let seconds = ((target - t).num_milliseconds() + 999) / 1000;
    let a = e.time("start");
    let b = e.time("end");
    let released = !blocked && e.active(t, "start");
    let time = |k| policy::clock(e.time(k));
    let rem = a - e.cfg["reminder_minutes"].as_i64().unwrap();
    let value = if !e.enabled() {
        duration((b - a).rem_euclid(1440))
    } else if seconds < 60 {
        format!("{seconds} 秒")
    } else {
        duration(seconds / 60)
    };
    let desc = format!(
        "{} {} {}",
        if target.date() == t.date() {
            "今天"
        } else {
            "明天"
        },
        target.format("%H:%M"),
        if blocked {
            "结束"
        } else if released {
            "恢复锁屏"
        } else {
            "开始"
        }
    );
    label(
        h,
        10,
        if !e.enabled() {
            "每天计划锁屏"
        } else if blocked {
            "距离本次结束还有"
        } else {
            "距离下次锁屏还有"
        },
    );
    label(h, 11, &value);
    label(
        h,
        12,
        if e.enabled() {
            &desc
        } else {
            "启用后每天执行"
        },
    );
    label(
        h,
        15,
        if !e.enabled() {
            "•  尚未启用"
        } else if blocked {
            "•  正在限制"
        } else if released {
            "•  本次已放行"
        } else {
            "•  计划已启用"
        },
    );
    label(
        h,
        16,
        &format!(
            "{}    —    {}{}",
            time("start"),
            if b < a { "次日 " } else { "" },
            time("end")
        ),
    );
    label(
        h,
        17,
        &format!(
            "{}{}",
            if rem < 0 { "前一天 " } else { "" },
            policy::clock(rem)
        ),
    );
    let cut = if locked {
        format!("已锁定至 {}", end.format("%m月%d日 %H:%M"))
    } else {
        format!("每天 {}", time("cutoff"))
    };
    label(h, 18, &cut);
    label(
        h,
        14,
        if e.enabled() {
            "调整计划"
        } else {
            "设置计划"
        },
    );
    EnableWindow(GetDlgItem(h, 13), (e.enabled() && !locked) as i32);
    for i in [21, 22, 23, 24, 25, 44, 45, 46, 47, 48] {
        EnableWindow(GetDlgItem(h, i), (!locked) as i32);
    }
    if locked {
        EnableWindow(GetDlgItem(h, 26), 0);
        label(h, 27, &cut);
    } else if text(h, 27).starts_with("已锁定") {
        summary(h, &e.cfg)
    }
}
pub unsafe fn form(h: HWND, cfg: &Value) -> Result<Value> {
    let mut c = cfg.clone();
    for (id, k) in [(21, "start"), (22, "end"), (23, "cutoff")] {
        c[k] = json!(text(h, id))
    }
    let m = text(h, 24);
    if !m.bytes().all(|b| b.is_ascii_digit()) {
        return Err("提前提醒请输入 1 到 120 分钟".into());
    }
    c["reminder_minutes"] = json!(m
        .parse::<u64>()
        .map_err(|_| "提前提醒请输入 1 到 120 分钟")?);
    c["enabled"] = json!(true);
    c["keyboard_guard"] = json!(true);
    c["autostart"] = json!(text(h, 25) == "1");
    policy::validate(&mut c, false)?;
    Ok(c)
}
pub unsafe fn summary(h: HWND, cfg: &Value) {
    let a = text(h, 21);
    let b = text(h, 22);
    let d = text(h, 23);
    label(
        h,
        27,
        &format!(
            "每天 {d} 至{} {b}，不能修改计划、停用或退出。",
            if b < d { "次日" } else { "" }
        ),
    );
    match form(h, cfg) {
        Ok(c) => {
            label(
                h,
                28,
                &format!(
                    "每天锁屏 {}",
                    duration(
                        (policy::minutes(&b).unwrap() - policy::minutes(&a).unwrap())
                            .rem_euclid(1440)
                    )
                ),
            );
            label(
                h,
                26,
                if cfg == &c {
                    "已保存"
                } else if cfg["enabled"] == true {
                    "保存修改"
                } else {
                    "保存并启用"
                },
            );
            EnableWindow(GetDlgItem(h, 26), (&c != cfg) as i32);
        }
        Err(msg) => {
            label(h, 28, &msg);
            EnableWindow(GetDlgItem(h, 26), 0);
        }
    }
}
const GUIDE: &str = "后台运行\n关闭主窗口后，早睡锁仍在托盘运行。\n\n锁屏期间\n只遮挡桌面，下载和计算会继续。\n\n临时解锁\n本次时段内不再锁屏，重启后仍有效。下一次计划自动恢复。\n\n修改计划\n截止后至本次计划结束前，不能修改计划、停用或退出。";

pub unsafe fn about_page(popup: HWND, id: i32) {
    let details = id != 73;
    for i in 70..=75 {
        ShowWindow(
            GetDlgItem(popup, i),
            if matches!(i, 73 | 74) == details {
                SW_SHOW
            } else {
                SW_HIDE
            },
        );
    }
    let title = match id {
        71 => "使用说明",
        72 => "开源许可",
        _ => "关于 SleepGate",
    };
    SetWindowTextW(popup, w(title).as_ptr());
    if details {
        let body = if id == 71 {
            GUIDE.replace('\n', "\r\n")
        } else {
            include_str!("../LICENSE")
                .split("\n\n")
                .map(|paragraph| paragraph.lines().collect::<Vec<_>>().join(" "))
                .collect::<Vec<_>>()
                .join("\r\n\r\n")
        };
        SetWindowTextW(GetDlgItem(popup, 74), w(&body).as_ptr());
    }
    SetFocus(GetDlgItem(popup, if details { 73 } else { 71 }));
}

pub unsafe fn about(h: HWND) -> Result<HWND> {
    let mut r = zeroed();
    GetWindowRect(h, &mut r);
    let px = |x: i32| x * (r.right - r.left) / 1024;
    let popup = window(
        "SleepGateNative",
        "关于 SleepGate",
        WS_CAPTION | WS_SYSMENU | WS_CLIPCHILDREN,
        WS_EX_DLGMODALFRAME,
        (r.left + r.right - px(390)) / 2,
        (r.top + r.bottom - px(480)) / 2,
        px(390),
        px(480),
    );
    if popup.is_null() {
        return Err(error());
    }
    SetWindowLongPtrW(popup, GWLP_HWNDPARENT, h as _);
    SetWindowLongPtrW(popup, GWLP_USERDATA, 7);
    // Share the main window's edit font throughout the popup lifetime.
    let face = SendMessageW(GetDlgItem(h, 24), WM_GETFONT, 0, 0) as HFONT;
    for (id, title, x, y, width, height) in [
        (70, "SleepGate", 0, 0, 376, 230),
        (75, "完全离线 · 数据仅保存在本机", 0, 344, 376, 40),
        (71, "使用说明", 30, 239, 316, 46),
        (72, "开源许可", 30, 286, 316, 46),
        (73, "‹  返回", 24, 353, 96, 40),
        (74, "", 24, 18, 330, 326),
    ] {
        let (class, style) = match id {
            70 | 75 => ("STATIC", 13),
            74 => (
                "EDIT",
                WS_VSCROLL | WS_TABSTOP | (ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL) as u32,
            ),
            _ => ("BUTTON", BS_OWNERDRAW as u32 | WS_TABSTOP),
        };
        let item = control(
            popup,
            id,
            class,
            title,
            style,
            px(x),
            px(y),
            px(width),
            px(height),
            face,
        );
        if item.is_null() {
            let message = error();
            DestroyWindow(popup);
            return Err(message);
        }
    }
    EnableWindow(h, 0);
    about_page(popup, 73);
    ShowWindow(popup, SW_SHOW);
    SetFocus(GetDlgItem(popup, 71));
    Ok(popup)
}

pub unsafe fn picker(h: HWND, id: i32) -> Result<HWND> {
    let mut r = zeroed();
    GetWindowRect(h, &mut r);
    let scale = |x: i32| x * (r.right - r.left) / 1024;
    let popup = window(
        "SleepGateNative",
        ["每天开始", "结束时间", "修改截止"][(id - 21) as usize],
        WS_CAPTION | WS_SYSMENU,
        WS_EX_DLGMODALFRAME,
        r.left + scale(321),
        r.top + scale(220),
        scale(380),
        scale(330),
    );
    if popup.is_null() {
        return Err(error());
    }
    SetWindowLongPtrW(popup, GWLP_HWNDPARENT, h as _);
    SetWindowLongPtrW(popup, GWLP_USERDATA, id as _);
    let s = text(h, id);
    for (i, x, y, title) in [
        (61, 45, 20, "＋ 小时"),
        (62, 197, 20, "＋ 分钟"),
        (63, 45, 151, "－ 小时"),
        (64, 197, 151, "－ 分钟"),
        (65, 45, 82, &s[..2]),
        (66, 197, 82, &s[3..]),
        (68, 45, 215, "取消"),
        (69, 197, 215, "确定"),
    ] {
        control(
            popup,
            i,
            "BUTTON",
            title,
            BS_OWNERDRAW as u32 | WS_TABSTOP,
            scale(x),
            scale(y),
            scale(125),
            scale(46),
            null_mut(),
        );
    }
    EnableWindow(h, 0);
    ShowWindow(popup, SW_SHOW);
    SetFocus(GetDlgItem(popup, 69));
    Ok(popup)
}
pub unsafe fn setup(e: &Engine) -> Result<(HWND, HWND)> {
    let mut area: RECT = zeroed();
    SystemParametersInfoW(SPI_GETWORKAREA, 0, (&mut area as *mut RECT).cast(), 0);
    let dpi = GetDpiForSystem();
    let scale = (dpi as f64 / 96.)
        .min((area.bottom - area.top - 50 * dpi as i32 / 96) as f64 / 730.)
        .min((area.right - area.left - 32) as f64 / 1000.);
    let px = |v: i32| (v as f64 * scale).round() as i32;
    let style = WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_CLIPCHILDREN;
    let mut r = RECT {
        left: 0,
        top: 0,
        right: px(1000),
        bottom: px(730),
    };
    AdjustWindowRectExForDpi(&mut r, style, 0, WS_EX_APPWINDOW, dpi);
    let h = window(
        "SleepGateNative",
        "早睡锁 SleepGate",
        style,
        WS_EX_APPWINDOW,
        (area.left + area.right - r.right + r.left) / 2,
        (area.bottom + area.top - r.bottom + r.top) / 2,
        r.right - r.left,
        r.bottom - r.top,
    );
    let warn = window(
        "SleepGateNative",
        "睡前提醒",
        WS_CAPTION | WS_SYSMENU,
        WS_EX_TOPMOST,
        (area.right - px(440)) / 2,
        (area.bottom - px(200)) / 2,
        px(440),
        px(210),
    );
    if h.is_null() || warn.is_null() {
        return Err(error());
    }
    let add = |id, title: &str, x, y, a, b| {
        let static_text = matches!(id,6|10..=12|15..=18|27|28|91);
        let style = if static_text {
            13
        } else {
            BS_OWNERDRAW as u32 | WS_TABSTOP
        };
        let item = control(
            if id > 90 { warn } else { h },
            id,
            if static_text { "STATIC" } else { "BUTTON" },
            title,
            style,
            px(x),
            px(y),
            px(a),
            px(b),
            null_mut(),
        );
        if item.is_null() {
            return Err(error());
        }
        Ok(())
    };
    for (i, title) in ["首页", "设置"].iter().enumerate() {
        add(1 + i as i32, title, 285 + 68 * i as i32, 26, 66, 35)?
    }
    add(6, "", 501, 24, 466, 36)?;
    add(10, "", 355, 188, 260, 32)?;
    add(11, "", 354, 226, 310, 64)?;
    add(12, "", 355, 292, 265, 32)?;
    add(13, "停用计划", 818, 625, 114, 40)?;
    add(14, "设置计划", 325, 625, 119, 40)?;
    add(15, "", 811, 108, 121, 34)?;
    for i in 0..3 {
        add(16 + i, "", 490, 371 + 63 * i, 439, 44)?
    }
    for (i, k) in ["start", "end", "cutoff"].iter().enumerate() {
        add(
            21 + i as i32,
            e.cfg[k].as_str().unwrap(),
            325 + 206 * i as i32,
            201,
            193,
            52,
        )?;
    }
    add(27, "", 327, 267, 605, 35)?;
    add(28, "", 327, 627, 450, 36)?;
    add(26, "保存并启用", 810, 625, 122, 40)?;
    for (i, title) in ["5 分钟", "10 分钟", "15 分钟", "30 分钟", "自定义"]
        .iter()
        .enumerate()
    {
        add(44 + i as i32, title, 332 + 119 * i as i32, 387, 113, 40)?
    }
    let edit = control(
        h,
        24,
        "EDIT",
        &e.cfg["reminder_minutes"].to_string(),
        WS_TABSTOP | WS_BORDER | ES_CENTER as u32,
        px(810),
        px(441),
        px(112),
        px(29),
        font(px(17), "Microsoft YaHei UI", 500),
    );
    SendMessageW(edit, EM_SETLIMITTEXT as _, 8, 0);
    add(
        25,
        if e.cfg["autostart"] == true { "1" } else { "0" },
        889,
        470,
        42,
        24,
    )?;
    add(19, "预览锁屏", 456, 625, 108, 40)?;
    add(7, concat!("v", env!("CARGO_PKG_VERSION")), 26, 677, 114, 40)?;
    add(91, "", 24, 22, 380, 48)?;
    add(92, "知道了", 135, 90, 154, 40)?;
    page(h, 1);
    select(
        h,
        match e.cfg["reminder_minutes"].as_i64() {
            Some(5) => 44,
            Some(10) => 45,
            Some(15) => 46,
            Some(30) => 47,
            _ => 48,
        },
    );
    summary(h, &e.cfg);
    Ok((h, warn))
}
