use super::*;
use std::cell::RefCell;
#[derive(Default)]
pub struct View {
    pub preview: bool,
    pub target: Vec<u8>,
    pub typed: Vec<u8>,
    pub pos: usize,
    pub note: String,
    pub status: String,
}
thread_local! {pub static VIEW:RefCell<View>=RefCell::default();}
pub unsafe fn layout(h: HWND) -> (i32, i32, i32, usize) {
    let mut r = zeroed();
    GetClientRect(h, &mut r);
    let mut unit = (GetDpiForWindow(h) as i32 * 20 / 96).max(12);
    let mut cols = 64;
    while cols > 8 && (unit * 2 / 3).max(12) * (cols + cols / 8 + 2) > r.right {
        cols /= 2
    }
    unit = unit
        .min((r.bottom / (64 / cols * 5 + 22)).max(7))
        .min((r.right * 78 / 100 / (cols + cols / 8 + 2)).max(10));
    (
        (r.right - unit * (cols + cols / 8 - 1)) / 2,
        (r.bottom - unit * (64 / cols * 5)) / 2 + unit * 2,
        unit,
        cols as usize,
    )
}
fn cell(l: (i32, i32, i32, usize), i: usize) -> (i32, i32) {
    let (x, y, u, n) = l;
    let col = (i % n) as i32;
    (x + (col + col / 8) * u, y + (i / n) as i32 * 5 * u)
}
pub unsafe fn paint(h: HWND, dc: HDC) {
    let mut r = zeroed();
    GetClientRect(h, &mut r);
    let l = layout(h);
    let (_, y, u, n) = l;
    use theme::*;
    let (left, _, _, _) = l;
    let right = r.right - left;
    let mid = r.right / 2;
    let line = |s: &str, top: i32, height: i32, color: u32, bold: bool, align: u32| {
        say(
            dc,
            RECT {
                left,
                right,
                top,
                bottom: top + height * 3 / 2,
            },
            s,
            height,
            bold,
            color,
            align,
        );
    };
    rect(dc, 0, 0, r.right, r.bottom, 0, DARK);
    stars(dc, 0, 0, r.right, (y - 9 * u).max(0));
    ridges(dc, 0, r.bottom, r.right, (r.bottom / 9).min(3 * u));
    moon(dc, mid - u, y - 12 * u, u * 2, CREAM, DARK);
    line(
        "S L E E P G A T E",
        y - 9 * u,
        u * 3 / 4,
        0xbbcfff,
        false,
        DT_CENTER,
    );
    VIEW.with_borrow(|v| {
        line(
            if v.preview {
                "锁屏预览"
            } else {
                "今天就到这里。"
            },
            y - 8 * u,
            u * 5 / 2,
            CREAM,
            true,
            DT_CENTER,
        );
        line(&v.status, y - 4 * u, u, 0xd6e5ff, false, DT_CENTER);
        line("本次口令 · 64 位", y - 2 * u, u * 4 / 5, 0xc9dbff, false, 0);
        let face = font(u * 3 / 2, "Consolas", 500);
        let old = SelectObject(dc, face);
        for row in 0..64 / n {
            let (_, top) = cell(l, row * n);
            rect(
                dc,
                left - u / 2,
                top - u / 5,
                right - left + u,
                2 * u,
                u / 2,
                0x253f73,
            );
            rect(
                dc,
                left - u / 2,
                top + 2 * u,
                right - left + u,
                2 * u,
                u / 2,
                0x90ace3,
            );
            rect(
                dc,
                left - u / 2 + 1,
                top + 2 * u + 1,
                right - left + u - 2,
                2 * u - 2,
                u / 2,
                0x0f203f,
            );
        }
        for (i, b) in v.target.iter().enumerate() {
            let (x, y) = cell(l, i);
            let glyph = |c: u16, dy: i32, color: u32| {
                SetTextColor(dc, rgb(color));
                TextOutW(dc, x, y + dy, &c, 1);
            };
            glyph(*b as u16, 0, CREAM);
            let t = v.typed.get(i);
            glyph(
                t.map_or(183, |x| *x as u16),
                2 * u + u / 5,
                match t {
                    Some(x) if x == b => 0xa8dbff,
                    Some(_) => 0xff9683,
                    None => 0x627da9,
                },
            );
            if v.pos == i || v.pos == 64 && i == 63 {
                rect(
                    dc,
                    x - 2 + if v.pos == 64 { u } else { 0 },
                    y + 2 * u + u / 4,
                    2,
                    3 * u / 2,
                    0,
                    0xa8dbff,
                )
            }
        }
        SelectObject(dc, old);
        DeleteObject(face);
        let bottom = y + 5 * u * (64 / n) as i32;
        line(
            &format!("{}  {} / 64", v.note, v.typed.len()),
            bottom - u / 2,
            u * 4 / 5,
            0xc9dbff,
            false,
            DT_RIGHT,
        );
        line(
            if v.preview {
                "预览不会更改计划或放行记录。"
            } else {
                "解锁后，本次时段内不再锁屏。下次计划自动恢复。"
            },
            bottom + 5 * u,
            u * 3 / 4,
            0xbbcfff,
            false,
            DT_CENTER,
        );
    });
}
pub unsafe fn input(h: HWND, msg: u32, key: usize, lp: isize) -> usize {
    VIEW.with_borrow_mut(|v| {
        match msg {
            WM_LBUTTONDOWN => {
                let l = layout(h);
                let (x, y) = ((lp & 65535) as i32, (lp >> 16) as i32);
                for i in 0..64 {
                    let (a, b) = cell(l, i);
                    if (a..a + l.2).contains(&x) && (b..b + 4 * l.2).contains(&y) {
                        v.pos = i.min(v.typed.len())
                    }
                }
            }
            WM_CHAR if key == 13 => return 80,
            WM_CHAR if (33..=126).contains(&key) && v.pos < 64 => {
                if v.pos == v.typed.len() {
                    v.typed.push(key as u8)
                } else {
                    v.typed[v.pos] = key as u8
                }
                v.pos += 1
            }
            WM_KEYDOWN => match key {
                8 if v.pos > 0 => {
                    v.pos -= 1;
                    v.typed.remove(v.pos);
                }
                46 if v.pos < v.typed.len() => {
                    v.typed.remove(v.pos);
                }
                37 => v.pos = v.pos.saturating_sub(1),
                39 => v.pos = (v.pos + 1).min(v.typed.len()),
                36 => v.pos = 0,
                35 => v.pos = v.typed.len(),
                _ => {}
            },
            _ => {}
        }
        0
    })
}
pub unsafe fn create(preview: bool) -> Result<Vec<HWND>> {
    let mut screens = vec![];
    for r in monitors() {
        let h = window(
            "SleepGateOverlay",
            if preview { "锁屏预览" } else { "早睡锁" },
            WS_POPUP | WS_CLIPCHILDREN,
            WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
            r.left,
            r.top,
            r.right - r.left,
            r.bottom - r.top,
        );
        if h.is_null() {
            for x in screens {
                DestroyWindow(x);
            }
            return Err(error());
        }
        let (left, y, u, n) = layout(h);
        let top = y + 5 * u * (64 / n) as i32 + u;
        let mid = (r.right - r.left) / 2;
        for (id, label, x, width) in [
            (81, "换一组", r.right - r.left - left - 5 * u, 5 * u),
            (
                80,
                if preview {
                    "退出预览"
                } else {
                    "解锁本次时段"
                },
                mid - 6 * u,
                12 * u,
            ),
        ] {
            let b = control(
                h,
                id,
                "BUTTON",
                label,
                BS_OWNERDRAW as u32,
                x,
                if id == 81 { y - 2 * u } else { top },
                width,
                if id == 81 { u * 3 / 2 } else { 3 * u },
                GetStockObject(DEFAULT_GUI_FONT) as _,
            );
            if b.is_null() {
                DestroyWindow(h);
                for x in screens {
                    DestroyWindow(x);
                }
                return Err(error());
            }
        }
        screens.push(h);
    }
    if screens.is_empty() {
        return Err("未检测到显示器".into());
    }
    for &h in &screens {
        ShowWindow(h, SW_SHOW);
    }
    SetForegroundWindow(screens[0]);
    SetFocus(screens[0]);
    Ok(screens)
}
