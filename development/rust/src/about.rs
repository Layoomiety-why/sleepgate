//! Owned About window. The header and rows share a 460 x 570 coordinate system.
use super::*;
use theme::{moon, rect, rgb, say, BLUE, CREAM, INK, MUTED, WHITE};
use windows_sys::Win32::UI::Controls::{DRAWITEMSTRUCT, ODS_FOCUS, ODS_NOFOCUSRECT, ODS_SELECTED};
const NIGHT: u32 = 0x162a52;
const LINE: u32 = 0xdfe5ee;
const W: i32 = 460;
const H: i32 = 570;
pub unsafe fn open(h: HWND) -> Result<HWND> {
    let mut r = zeroed();
    GetWindowRect(h, &mut r);
    let mut client = zeroed();
    GetClientRect(h, &mut client);
    let px = |n: i32| (n * client.right + 500) / 1000;
    let x = (r.left + r.right - px(W)) / 2;
    let y = (r.top + r.bottom - px(H)) / 2;
    let p = window(
        "SleepGateAbout",
        "关于 SleepGate",
        WS_POPUP | WS_CLIPCHILDREN | WS_SYSMENU,
        0,
        x,
        y,
        px(W),
        px(H),
    );
    if p.is_null() {
        return Err(error());
    }
    SetWindowLongPtrW(p, GWLP_HWNDPARENT, h as _);
    SetWindowLongPtrW(p, GWLP_USERDATA, 7);
    let region = CreateRoundRectRgn(0, 0, px(W) + 1, px(H) + 1, px(28), px(28));
    if SetWindowRgn(p, region, 0) == 0 {
        DeleteObject(region);
    }
    for (id, title, x, y, width, height) in [
        (76, "关闭", 406, 6, 42, 42),
        (77, "检查更新", 24, 192, 412, 46),
    ] {
        let item = control(
            p,
            id,
            "BUTTON",
            title,
            BS_OWNERDRAW as u32 | WS_TABSTOP,
            px(x),
            px(y),
            px(width),
            px(height),
            null_mut(),
        );
        if item.is_null() {
            let msg = error();
            DestroyWindow(p);
            return Err(msg);
        }
    }
    EnableWindow(h, 0);
    ShowWindow(p, SW_SHOW);
    SetFocus(GetDlgItem(p, 76));
    Ok(p)
}
unsafe fn line(dc: HDC, points: &[(i32, i32)], color: u32) {
    let pen = CreatePen(PS_SOLID, 2, rgb(color));
    let old = SelectObject(dc, pen);
    MoveToEx(dc, points[0].0, points[0].1, null_mut());
    for &(x, y) in &points[1..] {
        LineTo(dc, x, y);
    }
    SelectObject(dc, old);
    DeleteObject(pen);
}
unsafe fn words(dc: HDC, x: i32, y: i32, s: &str, size: i32, bold: bool, color: u32) {
    say(
        dc,
        RECT {
            left: x,
            top: y,
            right: W - 12,
            bottom: y + size + 10,
        },
        s,
        size,
        bold,
        color,
        0,
    );
}
unsafe fn header(dc: HDC, title: &str) {
    rect(dc, 0, 0, W, 130, 0, NIGHT);
    moon(dc, 342, 44, 42, 0xffedb4, NIGHT);
    for (x, y, d) in [(325, 76, 5), (399, 51, 5), (413, 66, 3)] {
        line(dc, &[(x - d, y), (x + d, y)], CREAM);
        line(dc, &[(x, y - d), (x, y + d)], CREAM);
    }
    for (start, peak, color) in [(246, 440, 0x4868ad), (311, 490, 0x304f90)] {
        for x in start..W {
            let t = (x - start) as f64 / (peak - start) as f64;
            let height = (t * t * (3. - 2. * t) * if start == 246 { 46. } else { 32. }) as i32;
            rect(dc, x, 130 - height, 1, height, 0, color);
        }
    }
    words(dc, 27, 54, title, 32, true, CREAM);
}
unsafe fn button(d: &DRAWITEMSTRUCT) {
    let dc = d.hDC;
    let id = d.CtlID as i32;
    let nav = id == 76;
    let saved = SaveDC(dc);
    SetMapMode(dc, MM_ANISOTROPIC);
    let (width, height) = if nav { (42, 42) } else { (412, 48) };
    SetWindowExtEx(dc, width, height, null_mut());
    SetViewportExtEx(dc, d.rcItem.right, d.rcItem.bottom, null_mut());
    let focus = d.itemState & ODS_FOCUS != 0 && d.itemState & ODS_NOFOCUSRECT == 0;
    let pressed = d.itemState & ODS_SELECTED != 0;
    rect(dc, 0, 0, width, height, 0, if nav { NIGHT } else { WHITE });
    if pressed || focus {
        rect(
            dc,
            0,
            0,
            width,
            height,
            14,
            if nav { BLUE } else { 0xf5f7fb },
        );
    }
    match id {
        76 => {
            line(dc, &[(14, 14), (28, 28)], WHITE);
            line(dc, &[(14, 28), (28, 14)], WHITE);
        }
        77 => {
            rect(
                dc,
                0,
                0,
                width,
                height,
                14,
                if pressed || focus { NIGHT } else { BLUE },
            );
            say(
                dc,
                RECT {
                    left: 6,
                    top: 0,
                    right: width - 6,
                    bottom: height,
                },
                &text(GetParent(d.hwndItem), id),
                16,
                true,
                WHITE,
                DT_CENTER,
            );
        }
        _ => {}
    }
    RestoreDC(dc, saved);
}

