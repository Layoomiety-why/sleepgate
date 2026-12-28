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
pub unsafe fn reminder_fields(h: HWND) {
    for (toggle, field) in [(41, 24), (42, 29)] {
        let show = current(h) == 2 && text(h, toggle) == "1";
        ShowWindow(GetDlgItem(h, field), if show { SW_SHOW } else { SW_HIDE });
    }
    InvalidateRect(h, null(), 0);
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
        if matches!(id, 24 | 29) {
            continue;
        }
        let show = id / 10 == p || id / 10 == 4 && p == 2;
        ShowWindow(b, if show { SW_SHOW } else { SW_HIDE });
    }
    for id in 1..=2 {
        EnableWindow(GetDlgItem(h, id), (id != p) as i32);
    }
    reminder_fields(h);
    label(h, 6, "");
    if visible {
        SendMessageW(h, WM_SETREDRAW, 1, 0);
    }
    RedrawWindow(h, null(), null_mut(), RDW_INVALIDATE | RDW_ALLCHILDREN);
}
pub(crate) fn schedule_labels(e: &Engine) -> (String, String) {
    let start = policy::clock(e.time("start"));
    let end = policy::clock(e.time("end"));
    let day = if end < start { "次日 " } else { "" };
    (start, format!("{day}{end} 结束"))
}
pub unsafe fn home(h: HWND, e: &Engine, t: NaiveDateTime, blocked: bool, locked: bool) {
    let end = e.next(t, "end");
    let released = !blocked && e.active(t, "start");
    let time = |k| policy::clock(e.time(k));
    let (start, finish) = schedule_labels(e);
    label(h, 10, "每日开始锁屏");
    label(h, 11, &start);
    label(h, 12, &finish);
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
    label(h, 18, &format!("每天 {}", time("cutoff")));
    let cut = format!("已锁定至 {}", end.format("%m月%d日 %H:%M"));
    let rule = if locked {
        cut.clone()
    } else {
        format!(
            "截止后至{} {}，不能修改计划、停用或退出。",
            if e.time("end") < e.time("cutoff") {
                "次日"
            } else {
                ""
            },
            time("end")
        )
    };
    label(h, 16, &rule);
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
    for i in [21, 22, 23, 24, 25, 29, 41, 42] {
        EnableWindow(GetDlgItem(h, i), (!locked) as i32);
    }
    if locked {
        EnableWindow(GetDlgItem(h, 26), 0);
        label(h, 27, &cut);
    } else if text(h, 27).starts_with("已锁定") {
        summary(h, &e.cfg)
    }
}
fn lead_minutes(input: &str) -> Option<u8> {
    if !input.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    input.parse::<u8>().ok().filter(|&m| m <= 120)
}
pub unsafe fn form(h: HWND, cfg: &Value) -> Result<Value> {
    let mut c = cfg.clone();
    for (id, k) in [(21, "start"), (22, "end"), (23, "cutoff")] {
        c[k] = json!(text(h, id))
    }
    for (toggle, field, enabled, minutes, name) in [
        (41, 24, "reminder_enabled", "reminder_minutes", "锁屏"),
        (
            42,
            29,
            "cutoff_reminder_enabled",
            "cutoff_reminder_minutes",
            "截止",
        ),
    ] {
        let on = text(h, toggle) == "1";
        c[enabled] = json!(on);
        if on {
            let value = lead_minutes(&text(h, field))
                .ok_or_else(|| format!("{name}提醒请输入 0 到 120 的整数"))?;
            c[minutes] = json!(value);
        }
    }
    c["enabled"] = json!(true);
    c["keyboard_guard"] = json!(true);
    c["autostart"] = json!(text(h, 25) == "1");
    policy::validate(&mut c, false)?;
    Ok(c)
}
pub unsafe fn summary(h: HWND, cfg: &Value) {
    label(
        h,
        43,
        if text(h, 22) < text(h, 21) {
            "结束时间（次日）"
        } else {
            "结束时间"
        },
    );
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
            label(h, 28, "");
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
pub unsafe fn setup(e: &Engine) -> Result<HWND> {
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
    if h.is_null() {
        return Err(error());
    }
    let add = |id, title: &str, x, y, a, b| {
        let static_text = matches!(id,6|10..=12|15..=18|27|28|43);
        let style = if static_text {
            13
        } else {
            BS_OWNERDRAW as u32 | WS_TABSTOP
        };
        let item = control(
            h,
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
    add(1, "首页", 248, 18, 86, 40)?;
    add(2, "设置", 344, 18, 86, 40)?;
    add(6, "", 450, 18, 345, 40)?;
    add(7, concat!("v", env!("CARGO_PKG_VERSION")), 820, 18, 112, 40)?;
    add(10, "", 120, 215, 310, 40)?;
    add(11, "", 116, 258, 330, 94)?;
    add(12, "", 120, 358, 320, 40)?;
    add(13, "停用计划", 80, 625, 132, 48)?;
    add(19, "预览锁屏", 624, 625, 132, 48)?;
    add(14, "设置计划", 772, 625, 148, 48)?;
    add(15, "", 772, 111, 148, 40)?;
    add(16, "", 112, 528, 760, 40)?;
    add(18, "", 590, 476, 296, 40)?;

    add(21, e.cfg["start"].as_str().unwrap(), 112, 251, 370, 52)?;
    add(43, "", 518, 207, 360, 38)?;
    add(22, e.cfg["end"].as_str().unwrap(), 518, 251, 370, 52)?;
    let switch =
        |id, key: &str, x, y| add(id, if e.cfg[key] == true { "1" } else { "0" }, x, y, 48, 26);
    let minutes = |id, key: &str, y| {
        let edit = control(
            h,
            id,
            "EDIT",
            &e.cfg[key].to_string(),
            WS_TABSTOP | WS_BORDER | ES_CENTER as u32,
            px(520),
            px(y),
            px(84),
            px(32),
            font(px(19), "Microsoft YaHei UI", 500),
        );
        if edit.is_null() {
            return Err(error());
        }
        SendMessageW(edit, EM_SETLIMITTEXT as _, 8, 0);
        Ok(())
    };
    switch(41, "reminder_enabled", 840, 342)?;
    minutes(24, "reminder_minutes", 339)?;
    add(23, e.cfg["cutoff"].as_str().unwrap(), 690, 426, 198, 46)?;
    add(27, "", 112, 477, 765, 38)?;
    switch(42, "cutoff_reminder_enabled", 840, 548)?;
    minutes(29, "cutoff_reminder_minutes", 545)?;
    switch(25, "autostart", 80, 636)?;
    add(28, "", 332, 629, 422, 40)?;
    add(26, "保存并启用", 772, 625, 148, 48)?;
    page(h, 1);
    summary(h, &e.cfg);
    let now = Local::now().naive_local();
    home(h, e, now, false, e.active(now, "cutoff"));
    Ok(h)
}

#[test]
fn schedule_fields() {
    for bad in ["", "121", "256", "-1", "0.5", "1e2", "+1", " 5"] {
        assert_eq!(lead_minutes(bad), None);
    }
    for m in 0..=120 {
        assert_eq!(lead_minutes(&m.to_string()), Some(m));
    }
}
