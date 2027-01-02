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
const BG: u32 = 0xf3f6fc;
pub const FIELD: u32 = 0xf5f8ff;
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
    rect(dc, 0, 0, 256, 730, 0, DARK);
    moon(dc, 40, 45, 72, CREAM, DARK);
    for (x, y, d) in [
        (112, 61, 5),
        (164, 221, 4),
        (63, 301, 3),
        (124, 382, 6),
        (209, 339, 3),
        (34, 432, 4),
        (177, 455, 3),
    ] {
        rect(dc, x, y, d, d, d, CREAM);
    }
    for x in 0..256i32 {
        for (top, color) in [
            (522 + (x - 188).abs() * 55 / 100, 0x355797),
            (535 + x * 46 / 100, 0x29467e),
            (
                630 - (x - 75).max(0) * 42 / 100 + (x - 75).min(0) / 5,
                0x1c3767,
            ),
        ] {
            rect(dc, x, top, 1, 669 - top, 0, color);
        }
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
    words(39, 139, 205, 48, "SleepGate", 28, true, 0xf4f7ff, 0);
    if current(h) == 1 {
        rect(dc, 284, 74, 688, 631, 26, WHITE);
        words(324, 100, 332, 45, "每日作息", 26, true, INK, 0);
        // Clip the entire landscape to the same rounded card at every DPI.
        let sky = SaveDC(dc);
        BeginPath(dc);
        RoundRect(dc, 324, 166, 933, 387, 28, 28);
        EndPath(dc);
        SelectClipPath(dc, RGN_AND);
        rect(dc, 324, 166, 610, 222, 0, DARK);
        for x in 0..72 {
            let c = 0x162a52 + ((27 * x / 71) << 16) + ((37 * x / 71) << 8) + 78 * x / 71;
            rect(dc, 778 + x as i32, 166, 1, 222, 0, c);
        }
        rect(dc, 850, 166, 84, 222, 0, 0x314fa0);
        stars(dc, 783, 179, 143, 155);
        moon(dc, 849, 202, 55, CREAM, 0x314fa0);
        ridges(dc, 322, 389, 614, 75);
        RestoreDC(dc, sky);
        rect(dc, 501, 274, 30, 3, 2, 0xa1b8ef);
        words(324, 456, 270, 44, "修改截止", 21, true, INK, 0);
    } else {
        words(284, 79, 310, 48, "作息设置", 26, true, INK, 0);
        words(
            574,
            79,
            398,
            48,
            "Windows 系统通知",
            16,
            false,
            MUTED,
            DT_RIGHT,
        );
        rect(dc, 284, 144, 688, 238, 32, WHITE);
        words(316, 155, 304, 37, "每天锁屏", 21, true, INK, 0);
        words(316, 191, 294, 35, "开始时间", 16, false, MUTED, 0);
        rect(dc, 284, 401, 688, 210, 32, WHITE);
        words(316, 422, 290, 52, "修改截止", 21, true, INK, 0);
        for (_, _, x, y) in TIME_FIELDS {
            rect(dc, x, y, TIME_WIDTH, 52, 18, 0xd5dff3);
            rect(dc, x + 1, y + 1, TIME_WIDTH - 2, 50, 16, FIELD);
        }
        for (id, y, title) in [(41, 323, "锁屏提醒"), (42, 552, "截止提醒")] {
            words(316, y - 20, 200, 40, title, 18, false, INK, 0);
            if text(h, id) == "1" {
                rect(dc, 669, y - 18, 84, 36, 14, 0xc5d2ea);
                rect(dc, 670, y - 17, 82, 34, 12, WHITE);
                words(587, y - 20, 69, 40, "提前", 16, false, INK, DT_RIGHT);
                words(765, y - 20, 112, 40, "分钟", 16, false, INK, 0);
            }
        }
        words(352, 639, 145, 42, "登录时自动启动", 16, false, INK, 0);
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
        1 | 2 | 6 | 25 | 26 | 28 => BG,
        7 => DARK,
        44..=46 => FIELD,
        _ => WHITE,
    };
    match id {
        1..=2 => {
            bg = if disabled { PALE } else { BG };
            fg = if disabled { BLUE } else { MUTED };
            bold = disabled;
            size = scale(17);
        }
        6 | 16 | 17 | 27 | 28 | 43 | 47 | 48 => {
            align = 0;
            bg = outer;
            fg = if id == 28 && s == "计划已保存" {
                0x237a54
            } else if matches!(id, 28 | 47 | 48) {
                0xb32c40
            } else {
                MUTED
            };
            size = scale(if id == 28 { 14 } else { 16 });
            if matches!(id, 47 | 48) {
                align = DT_CENTER;
            }
        }
        10..=11 => {
            bg = DARK;
            align = 0;
            fg = PALE;
            size = scale(20);
            if id == 11 {
                size = scale(27);
                bold = true;
                fg = WHITE;
            }
        }
        12 => {
            rect(dc, 0, 0, a, b, 0, DARK);
            let next = s.starts_with("次日");
            let offset = if next { scale(30) } else { 0 };
            if next {
                say(
                    dc,
                    RECT { top: b / 4, ..r },
                    "次日",
                    scale(11),
                    false,
                    PALE,
                    0,
                );
            }
            say(
                dc,
                RECT { left: offset, ..r },
                s.trim_start_matches("次日 "),
                scale(27),
                true,
                WHITE,
                0,
            );
            return;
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
        44..=46 => {
            rect(dc, 0, 0, a, b, 0, FIELD);
            let color = if disabled { MUTED } else { BLUE };
            let d = scale(21);
            let (x, y) = ((a - d) / 2, (b - d) / 2);
            let w = scale(2);
            rect(dc, x, y, d, d, d, color);
            rect(dc, x + w, y + w, d - 2 * w, d - 2 * w, d, FIELD);
            rect(dc, a / 2 - w / 2, y + scale(5), w, scale(6), 0, color);
            rect(dc, a / 2, b / 2, scale(5), w, 0, color);
            if item.itemState & ODS_FOCUS != 0 {
                DrawFocusRect(dc, &r);
            }
            return;
        }
        65 | 66 | 71 => {
            fg = BLUE;
            bold = true;
            size = scale(22);
        }
        67 | 70 => {
            fg = MUTED;
            align = 0;
            size = scale(18);
        }
        110..=145 => {
            let selected = text(parent, if id < 134 { 65 } else { 66 }) == s;
            bg = if selected { BLUE } else { BG };
            fg = if disabled {
                0xaeb9cb
            } else if selected {
                WHITE
            } else {
                INK
            };
            if disabled {
                bg = WHITE;
            }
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
        7 => {
            bg = DARK;
            fg = PALE;
        }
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
    if id == 7 {
        // Keep the native button name for accessibility, draw only the Settings glyph.
        let face = font(scale(21), "Segoe MDL2 Assets", 400);
        let old = SelectObject(dc, face);
        SetTextColor(dc, rgb(fg));
        SetBkMode(dc, TRANSPARENT as i32);
        let mut bounds = r;
        DrawTextW(
            dc,
            w("\u{E713}").as_ptr(),
            -1,
            &mut bounds,
            DT_SINGLELINE | DT_VCENTER | DT_CENTER,
        );
        SelectObject(dc, old);
        DeleteObject(face);
    } else {
        say(dc, r, &s, size, bold, fg, align);
    }
    if item.itemState & ODS_FOCUS != 0 && item.itemState & ODS_NOFOCUSRECT == 0 {
        DrawFocusRect(dc, &r);
    }
}
