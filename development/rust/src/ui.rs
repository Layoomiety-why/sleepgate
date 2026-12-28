use super::*;
pub fn version_label() -> String {
    let v = env!("CARGO_PKG_VERSION");
    format!("v{}", v.strip_suffix(".0").unwrap_or(v))
}
pub fn parse_time(s: &str) -> Result<String> {
    let ascii = s.as_bytes();
    let formatted = if matches!(ascii.len(), 3 | 4) && ascii.iter().all(u8::is_ascii_digit) {
        let (h, m) = s.split_at(s.len() - 2);
        format!("{h:0>2}:{m}")
    } else {
        s.to_owned()
    };
    policy::minutes(&formatted).map(policy::clock)
}
pub const TIME_FIELDS: [(i32, &str, i32, i32); 3] = [
    (21, "start", 316, 230),
    (22, "end", 640, 230),
    (23, "cutoff", 640, 422),
];
pub const TIME_WIDTH: i32 = 300;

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
}
pub unsafe fn refresh_reminder(h: HWND, id: i32) {
    let (field, y) = if id == 41 { (24, 323) } else { (29, 552) };
    ShowWindow(
        GetDlgItem(h, field),
        if current(h) == 2 && text(h, id) == "1" {
            SW_SHOWNA
        } else {
            SW_HIDE
        },
    );
    let mut r = zeroed();
    GetClientRect(h, &mut r);
    let region = RECT {
        left: 580 * r.right / 1000,
        right: 880 * r.right / 1000,
        top: (y - 21) * r.bottom / 730,
        bottom: (y + 21) * r.bottom / 730,
    };
    InvalidateRect(h, &region, 0);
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
    let released = e.released(t);
    let time = |k| policy::clock(e.time(k));
    let (start, finish) = schedule_labels(e);
    let hits = e.recent(t);
    let rows = policy::rows(hits);
    label(h, 10, "每天锁屏");
    label(h, 11, &start);
    label(h, 12, finish.trim_end_matches(" 结束"));
    let desc = if !e.enabled() {
        "计划已停用。".to_string()
    } else if released {
        "本次时段已放行。".into()
    } else if rows == 0 {
        format!(
            "今晚无法提前解锁，{}自动结束。",
            finish.trim_end_matches(" 结束")
        )
    } else {
        format!("今晚需输入 {rows} 行口令，共 {} 位。", rows * 64)
    };
    label(h, 17, &format!("前 7 天解锁 {hits} 次，{desc}"));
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
    let cut = format!(
        "锁屏时间及修改截止时间已锁定至 {}",
        end.format("%m月%d日 %H:%M")
    );
    let rule = if locked {
        cut.clone()
    } else {
        format!(
            "截止后至{} {}，不能调整时间、停用或退出。",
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
    EnableWindow(GetDlgItem(h, 14), (!locked) as i32);
    let changed = (IsWindowEnabled(GetDlgItem(h, 21)) != 0) == locked;
    if changed {
        if locked && dirty(h, &e.cfg) {
            label(h, 6, "已到修改截止时间，未保存的计划修改已取消。");
        }
        for (id, k, _, _) in TIME_FIELDS {
            if locked {
                // A time draft from before cutoff must not leak into a preference save.
                label(h, id, e.cfg[k].as_str().unwrap());
            }
            EnableWindow(GetDlgItem(h, id), (!locked) as i32);
            EnableWindow(GetDlgItem(h, id + 23), (!locked) as i32);
        }
        summary(h, e);
    }
    if locked {
        label(h, 27, &cut);
    }
}
pub fn lead_minutes(input: &str) -> Option<u8> {
    if !input.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    input.parse::<u8>().ok().filter(|&m| (1..=120).contains(&m))
}
pub unsafe fn dirty(h: HWND, cfg: &Value) -> bool {
    TIME_FIELDS
        .iter()
        .any(|&(id, k, _, _)| parse_time(&text(h, id)).ok().as_deref() != cfg[k].as_str())
}
pub unsafe fn reset_times(h: HWND, e: &Engine) {
    for (id, k, _, _) in TIME_FIELDS {
        label(h, id, e.cfg[k].as_str().unwrap());
    }
    summary(h, e)
}
pub unsafe fn form(h: HWND, e: &Engine, now: NaiveDateTime) -> Result<Value> {
    let mut c = e.cfg.clone();
    for (id, k, _, _) in TIME_FIELDS {
        c[k] = json!(parse_time(&text(h, id))?);
    }
    e.validate_plan(&c, now)?;
    c["enabled"] = json!(true);
    c["keyboard_guard"] = json!(true);
    Ok(c)
}
pub unsafe fn summary(h: HWND, e: &Engine) {
    let now = Local::now().naive_local();
    let locked = e.locked(now);
    label(h, 43, "结束时间（次日）");
    label(
        h,
        26,
        if e.enabled() {
            "保存计划"
        } else {
            "启用计划"
        },
    );
    if !locked {
        label(
            h,
            27,
            if e.edit_day(now) > now.date() {
                "本次已放行，修改将从明天的计划开始生效。"
            } else {
                "截止后不可调整计划、停用或退出，成功解锁后可提前调整。"
            },
        );
    }
    let changed = dirty(h, &e.cfg);
    let error = if !locked && (changed || !e.enabled()) {
        form(h, e, now).err()
    } else {
        None
    };
    let ready = !locked && (changed || !e.enabled()) && error.is_none();
    if (IsWindowEnabled(GetDlgItem(h, 26)) != 0) != ready {
        EnableWindow(GetDlgItem(h, 26), ready as i32);
    }
    if changed || text(h, 28) != "计划已保存" {
        let editing = TIME_FIELDS
            .iter()
            .any(|&(id, _, _, _)| GetFocus() == GetDlgItem(h, id));
        label(
            h,
            28,
            if editing {
                ""
            } else {
                error.as_deref().unwrap_or("")
            },
        );
    }
}
pub fn picker_range(
    e: &Engine,
    now: NaiveDateTime,
    id: i32,
    start: i64,
    end: i64,
    cut: i64,
) -> (i64, i64) {
    let future = (now - e.edit_day(now).and_hms_opt(0, 0, 0).unwrap())
        .num_seconds()
        .div_euclid(60)
        + 1;
    match id {
        21 => (future.max(cut + 1).max(end + 1), 1439),
        22 => (0, cut.min(start) - 1),
        _ => (future.max(end + 1), start - 1),
    }
}
pub unsafe fn picker_limits(h: HWND, p: HWND, e: &Engine) {
    let get = |id, k| {
        parse_time(&text(h, id))
            .and_then(|s| policy::minutes(&s))
            .unwrap_or_else(|_| e.time(k))
    };
    let (lo, hi) = picker_range(
        e,
        Local::now().naive_local(),
        GetWindowLongPtrW(p, GWLP_USERDATA) as i32,
        get(21, "start"),
        get(22, "end"),
        get(23, "cutoff"),
    );
    let hour = text(p, 65).parse::<i64>().unwrap_or(0) * 60;
    let value = hour + text(p, 66).parse::<i64>().unwrap_or(0);
    for i in (110..=145).chain([69]) {
        let enabled = match i {
            69 => (lo..=hi).contains(&value),
            110..=133 => {
                let a = (i - 110) as i64 * 60;
                a <= hi && a + 59 >= lo && lo <= hi
            }
            _ => (lo..=hi).contains(&(hour + (i - 134) as i64 * 5)),
        };
        let b = GetDlgItem(p, i);
        if (IsWindowEnabled(b) != 0) != enabled {
            EnableWindow(b, enabled as i32);
        }
    }
}
pub unsafe fn picker(h: HWND, id: i32, fallback: &str) -> Result<HWND> {
    let mut r = zeroed();
    GetClientRect(h, &mut r);
    let px = |x: i32| x * r.right / 1000;
    let mut origin = POINT { x: 0, y: 0 };
    ClientToScreen(h, &mut origin);
    let x = if id == 21 { 316 } else { 610 };
    let y = if id == 23 { 82 } else { 289 };
    let popup = window(
        "SleepGateNative",
        ["开始时间", "结束时间", "修改截止"][(id - 21) as usize],
        WS_POPUP | WS_BORDER | WS_CLIPCHILDREN,
        WS_EX_TOOLWINDOW,
        origin.x + px(x),
        origin.y + px(y),
        px(330) + 2,
        px(330) + 2,
    );
    if popup.is_null() {
        return Err(error());
    }
    SetWindowLongPtrW(popup, GWLP_HWNDPARENT, h as _);
    SetWindowLongPtrW(popup, GWLP_USERDATA, id as _);
    let s = parse_time(&text(h, id)).unwrap_or_else(|_| fallback.to_owned());
    let add = |i, title: &str, x, y, w, b| {
        let label = matches!(i, 65..=67 | 70 | 71);
        control(
            popup,
            i,
            if label { "STATIC" } else { "BUTTON" },
            title,
            if label {
                13
            } else {
                BS_OWNERDRAW as u32 | WS_TABSTOP
            },
            px(x),
            px(y),
            px(w),
            px(b),
            null_mut(),
        )
    };
    add(67, "小时", 12, 6, 100, 30);
    add(65, &s[..2], 219, 5, 42, 32);
    add(71, ":", 261, 5, 10, 32);
    add(66, &s[3..], 271, 5, 42, 32);
    add(70, "分钟", 12, 172, 100, 29);
    for idx in 0..36 {
        let value = if idx < 24 { idx } else { (idx - 24) * 5 };
        let top = if idx < 24 {
            38 + idx / 6 * 34
        } else {
            202 + (idx - 24) / 6 * 34
        };
        add(
            110 + idx,
            &format!("{value:02}"),
            12 + idx % 6 * 52,
            top,
            46,
            30,
        );
    }
    add(64, "−", 12, 280, 38, 36);
    add(62, "＋", 56, 280, 38, 36);
    add(68, "取消", 147, 280, 73, 36);
    add(69, "完成", 228, 280, 88, 36);
    ShowWindow(popup, SW_SHOW);
    SetFocus(GetDlgItem(popup, 69));
    Ok(popup)
}
pub fn adjust_time(s: &str, delta: i64) -> Result<String> {
    Ok(policy::clock(policy::minutes(&parse_time(s)?)? + delta))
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
        let static_text = matches!(id,6|10..=12|15..=18|27|28|43|47|48);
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
    add(1, "首页", 284, 20, 70, 38)?;
    add(2, "设置", 360, 20, 70, 38)?;
    add(6, "", 452, 19, 520, 40)?;
    add(7, &version_label(), 27, 676, 120, 40)?;
    add(10, "", 354, 192, 225, 40)?;
    add(11, "", 352, 241, 146, 68)?;
    add(12, "", 540, 241, 238, 68)?;
    add(13, "停用计划", 803, 622, 129, 48)?;
    add(19, "预览锁屏", 473, 622, 126, 48)?;
    add(14, "调整计划", 324, 622, 132, 48)?;
    add(15, "", 792, 102, 140, 40)?;
    add(16, "", 324, 505, 608, 40)?;
    add(17, "", 324, 398, 608, 37)?;
    add(18, "", 661, 457, 271, 42)?;
    add(43, "", 640, 191, 290, 35)?;
    for (id, k, x, y) in TIME_FIELDS {
        let edit = control(
            h,
            id,
            "EDIT",
            e.cfg[k].as_str().unwrap(),
            WS_TABSTOP | ES_AUTOHSCROLL as u32,
            px(x + 16),
            px(y + 9),
            px(TIME_WIDTH - 79),
            px(34),
            font(px(26), "Segoe UI", 650),
        );
        if edit.is_null() {
            return Err(error());
        }
        SendMessageW(edit, EM_SETLIMITTEXT as _, 12, 0);
        add(id + 23, "", x + TIME_WIDTH - 48, y + 6, 40, 40)?;
    }
    let switch =
        |id, key: &str, x, y| add(id, if e.cfg[key] == true { "1" } else { "0" }, x, y, 48, 26);
    let minutes = |id, key: &str, center| {
        let face = font(px(19), "Segoe UI", 500);
        let dc = GetDC(h);
        let old = SelectObject(dc, face);
        let mut metric: TEXTMETRICW = zeroed();
        GetTextMetricsW(dc, &mut metric);
        SelectObject(dc, old);
        ReleaseDC(h, dc);
        let height = metric.tmHeight.max(px(19));
        let edit = control(
            h,
            id,
            "EDIT",
            &e.cfg[key].to_string(),
            WS_TABSTOP | ES_CENTER as u32,
            px(675),
            px(center) - height / 2,
            px(72),
            height,
            face,
        );
        if edit.is_null() {
            return Err(error());
        }
        SendMessageW(edit, EM_SETLIMITTEXT as _, 8, 0);
        Ok(())
    };
    switch(41, "reminder_enabled", 892, 310)?;
    minutes(24, "reminder_minutes", 323)?;
    add(47, "", 611, 343, 200, 31)?;
    add(27, "", 316, 484, 624, 38)?;
    switch(42, "cutoff_reminder_enabled", 892, 539)?;
    minutes(29, "cutoff_reminder_minutes", 552)?;
    add(48, "", 611, 572, 200, 31)?;
    switch(25, "autostart", 290, 647)?;
    add(28, "", 501, 641, 318, 38)?;
    add(26, "启用计划", 826, 636, 146, 48)?;
    page(h, 1);
    summary(h, e);
    let now = Local::now().naive_local();
    home(h, e, now, false, e.locked(now));
    Ok(h)
}

#[test]
fn schedule_fields() {
    for bad in [
        "", "0", "10.5", "130", "121", "256", "-1", "0.5", "1e2", "+1", " 5",
    ] {
        assert_eq!(lead_minutes(bad), None);
    }
    for m in 1..=120 {
        assert_eq!(lead_minutes(&m.to_string()), Some(m));
    }
}

#[test]
fn time_fields() {
    assert_eq!(parse_time("2330").unwrap(), "23:30");
    assert_eq!(parse_time("930").unwrap(), "09:30");
    assert_eq!(adjust_time("23:59", 1).unwrap(), "00:00");
    assert_eq!(adjust_time("00:00", -1).unwrap(), "23:59");
    for bad in ["24:00", "1260", "1.5", "中文", "🕐"] {
        assert!(parse_time(bad).is_err())
    }
    assert_eq!(TIME_FIELDS[1].2, TIME_FIELDS[2].2);
    assert!(TIME_FIELDS[0].2 + TIME_WIDTH < TIME_FIELDS[1].2);
}
