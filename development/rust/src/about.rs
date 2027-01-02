//! Owned About window. The header and rows share a 460 x 570 coordinate system.
use super::*;
use theme::{moon, rect, rgb, say, BLUE, CREAM, INK, MUTED, WHITE};
use windows_sys::Win32::UI::Controls::{DRAWITEMSTRUCT, ODS_FOCUS, ODS_NOFOCUSRECT, ODS_SELECTED};
const NIGHT: u32 = 0x162a52;
const LINE: u32 = 0xdfe5ee;
const W: i32 = 460;
const H: i32 = 570;
const GUIDE: [(&str, &str, &str); 4] = [
    ("后台运行", "关闭主窗口后，早睡锁仍在托盘运行。", ""),
    ("锁屏期间", "锁屏只遮挡桌面，下载和计算会继续。", ""),
    (
        "临时解锁",
        "前 7 天每多解锁 1 次，口令行数就翻倍。",
        "前 7 天解锁满 4 次，本次不能提前解锁。",
    ),
    (
        "修改计划",
        "截止后须等锁屏结束或成功解锁才能改计划。",
        "提醒和登录自启动随时可改，自动保存。",
    ),
];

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
        (73, "返回", 12, 6, 42, 42),
        (76, "关闭", 406, 6, 42, 42),
        (77, "检查更新", 24, 192, 412, 46),
        (71, "使用说明", 24, 264, 412, 62),
        (78, "GitHub 项目主页", 24, 327, 412, 62),
        (79, "更新日志", 24, 390, 412, 62),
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
    page(p, 73);
    ShowWindow(p, SW_SHOW);
    SetFocus(GetDlgItem(p, 71));
    Ok(p)
}
pub unsafe fn page(p: HWND, id: i32) {
    SetWindowLongPtrW(GetDlgItem(p, 76), GWLP_USERDATA, id as _);
    let title = match id {
        71 => "使用说明",
        _ => "关于 SleepGate",
    };
    SetWindowTextW(p, w(title).as_ptr());
    for (i, show) in [
        (71, id == 73),
        (77, id == 73),
        (78, id == 73),
        (79, id == 73),
        (73, id != 73),
    ] {
        ShowWindow(GetDlgItem(p, i), if show { SW_SHOW } else { SW_HIDE });
    }
    SetFocus(GetDlgItem(p, if id == 73 { 71 } else { 73 }));
    RedrawWindow(p, null(), null_mut(), RDW_INVALIDATE | RDW_ALLCHILDREN);
}
unsafe fn current_page(h: HWND) -> i32 {
    GetWindowLongPtrW(GetDlgItem(h, 76), GWLP_USERDATA) as i32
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
unsafe fn badge(dc: HDC, x: i32, y: i32, kind: i32) {
    let saved = SaveDC(dc);
    SetWindowOrgEx(dc, -x, -y, null_mut());
    let bg = 0xe9efff;
    rect(dc, 0, 0, 60, 60, 60, bg);
    let outline = |x, y, w, h, r| {
        rect(dc, x, y, w, h, r, NIGHT);
        rect(dc, x + 2, y + 2, w - 4, h - 4, r - 2, bg);
    };
    match kind {
        0 => {
            outline(13, 15, 34, 24, 6);
            moon(dc, 24, 21, 11, NIGHT, bg);
            line(dc, &[(30, 39), (30, 45)], NIGHT);
            line(dc, &[(21, 45), (39, 45)], NIGHT);
        }
        1 | 2 => {
            outline(21, 12, 18, 24, 17);
            if kind == 2 {
                rect(dc, 35, 21, 7, 9, 0, bg);
            }
            outline(16, 26, 28, 21, 6);
            rect(dc, 27, 32, 6, 6, 6, NIGHT);
            rect(dc, 29, 36, 2, 5, 0, NIGHT);
        }
        3 => {
            outline(12, 15, 32, 29, 6);
            line(dc, &[(13, 24), (43, 24)], NIGHT);
            for a in [20, 36] {
                line(dc, &[(a, 11), (a, 20)], NIGHT);
            }
            rect(dc, 27, 27, 25, 25, 25, bg);
            outline(29, 29, 21, 21, 21);
            line(dc, &[(39, 33), (39, 40), (44, 42)], NIGHT);
        }
        _ => {}
    }
    RestoreDC(dc, saved);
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
    let nav = id == 73 || id == 76;
    let saved = SaveDC(dc);
    SetMapMode(dc, MM_ANISOTROPIC);
    let (width, height) = if nav {
        (42, 42)
    } else if id == 77 {
        (412, 46)
    } else {
        (412, 62)
    };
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
        73 => {
            line(dc, &[(30, 21), (11, 21), (19, 13)], WHITE);
            line(dc, &[(11, 21), (19, 29)], WHITE);
        }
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
        _ => {
            words(dc, 8, 17, &text(GetParent(d.hwndItem), id), 17, true, INK);
            if is_web_link(id) {
                words(dc, 350, 18, "查看 ↗", 15, false, BLUE);
            } else {
                line(dc, &[(389, 24), (396, 31), (389, 38)], BLUE);
            }
        }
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
    match current_page(h) {
        71 => {
            header(dc, "使用说明");
            for (i, (title, a, b)) in GUIDE.iter().enumerate() {
                let y = [130, 220, 310, 460][i];
                let bottom = [220, 310, 460, 570][i];
                badge(dc, 27, (y + bottom - 60) / 2, i as i32);
                let top = y + if b.is_empty() { 12 } else { 9 };
                words(dc, 108, top, title, 21, true, INK);
                words(dc, 108, top + 33, a, 16, false, 0x354562);
                words(
                    dc,
                    108,
                    top + if i == 2 { 81 } else { 57 },
                    b,
                    16,
                    false,
                    0x354562,
                );
                if i == 2 {
                    words(
                        dc,
                        108,
                        top + 57,
                        "依次输入 1、2、4、8 行，每行 64 位。",
                        16,
                        false,
                        0x354562,
                    );
                    words(
                        dc,
                        108,
                        top + 105,
                        "成功解锁仅放行本次时段。",
                        16,
                        false,
                        0x354562,
                    );
                }
                if i < 3 {
                    rule(bottom - 1);
                }
            }
        }
        _ => {
            header(dc, "关于 SleepGate");
            words(
                dc,
                29,
                153,
                &format!("早睡锁   v{}", env!("CARGO_PKG_VERSION")),
                21,
                true,
                INK,
            );
            for y in [326, 389, 452] {
                rule(y);
            }
            say(
                dc,
                RECT {
                    left: 0,
                    top: 453,
                    right: W,
                    bottom: 557,
                },
                "计划离线运行  ·  关闭此窗口可取消下载",
                15,
                false,
                MUTED,
                DT_CENTER,
            );
        }
    }
    RestoreDC(dc, saved);
    BitBlt(target, 0, 0, r.right, r.bottom, dc, 0, 0, SRCCOPY);
    SelectObject(dc, old);
    DeleteObject(bitmap);
    DeleteDC(dc);
}
fn is_web_link(id: i32) -> bool {
    matches!(id, 78 | 79)
}

#[test]
fn hand_cursor_only_for_web_links() {
    let controls = [71, 73, 76, 77, 78, 79];
    assert_eq!(
        controls.map(is_web_link),
        [false, false, false, false, true, true]
    );
}

pub unsafe extern "system" fn procedure(h: HWND, m: u32, a: usize, b: isize) -> isize {
    match m {
        WM_SETCURSOR
            if b as u16 == HTCLIENT as u16
                && a as HWND != h
                && is_web_link(GetDlgCtrlID(a as HWND)) =>
        {
            let hand = LoadCursorW(null_mut(), IDC_HAND);
            if hand.is_null() {
                return proc(h, m, a, b);
            }
            SetCursor(hand);
            1
        }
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