unsafe fn paint(h: HWND, target: HDC) {
    let mut r = zeroed();
    GetClientRect(h, &mut r);
    let dc = CreateCompatibleDC(target);
    let bitmap = CreateCompatibleBitmap(target, r.right, r.bottom);
    let old = SelectObject(dc, bitmap);
    let saved = SaveDC(dc);
    SetMapMode(dc, MM_ANISOTROPIC);
    SetWindowExtEx(dc, W, H, null_mut());
    SetViewportExtEx(dc, r.right, r.bottom, null_mut());
    rect(dc, 0, 0, W, H, 0, WHITE);
    let rule = |y| rect(dc, 24, y, 412, 1, 0, LINE);
    header(dc, "关于 SleepGate");
    words(
        dc,
        26,
        149,
        &format!("早睡锁   v{}", env!("CARGO_PKG_VERSION")),
        21,
        true,
        INK,
    );
    words(dc, 258, 151, "关闭窗口可取消下载", 14, false, MUTED);
    rule(258);
    words(dc, 26, 273, "使用说明", 20, true, INK);
    words(
        dc,
        26,
        310,
        "锁屏开始前 7 天内，每多成功解锁 1 次，",
        16,
        false,
        INK,
    );
    words(
        dc,
        26,
        335,
        "本次要输入的口令行数就翻倍，每行 64 位。",
        16,
        false,
        INK,
    );
    for count in 0..4 {
        let x = 24 + count as i32 * 105;
        rect(dc, x, 376, 97, 76, 14, 0xf0f5ff);
        let center = |top, bottom, text: &str, size, bold, color| {
            say(
                dc,
                RECT {
                    left: x,
                    right: x + 97,
                    top,
                    bottom,
                },
                text,
                size,
                bold,
                color,
                DT_CENTER,
            );
        };
        center(382, 409, &format!("解锁 {count} 次"), 14, false, MUTED);
        center(
            408,
            445,
            &format!("{} 行", policy::rows(count)),
            21,
            true,
            BLUE,
        );
    }
    words(
        dc,
        26,
        466,
        "前 7 天已解锁 4 次或以上，本次不能提前解锁。",
        16,
        true,
        INK,
    );
    rule(513);
    words(
        dc,
        26,
        523,
        "成功解锁只放行本次时段，下次仍按计划锁屏。",
        15,
        false,
        MUTED,
    );
    RestoreDC(dc, saved);
    BitBlt(target, 0, 0, r.right, r.bottom, dc, 0, 0, SRCCOPY);
    SelectObject(dc, old);
    DeleteObject(bitmap);
    DeleteDC(dc);
}
pub unsafe extern "system" fn procedure(h: HWND, m: u32, a: usize, b: isize) -> isize {
    match m {
        WM_PAINT => {
            let mut ps = zeroed();
            let dc = BeginPaint(h, &mut ps);
            paint(h, dc);
            EndPaint(h, &ps);
            0
        }
        WM_PRINTCLIENT => {
            paint(h, a as _);
            0
        }
        WM_ERASEBKGND => 1,
        WM_DRAWITEM if b != 0 => {
            button(&*(b as *const _));
            1
        }
        WM_LBUTTONDOWN => {
            let mut r = zeroed();
            GetClientRect(h, &mut r);
            if (b as i32 >> 16) * H / r.bottom.max(1) < 130 {
                SendMessageW(h, WM_NCLBUTTONDOWN, HTCAPTION as _, GetMessagePos() as _);
            }
            0
        }
        _ => proc(h, m, a, b),
    }
}
