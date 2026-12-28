//! Native GDI drawing. Coordinates use the original 1000 x 730 client area.
use super::*;
use windows_sys::Win32::UI::Controls::{DRAWITEMSTRUCT, ODS_FOCUS, ODS_NOFOCUSRECT, ODS_SELECTED};
pub const DARK: u32 = 0x162a52;
pub const INK: u32 = 0x192842;
pub const BLUE: u32 = 0x365bc6;
pub const MUTED: u32 = 0x596980;
pub const CREAM: u32 = 0xfff3cc;
pub const PALE: u32 = 0xe9efff;
pub const WHITE: u32 = 0xffffff;
const BG: u32 = 0xf5f7fb;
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
// Smooth overlapping ridges shared by the schedule illustration and the lock screen.
pub unsafe fn ridges(dc: HDC, left: i32, bottom: i32, width: i32, height: i32) {
    for (phase, amplitude, color) in [
        (0.0, 0.94, 0x4868ad),
        (1.7, 0.68, 0x304f90),
        (3.2, 0.42, 0x203b70),
    ] {
        let mut points = vec![POINT { x: left, y: bottom }];
        for i in 0..=96 {
            let t = i as f64 / 96.;
            let rise = amplitude * (0.73 + 0.26 * (t * 8. + phase).cos());
            points.push(POINT {
                x: left + width * i / 96,
                y: bottom - (height as f64 * rise) as i32,
            });
        }
        points.push(POINT {
            x: left + width,
            y: bottom,
        });
        let brush = CreateSolidBrush(rgb(color));
        let old = SelectObject(dc, brush);
        let pen = SelectObject(dc, GetStockObject(NULL_PEN));
        Polygon(dc, points.as_ptr(), points.len() as _);
        SelectObject(dc, old);
        SelectObject(dc, pen);
        DeleteObject(brush);
    }
}
pub unsafe fn stars(dc: HDC, x: i32, y: i32, w: i32, h: i32) {
    for (a, b, d) in [
        (9, 32, 2),
        (21, 55, 4),
        (32, 18, 2),
        (38, 72, 2),
        (55, 34, 5),
        (62, 10, 2),
        (73, 60, 2),
        (83, 21, 4),
        (91, 46, 2),
        (94, 13, 2),
    ] {
        let (cx, cy) = (x + a * w / 100, y + b * h / 100);
        rect(dc, cx - d, cy, d * 2 + 1, 1, 0, CREAM);
        rect(dc, cx, cy - d, 1, d * 2 + 1, 0, CREAM);
    }
}
pub unsafe fn backdrop(h: HWND, dc: HDC) {
    let mut area = zeroed();
    GetClientRect(h, &mut area);
    let saved = SaveDC(dc);
    SetMapMode(dc, MM_ANISOTROPIC);
    SetWindowExtEx(dc, 1000, 730, null_mut());
    SetViewportExtEx(dc, area.right, area.bottom, null_mut());
    rect(dc, 0, 0, 1000, 730, 0, BG);
    rect(dc, 0, 0, 1000, 76, 0, WHITE);
    rect(dc, 0, 76, 1000, 1, 0, 0xdfe5ee);
    rect(dc, 70, 17, 42, 42, 18, BLUE);
    moon(dc, 79, 26, 24, CREAM, BLUE);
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
    words(124, 15, 120, 44, "SleepGate", 22, true, INK, 0);
    if current(h) == 1 {
        words(80, 104, 300, 50, "锁屏计划", 28, true, INK, 0);
        rect(dc, 80, 176, 840, 254, 32, DARK);
        stars(dc, 465, 191, 420, 192);
        moon(dc, 717, 224, 86, CREAM, DARK);
        ridges(dc, 480, 410, 416, 77);
        rect(dc, 80, 454, 840, 140, 26, WHITE);
        words(112, 474, 300, 44, "修改截止", 21, true, INK, 0);
    } else {
        words(80, 97, 300, 50, "计划设置", 28, true, INK, 0);
        words(
            550,
            98,
            370,
            48,
            "Windows 系统通知",
            16,
            false,
            MUTED,
            DT_RIGHT,
        );
        rect(dc, 80, 161, 840, 230, 26, WHITE);
        words(112, 173, 280, 38, "每天锁屏", 21, true, INK, 0);
        words(112, 207, 300, 38, "开始时间", 16, false, MUTED, 0);
        rect(dc, 80, 411, 840, 187, 26, WHITE);
        words(112, 426, 300, 46, "修改截止", 21, true, INK, 0);
        for (id, y, title) in [(41, 355, "锁屏提醒"), (42, 561, "截止提醒")] {
            rect(dc, 112, y - 34, 776, 1, 0, 0xdfe5ee);
            words(112, y - 20, 200, 40, title, 18, false, INK, 0);
            if text(h, id) == "1" {
                words(445, y - 20, 68, 40, "提前", 16, false, INK, DT_RIGHT);
                words(616, y - 20, 210, 40, "分钟（0–120）", 16, false, MUTED, 0);
            }
        }
        words(141, 628, 186, 42, "登录时自动启动", 17, false, INK, 0);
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
        10..=12 | 80 | 81 => DARK,
        13..=15 | 19 | 25 | 26 | 28 => BG,
        _ => WHITE,
    };
    match id {
        1..=2 => {
            bg = if disabled { PALE } else { WHITE };
            fg = if disabled { BLUE } else { MUTED };
            bold = disabled;
            size = scale(17);
        }
        6 | 16 | 27 | 28 | 43 => {
            align = 0;
            bg = outer;
            fg = if id == 28 { 0xb32c40 } else { MUTED };
            size = scale(17);
        }
        10..=12 => {
            bg = DARK;
            align = 0;
            fg = PALE;
            size = scale(20);
            if id == 11 {
                size = scale(30);
                bold = true;
                fg = WHITE;
            }
        }
        15 => {
            bg = PALE;
            fg = BLUE;
            size = scale(16);
        }
        18 => {
            align = DT_RIGHT;
            bold = true;
            size = scale(19);
        }
        14 | 26 | 69 => {
            bg = if disabled { 0xdce3f4 } else { BLUE };
            fg = if disabled { MUTED } else { WHITE };
            bold = true;
        }
        21..=23 | 65 | 66 => {
            bg = BG;
            bold = true;
            size = scale(19);
        }
        25 | 41 | 42 => {
            let on = s == "1";
            rect(dc, 0, 0, a, b, 0, outer);
            let color = match (on, disabled) {
                (true, false) => BLUE,
                (true, true) => 0x91a6d8,
                (false, _) => 0xaeb9cb,
            };
            rect(dc, 0, 0, a, b, b, color);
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
            if item.itemState & ODS_FOCUS != 0 && item.itemState & ODS_NOFOCUSRECT == 0 {
                DrawFocusRect(dc, &r);
            }
            return;
        }
        7 => fg = MUTED,
        19 => fg = BLUE,
        80 => {
            bg = PALE;
            bold = true;
        }
        81 => {
            bg = DARK;
            fg = 0xc7daff;
            size = scale(21);
        }
        _ => {}
    }
    if disabled && matches!(id, 13 | 21..=23) {
        fg = 0x697995
    }
    if item.itemState & ODS_SELECTED != 0 {
        bg = 0xc9d9fa;
        fg = INK
    }
    rect(dc, 0, 0, a, b, 0, outer);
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
    if item.itemState & ODS_FOCUS != 0 && item.itemState & ODS_NOFOCUSRECT == 0 {
        DrawFocusRect(dc, &r);
    }
}
