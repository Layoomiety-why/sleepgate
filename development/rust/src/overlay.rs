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
// Compose only the dirty bounds. BeginPaint keeps the exact update region
// (including holes between rows and child buttons) on the destination DC.
pub unsafe fn paint(h: HWND, dc: HDC) {
    let mut r = zeroed();
    GetClientRect(h, &mut r);
    let mut clip = zeroed();
    if GetClipBox(dc, &mut clip) <= 1 {
        return;
    }
    let l = layout(h);
    buffered(dc, clip, |dst| scene(dst, r, l, clip));
}
unsafe fn buffered(dc: HDC, clip: RECT, draw: impl Fn(HDC)) -> bool {
    let w = clip.right - clip.left;
    let h = clip.bottom - clip.top;
    if w <= 0 || h <= 0 {
        return false;
    }
    let mem = CreateCompatibleDC(dc);
    if !mem.is_null() {
        let bitmap = CreateCompatibleBitmap(dc, w, h);
        if !bitmap.is_null() {
            let old = SelectObject(mem, bitmap);
            let mut copied = false;
            if !old.is_null() {
                if SetViewportOrgEx(mem, -clip.left, -clip.top, null_mut()) != 0 {
                    draw(mem);
                    copied = BitBlt(
                        dc, clip.left, clip.top, w, h, mem, clip.left, clip.top, SRCCOPY,
                    ) != 0;
                }
                SelectObject(mem, old);
            }
            DeleteObject(bitmap);
            DeleteDC(mem);
            if copied {
                return true;
            }
        } else {
            DeleteDC(mem);
        }
    }
    // Keep the overlay readable under GDI resource pressure.
    draw(dc);
    false
}
type Layout = (i32, i32, i32, usize);
unsafe fn scene(dc: HDC, r: RECT, l: Layout, clip: RECT) {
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
    if clip.top <= y - 7 * u {
        stars(dc, 0, 0, r.right, (y - 9 * u).max(0));

        moon(dc, mid - u, y - 12 * u, u * 2, CREAM, DARK);
        line(
            "S L E E P G A T E",
            y - 9 * u,
            u * 3 / 4,
            0xbbcfff,
            false,
            DT_CENTER,
        );
    }
    if clip.bottom >= r.bottom - 3 * u {
        ridges(dc, 0, r.bottom, r.right, (r.bottom / 9).min(3 * u));
    }
    VIEW.with_borrow(|v| {
        if clip.top <= y - 2 * u {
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
        }
        let len = v.target.len();
        if clip.bottom <= y - 2 * u {
            return;
        }
        SetBkMode(dc, TRANSPARENT as i32);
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
            if top + 5 * u < clip.top || top - u > clip.bottom {
                continue;
            }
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
            if y + 5 * u < clip.top || y - u > clip.bottom {
                continue;
            }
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
pub unsafe fn status_changed(h: HWND) {
    let region = status_bounds(layout(h));
    InvalidateRect(h, &region, 0);
}
fn status_bounds((x, y, u, n): Layout) -> RECT {
    RECT {
        left: x,
        top: y - 4 * u,
        right: x + (n + n / 8 - 1) as i32 * u + 1,
        bottom: y - 2 * u,
    }
}
fn input_bounds(l: Layout, len: usize, first: usize, last: usize) -> [RECT; 2] {
    let (x, y, u, n) = l;
    let row = |pos: usize| cell(l, pos.min(len - 1)).1;
    let bottom = y + 5 * u * (len / n) as i32;
    let band = |top, bottom| RECT {
        left: x - u,
        top,
        right: x + (n + n / 8) as i32 * u + 2,
        bottom,
    };
    [
        band(row(first) + u, row(last) + 5 * u),
        band(bottom - u / 2, bottom + u),
    ]
}
// Keep English input scoped to these short-lived HWNDs. The default IME
// context belongs to the thread: never change its open mode or destroy it.
pub unsafe fn english_only(h: HWND) {
    windows_sys::Win32::UI::Input::Ime::ImmAssociateContext(h, null_mut());
}

fn english_key(vk: usize, scan: usize, shift: bool, caps: bool) -> Option<u8> {
    match vk {
        13 => return Some(13),
        0x60..=0x69 => return Some(b'0' + (vk - 0x60) as u8),
        0x6a => return Some(b'*'),
        0x6b => return Some(b'+'),
        0x6d => return Some(b'-'),
        0x6e => return Some(b'.'),
        0x6f => return Some(b'/'),
        0x30..=0x39 | 0x41..=0x5a | 0xba..=0xc0 | 0xdb..=0xdf | 0xe2 => {}
        _ => return None,
    }
    // Physical US rows, independent of the selected Chinese keyboard.
    let plain = match scan {
        2..=13 => b"1234567890-="[scan - 2],
        16..=27 => b"qwertyuiop[]"[scan - 16],
        30..=40 => b"asdfghjkl;'"[scan - 30],
        41 => b'\x60',
        43 => b'\\',
        44..=53 => b"zxcvbnm,./"[scan - 44],
        _ => match vk {
            0x30..=0x39 | 0x41..=0x5a => (vk as u8).to_ascii_lowercase(),
            0xba..=0xc0 => b";=,-./`"[vk - 0xba],
            0xdb..=0xde => b"[\\]'"[vk - 0xdb],
            0xe2 => b'\\',
            _ => return None,
        },
    };
    if plain.is_ascii_lowercase() {
        return Some(if shift ^ caps {
            plain.to_ascii_uppercase()
        } else {
            plain
        });
    }
    if !shift {
        return Some(plain);
    }
    let index = b"1234567890-=[]\\;',./`".iter().position(|&k| k == plain)?;
    Some(b"!@#$%^&*()_+{}|:\"<>?~"[index])
}

pub unsafe fn key_event(key: usize, lp: isize) -> (u32, usize) {
    if GetKeyState(VK_CONTROL as i32) < 0 || GetKeyState(VK_MENU as i32) < 0 {
        return (WM_KEYDOWN, key);
    }
    let shift = GetKeyState(VK_SHIFT as i32) < 0;
    let caps = GetKeyState(VK_CAPITAL as i32) & 1 != 0;
    match english_key(key, ((lp as usize) >> 16) & 0xff, shift, caps) {
        Some(c) => (WM_CHAR, c as usize),
        None => (WM_KEYDOWN, key),
    }
}
pub unsafe fn input(h: HWND, screens: &[HWND], msg: u32, key: usize, lp: isize) -> usize {
    let l = layout(h);
    let (action, damage) = VIEW.with_borrow_mut(|v| edit_damage(v, l, msg, key, lp));
    if let Some((len, first, last)) = damage {
        for &screen in screens {
            for rect in input_bounds(layout(screen), len, first, last) {
                InvalidateRect(screen, &rect, 0);
            }
        }
    }
    action
}
fn edit_damage(
    v: &mut View,
    l: Layout,
    msg: u32,
    key: usize,
    lp: isize,
) -> (usize, Option<(usize, usize, usize)>) {
    let (before, size) = (v.pos, v.typed.len());
    let id = edit(v, l, msg, key, lp);
    // Only translated printable keys and actual edits require a repaint.
    let changed = before != v.pos || size != v.typed.len();
    let last = if size > v.typed.len() {
        size
    } else {
        before.max(v.pos)
    };
    (
        id,
        changed.then_some((v.target.len(), before.min(v.pos), last)),
    )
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
        english_only(h);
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
            english_only(b);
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

#[test]
fn incremental_frames_match_full_paint() {
    // Synthetic 32-bit memory surfaces only. No window or desktop capture.
    unsafe {
        for (w, h, dpi, len) in [
            (800, 600, 96, 64),
            (1366, 768, 120, 256),
            (720, 1280, 144, 512),
        ] {
            let mut info: BITMAPINFO = zeroed();
            info.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
            info.bmiHeader.biWidth = w;
            info.bmiHeader.biHeight = -h;
            info.bmiHeader.biPlanes = 1;
            info.bmiHeader.biBitCount = 32;
            let dc = CreateCompatibleDC(null_mut());
            assert!(!dc.is_null());
            let mut bits = null_mut();
            let bitmap = CreateDIBSection(dc, &info, DIB_RGB_COLORS, &mut bits, null_mut(), 0);
            assert!(!bitmap.is_null() && !bits.is_null());
            let old = SelectObject(dc, bitmap);
            let frame = RECT {
                left: 0,
                top: 0,
                right: w,
                bottom: h,
            };
            let l = geometry(w, h, dpi, len);
            let draw = |clip| assert!(buffered(dc, clip, |d| scene(d, frame, l, clip)));
            let pixels = || {
                GdiFlush();
                std::slice::from_raw_parts(bits.cast::<u32>(), (w * h) as usize).to_vec()
            };
            let compare = || {
                let incremental = pixels();
                draw(frame);
                let full = pixels();
                if let Some(i) = full.iter().zip(&incremental).position(|(a, b)| a != b) {
                    panic!(
                        "partial paint differs at {},{} on {w}x{h}",
                        i % w as usize,
                        i / w as usize
                    );
                }
            };
            let pos = l.3 - 1;
            VIEW.set(View {
                target: vec![b'A'; len],
                typed: vec![b'A'; pos],
                pos,
                status: "00:00:10".into(),
                ..Default::default()
            });
            draw(frame);
            VIEW.with_borrow_mut(|v| v.status = "00:00:09".into());
            draw(status_bounds(l));
            compare();
            assert!(VIEW
                .with_borrow_mut(|v| edit_damage(v, l, WM_KEYDOWN, 65, 0))
                .1
                .is_none());
            for (m, key) in [
                (WM_CHAR, 65),
                (WM_CHAR, 66),
                (WM_KEYDOWN, 36),
                (WM_KEYDOWN, 46),
                (WM_KEYDOWN, 35),
                (WM_KEYDOWN, 8),
            ] {
                let damage = VIEW.with_borrow_mut(|v| edit_damage(v, l, m, key, 0)).1;
                if let Some((n, start, end)) = damage {
                    for area in input_bounds(l, n, start, end) {
                        draw(area);
                    }
                    compare();
                }
            }
            SelectObject(dc, old);
            DeleteObject(bitmap);
            DeleteDC(dc);
            VIEW.set(Default::default());
        }
    }
}

#[test]
fn english_layout() {
    let mut chars = std::collections::BTreeSet::new();
    for scan in (2..=13).chain(16..=27).chain(30..=41).chain(43..=53) {
        for shift in [true, false] {
            let ch = english_key(65, scan, shift, false).unwrap();
            assert!(chars.insert(ch));
            let caps = english_key(65, scan, shift, true).unwrap();
            assert_eq!(
                caps,
                if ch.is_ascii_alphabetic() {
                    ch ^ 32
                } else {
                    ch
                }
            );
        }
    }
    assert_eq!(chars, (33..=126).collect());
    assert_eq!(english_key(0x31, 2, true, false), Some(b'!'));
    assert_eq!(english_key(0x41, 30, false, true), Some(b'A'));
    assert_eq!(english_key(0x41, 30, true, true), Some(b'a'));
    assert_eq!(english_key(0x6f, 53, false, false), Some(b'/'));
    assert_eq!(english_key(0x69, 73, false, false), Some(b'9'));
    assert_eq!(english_key(13, 28, false, false), Some(13));
    for key in [8, 16, 17, 20, 27, 32, 35, 36, 37, 39, 46, 0xe5, 0xe7] {
        assert_eq!(english_key(key, 0, false, false), None);
    }
    let fallback: std::collections::BTreeSet<_> = (0..=255)
        .flat_map(|vk| {
            [false, true]
                .into_iter()
                .filter_map(move |shift| english_key(vk, 0, shift, false))
        })
        .filter(|&c| c != 13)
        .collect();
    assert_eq!(fallback, chars);
}
