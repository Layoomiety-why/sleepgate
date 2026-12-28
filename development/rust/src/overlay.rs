use super::*;
use std::cell::RefCell;
#[derive(Default)]
pub struct View {
    pub preview: bool,
    pub hits: usize,
    pub target: Vec<u8>,
    pub typed: Vec<u8>,
    pub pos: usize,
    pub note: String,
    pub status: String,
}
thread_local! {pub static VIEW:RefCell<View>=RefCell::default();}
fn geometry(width: i32, height: i32, dpi: i32, len: usize) -> (i32, i32, i32, usize) {
    let mut cols = 64;
    while cols > 16 && width < (cols + cols / 8 + 2) * 10 {
        cols /= 2;
    }
    let lines = len as i32 / cols;
    let unit = (dpi * 20 / 96)
        .min(height / (5 * lines + 22))
        .min(width * 91 / 100 / (cols + cols / 8 + 2))
        .max(1);
    (
        (width - unit * (cols + cols / 8 - 1)) / 2,
        (height - unit * lines * 5) / 2 + unit * 2,
        unit,
        cols as usize,
    )
}
pub unsafe fn layout(h: HWND) -> (i32, i32, i32, usize) {
    let mut r = zeroed();
    GetClientRect(h, &mut r);
    geometry(
        r.right,
        r.bottom,
        GetDpiForWindow(h) as i32,
        VIEW.with_borrow(|v| v.target.len()),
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
        let len = v.target.len();
        if len == 0 {
            if v.hits >= 4 {
                line(
                    "本次时段无法提前解锁",
                    y - u,
                    u * 5 / 4,
                    CREAM,
                    true,
                    DT_CENTER,
                );
                line(
                    &format!("前 7 天已解锁 {} 次，时段结束后自动恢复。", v.hits),
                    y + 2 * u,
                    u * 4 / 5,
                    PALE,
                    false,
                    DT_CENTER,
                );
            }
            return;
        }
        line(
            &format!(
                "前 7 天解锁 {} 次   ·   本次 {} 行，每行 64 位",
                v.hits,
                len / 64
            ),
            y - 2 * u,
            u * 4 / 5,
            0xc9dbff,
            false,
            0,
        );
        let face = font(u * 3 / 2, "Consolas", 500);
        let old = SelectObject(dc, face);
        for row in 0..len / n {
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
            if v.pos == i || v.pos == len && i + 1 == len {
                rect(
                    dc,
                    x - 2 + if v.pos == len { u } else { 0 },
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
        let bottom = y + 5 * u * (len / n) as i32;
        let complete = v
            .typed
            .chunks_exact(64)
            .zip(v.target.chunks_exact(64))
            .filter(|(a, b)| a == b)
            .count();
        line(
            &format!("已完成 {} / {} 行", complete, len / 64),
            bottom - u / 2,
            u * 4 / 5,
            0xc9dbff,
            false,
            0,
        );
        line(
            &format!("{}  {} / {} 位", v.note, v.typed.len(), len),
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
    let l = layout(h);
    VIEW.with_borrow_mut(|v| edit(v, l, msg, key, lp))
}
fn edit(v: &mut View, l: (i32, i32, i32, usize), msg: u32, key: usize, lp: isize) -> usize {
    if v.target.is_empty() {
        return if v.preview && msg == WM_CHAR && key == 13 {
            80
        } else {
            0
        };
    }
    match msg {
        WM_LBUTTONDOWN => {
            let (x, y) = ((lp & 65535) as i32, (lp >> 16) as i32);
            for i in 0..v.target.len() {
                let (a, b) = cell(l, i);
                if (a..a + l.2).contains(&x) && (b..b + 4 * l.2).contains(&y) {
                    v.pos = i.min(v.typed.len())
                }
            }
        }
        WM_CHAR if key == 13 => return 80,
        WM_CHAR if (33..=126).contains(&key) && v.pos < v.target.len() => {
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
}
pub unsafe fn create(preview: bool) -> Result<Vec<HWND>> {
    let len = VIEW.with_borrow(|v| v.target.len());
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
        let top = if len == 0 {
            y + 4 * u
        } else {
            y + 5 * u * (len / n) as i32 + u
        };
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
            if len == 0 && (!preview || id == 81) {
                continue;
            }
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

#[test]
fn overlay_bounds() {
    for (w, h) in [
        (800, 600),
        (1024, 768),
        (1366, 768),
        (1920, 1080),
        (3840, 2160),
        (720, 1280),
        (480, 960),
    ] {
        for dpi in [96, 120, 144, 168, 192] {
            for len in [0, 64, 128, 256, 512] {
                let l = geometry(w, h, dpi, len);
                let (x, y, u, n) = l;
                assert!(x > u / 2 && y >= 12 * u);
                assert!(y + 5 * u * (len / n) as i32 + 7 * u <= h);
                for i in 0..len {
                    let (a, b) = cell(l, i);
                    assert!(a >= 0 && a + u <= w && b + 4 * u <= h);
                }
            }
        }
    }
}

#[test]
fn edit_across_rows() {
    let l = geometry(1366, 768, 96, 512);
    let mut v = View {
        target: policy::challenge(3).unwrap(),
        ..Default::default()
    };
    for i in 0..512 {
        let key = v.target[i] as usize;
        edit(&mut v, l, WM_CHAR, key, 0);
    }
    assert_eq!(v.typed, v.target);
    edit(&mut v, l, WM_CHAR, 65, 0);
    assert_eq!(v.typed.len(), 512);
    let (x, y) = cell(l, 64);
    edit(&mut v, l, WM_LBUTTONDOWN, 0, ((y << 16) | x) as isize);
    assert_eq!(v.pos, 64);
    edit(&mut v, l, WM_KEYDOWN, 8, 0);
    assert_eq!(v.pos, 63);
    assert_eq!(v.typed.len(), 511);
    let mut strict = View::default();
    for key in [13, 65, 22] {
        assert_eq!(edit(&mut strict, l, WM_CHAR, key, 0), 0);
    }
    assert!(strict.typed.is_empty());
}
