//! Native GDI drawing. Coordinates use the original 1000 x 730 client area.
use super::*;
use windows_sys::Win32::UI::Controls::{DRAWITEMSTRUCT, ODS_FOCUS, ODS_NOFOCUSRECT, ODS_SELECTED};
pub const DARK: u32 = 0x152d28;
pub const INK: u32 = 0x183e35;
pub const GREEN: u32 = 0x326b58;
pub const MUTED: u32 = 0x60756b;
pub const CREAM: u32 = 0xf5f0d7;
pub const MINT: u32 = 0xeaf3ee;
pub const WHITE: u32 = 0xffffff;
const BG: u32 = 0xf2f5f3;
pub fn rgb(c: u32) -> u32 {
    c.swap_bytes() >> 8
}
pub unsafe fn rect(dc: HDC, x: i32, y: i32, a: i32, b: i32, r: i32, color: u32) {
    let brush = CreateSolidBrush(rgb(color));
    let old = SelectObject(dc, brush);
    let pen = SelectObject(dc, GetStockObject(NULL_PEN));
    RoundRect(dc, x, y, x + a + 1, y + b + 1, r, r);
    SelectObject(dc, pen);
    SelectObject(dc, old);
    DeleteObject(brush);
}
pub unsafe fn say(
    dc: HDC,
    mut area: RECT,
    s: &str,
    height: i32,
    bold: bool,
    color: u32,
    align: u32,
) {
    let face = font(height, "Microsoft YaHei UI", if bold { 650 } else { 400 });
    let original = SelectObject(dc, face);
    SetTextColor(dc, rgb(color));
    SetBkMode(dc, TRANSPARENT as i32);
    DrawTextW(
        dc,
        w(s).as_ptr(),
        -1,
        &mut area,
        DT_SINGLELINE | DT_VCENTER | DT_NOPREFIX | align,
    );
    SelectObject(dc, original);
    DeleteObject(face);
}
pub unsafe fn moon(dc: HDC, x: i32, y: i32, d: i32, color: u32, bg: u32) {
    rect(dc, x, y, d, d, d, color);
    let m = d * 4 / 5;
    rect(dc, x + d / 3, y - d / 10, m, m, m, bg);
}
unsafe fn hills(dc: HDC, x: i32, y: i32, bg: u32) {
    moon(dc, x + 123, y, 42, 0xb69a51, bg);
    for (dx, dy) in [
        (60, 37),
        (90, 24),
        (105, 9),
        (180, 10),
        (195, 26),
        (225, 39),
    ] {
        rect(dc, x + dx, y + dy, 3, 3, 3, 0xba9f55);
    }
    for (center, span, height, color) in [
        (191, 90, 36, 0xd3e6dc),
        (110, 95, 29, 0xabcabc),
        (180, 84, 24, 0x7ba594),
        (137, 74, 13, 0x346854),
    ] {
        let mut points = vec![];
        for i in -span..=span {
            let t = i as f64 / span as f64;
            points.push(POINT {
                x: x + center + i,
                y: y + 75 - (height as f64 * (1. - t * t).powi(3)) as i32,
            });
        }
        let brush = CreateSolidBrush(rgb(color));
        let old = SelectObject(dc, brush);
        let pen = SelectObject(dc, GetStockObject(NULL_PEN));
        Polygon(dc, points.as_ptr(), points.len() as _);
        SelectObject(dc, old);
        SelectObject(dc, pen);
        DeleteObject(brush);
    }
    rect(dc, x + 106, y + 80, 59, 1, 0, 0xc4dbd0);
    rect(dc, x + 125, y + 85, 20, 1, 0, 0xc4dbd0);
}
pub unsafe fn backdrop(h: HWND, dc: HDC) {
    let mut area = zeroed();
    GetClientRect(h, &mut area);
    let saved = SaveDC(dc);
    SetMapMode(dc, MM_ANISOTROPIC);
    SetWindowExtEx(dc, 1000, 730, null_mut());
    SetViewportExtEx(dc, area.right, area.bottom, null_mut());
    rect(dc, 0, 0, 1000, 730, 0, BG);
    rect(dc, 0, 0, 256, 730, 0, DARK);
    moon(dc, 40, 45, 72, 0xe8deae, DARK);
    for (x, y, d) in [
        (110, 61, 5),
        (164, 221, 4),
        (63, 301, 2),
        (124, 382, 6),
        (209, 339, 2),
        (34, 432, 4),
        (177, 455, 2),
    ] {
        rect(dc, x, y, d, d, d, 0xe8deae)
    }
    let words = |x, y, a, b, s: &str, size, bold, color, align| {
        say(
            dc,
            RECT {
                left: x,
                top: y,
                right: x + a,
                bottom: y + b,
            },
            s,
            size,
            bold,
            color,
            align,
        )
    };
    words(39, 141, 200, 44, "SleepGate", 26, true, CREAM, 0);
    for x in 0..256 {
        let top = 522 + (x - 188i32).abs() * 55 / 100;
        rect(dc, x, top, 1, 669 - top, 0, 0x30544b);
        let back = 535 + x * 46 / 100;
        rect(dc, x, back, 1, 669 - back, 0, 0x23463d);
        let front = 630 - (x - 75i32).max(0) * 42 / 100 + (x - 75).min(0) / 5;
        rect(dc, x, front, 1, 669 - front, 0, 0x193a33);
    }
    rect(dc, 284, 74, 688, 631, 16, WHITE);
    let p = current(h);
    let rule = |y| rect(dc, 324, y, 608, 1, 0, 0xe6eee9);
    match p {
        1 => {
            words(327, 103, 300, 45, "每日作息", 23, true, INK, 0);
            rect(dc, 324, 167, 608, 178, 16, MINT);
            hills(dc, 645, 254, MINT);
            for (i, s) in ["每天锁屏", "提前提醒", "修改截止"].iter().enumerate() {
                words(327, 371 + i as i32 * 63, 150, 45, s, 13, false, MUTED, 0)
            }
            rule(427);
            rule(490);
            rule(605);
        }
        2 => {
            words(327, 103, 300, 45, "作息设置", 25, true, INK, 0);
            for (x, s) in [(327, "每天开始"), (534, "结束时间"), (737, "修改截止")] {
                words(x, 162, 176, 34, s, 15, false, MUTED, 0)
            }
            rule(315);
            words(327, 330, 300, 40, "提前提醒", 18, true, INK, 0);
            rect(dc, 324, 381, 608, 51, 14, BG);
            words(
                327,
                459,
                302,
                42,
                "随 Windows 登录自动运行",
                15,
                false,
                INK,
                0,
            );
            rule(605);
        }
        _ => unreachable!(),
    }
    RestoreDC(dc, saved);
}
pub unsafe fn draw(item: &DRAWITEMSTRUCT) {
    let id = item.CtlID as i32;
    let h = item.hwndItem;
    let parent = GetParent(h);
    let dc = item.hDC;
    let r = item.rcItem;
    let a = r.right;
    let b = r.bottom;
    let s = text(parent, id);
    let disabled = IsWindowEnabled(h) == 0;
    let scale = |v: i32| (v * b / 40).max(1);
    let mut fg = INK;
    let mut bg = WHITE;
    let mut size = scale(14);
    let mut bold = false;
    let mut align = DT_CENTER;
    let outer = match id {
        1..=2 | 6 | 44..=48 => BG,
        7 | 80 | 81 => DARK,
        _ => WHITE,
    };
    match id {
        1..=2 => {
            bg = if disabled { 0xdcebe3 } else { BG };
            bold = disabled;
            size = scale(15);
        }
        6 | 27 | 28 => {
            align = 0;
            if id == 6 {
                bg = BG;
            }
            fg = if id == 6 { 0x965235 } else { MUTED };
            size = scale(16);
        }
        10..=12 => {
            bg = MINT;
            align = 0;
            fg = MUTED;
            size = scale(17);
            if id == 11 {
                size = scale(25);
                bold = true;
                fg = INK;
            }
        }
        15 => {
            bg = MINT;
            fg = GREEN;
            size = scale(15);
        }
        16..=18 => {
            align = DT_RIGHT;
            bold = true;
            size = scale(16);
        }
        14 | 26 | 69 | 92 => {
            bg = if disabled { 0xc4d6ce } else { GREEN };
            fg = WHITE;
            bold = true;
        }
        21..=23 | 65 | 66 => {
            bg = 0xe7f0eb;
            bold = true;
            size = scale(if id <= 23 { 21 } else { 19 });
        }
        25 => {
            let on = s == "1";
            rect(dc, 0, 0, a, b, 0, WHITE);
            rect(dc, 0, 0, a, b, b, if on { GREEN } else { 0xbbc9c2 });
            let pad = b / 6;
            rect(
                dc,
                if on { a - b + pad } else { pad },
                pad,
                b - 2 * pad,
                b - 2 * pad,
                b,
                WHITE,
            );
            return;
        }
        7 => {
            bg = DARK;
            fg = MINT;
        }
        19 | 73 => fg = GREEN,
        70 => {
            rect(dc, 0, 0, a, b, 0, WHITE);
            let d = b / 4;
            moon(dc, (a - d) / 2, b / 9, d, GREEN, WHITE);
            for (y, label, height, color) in [
                (42, "SleepGate", 11, INK),
                (
                    60,
                    concat!("早睡锁   v", env!("CARGO_PKG_VERSION")),
                    6,
                    MUTED,
                ),
                (79, "到了时间，就好好休息。", 6, MUTED),
            ] {
                let area = RECT {
                    top: b * y / 100,
                    bottom: b * (y + 16) / 100,
                    ..r
                };
                say(dc, area, label, b * height / 100, y == 42, color, DT_CENTER);
            }
            return;
        }
        71 | 72 => align = 0,
        75 => {
            fg = MUTED;
            size = scale(13);
        }
        44..=48 => {
            let selected = selection(parent) == id;
            bg = if selected { GREEN } else { BG };
            if selected {
                fg = WHITE
            }
        }
        80 => {
            bg = MINT;
            bold = true;
        }
        81 => {
            bg = DARK;
            fg = 0xbce6c6;
            size = scale(21);
        }
        91 => {
            bold = true;
            size = scale(18);
        }
        _ => {}
    }
    if disabled && id > 3 && id != 26 {
        fg = 0x95a59f
    }
    if item.itemState & ODS_SELECTED != 0 {
        bg = 0xaccabb;
        fg = INK
    }
    rect(
        dc,
        0,
        0,
        a,
        b,
        0,
        if matches!(id, 10..=12) { bg } else { outer },
    );
    rect(dc, 0, 0, a, b, scale(14), bg);
    say(dc, r, &s, size, bold, fg, align);
    if id == 7 {
        let d = scale(16);
        let y = (b - d) / 2;
        rect(dc, 0, y, d, d, d, fg);
        let pad = scale(1);
        rect(dc, pad, y + pad, d - 2 * pad, d - 2 * pad, d, bg);
        say(
            dc,
            RECT { right: d, ..r },
            "i",
            scale(12),
            true,
            fg,
            DT_CENTER,
        );
        say(dc, r, "›", scale(21), false, fg, DT_RIGHT);
    }
    if matches!(id, 71 | 72) {
        say(dc, r, "›", scale(18), false, MUTED, DT_RIGHT);
        rect(dc, 0, b - 1, a, 1, 0, 0xe6eee9)
    }
    if item.itemState & ODS_FOCUS != 0 && item.itemState & ODS_NOFOCUSRECT == 0 {
        if matches!(id, 71..=73) {
            rect(dc, 0, b - scale(2), a, scale(2), 0, GREEN);
        } else {
            DrawFocusRect(dc, &r);
        }
    }
}
