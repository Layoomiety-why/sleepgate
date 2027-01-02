//! Owned About window. The header and rows share a 460 x 570 coordinate system.
use super::*;
use theme::{moon, rect, rgb, say, BLUE, CREAM, INK, MUTED, WHITE};
use windows_sys::Win32::UI::Controls::{
    DRAWITEMSTRUCT, EM_GETFIRSTVISIBLELINE, EM_GETLINECOUNT, EM_LINESCROLL, ODS_FOCUS,
    ODS_NOFOCUSRECT, ODS_SELECTED,
};
const NIGHT: u32 = 0x162a52;
const LINE: u32 = 0xdfe5ee;
const W: i32 = 460;
const H: i32 = 570;
const TOP: i32 = 242;
const LEN: i32 = 300;
const GUIDE: [(&str, &str, &str); 4] = [
    ("后台运行", "关闭主窗口后，早睡锁仍在托盘运行。", ""),
    ("锁屏期间", "锁屏只遮挡桌面，下载和计算会继续。", ""),
    (
        "临时解锁",
        "前 7 天解锁满 4 次，本次不能提前解锁。",
        "成功解锁仅放行本次时段。",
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
    let license = include_str!("../LICENSE")
        .split("\n\n")
        .skip(2)
        .map(|s| s.lines().collect::<Vec<_>>().join(" "))
        .collect::<Vec<_>>()
        .join("\r\n\r\n");
    let face = font(px(16), "Segoe UI", 400);
    for (id, title, x, y, width, height) in [
        (73, "返回", 12, 6, 42, 42),
        (76, "关闭", 406, 6, 42, 42),
        (77, "检查更新", 24, 192, 412, 46),
        (75, "项目说明", 24, 246, 412, 48),
        (71, "使用说明", 24, 295, 412, 48),
        (72, "开源许可", 24, 344, 412, 48),
        (78, "GitHub 项目主页", 24, 393, 412, 48),
        (79, "更新日志", 24, 442, 412, 48),
        (74, license.as_str(), 23, TOP, 404, LEN),
    ] {
        let (class, style) = if id == 74 {
            ("EDIT", (ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL) as u32)
        } else {
            ("BUTTON", BS_OWNERDRAW as u32)
        };
        let item = control(
            p,
            id,
            class,
            title,
            style | WS_TABSTOP,
            px(x),
            px(y),
            px(width),
            px(height),
            face,
        );
        if item.is_null() {
            let msg = error();
            DestroyWindow(p);
            DeleteObject(face);
            return Err(msg);
        }
    }
    EnableWindow(h, 0);
    page(p, 73);
    ShowWindow(p, SW_SHOW);
    SetFocus(GetDlgItem(p, 75));
    Ok(p)
}
pub unsafe fn page(p: HWND, id: i32) {
    SetWindowLongPtrW(GetDlgItem(p, 76), GWLP_USERDATA, id as _);
    let title = match id {
        71 => "使用说明",
        72 => "开源许可",
        75 => "项目说明",
        _ => "关于 SleepGate",
    };
    SetWindowTextW(p, w(title).as_ptr());
    for (i, show) in [
        (71, id == 73),
        (72, id == 73),
        (75, id == 73),
        (77, id == 73),
        (78, id == 73),
        (79, id == 73),
        (73, id != 73),
        (74, id == 72),
    ] {
        ShowWindow(GetDlgItem(p, i), if show { SW_SHOW } else { SW_HIDE });
    }
    if id == 72 {
        let edit = GetDlgItem(p, 74);
        SendMessageW(edit, EM_SETSEL as _, 0, 0);
        SendMessageW(edit, EM_LINESCROLL, 0, -10000);
    }
    SetFocus(GetDlgItem(p, if id == 73 { 75 } else { 73 }));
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
        4 => {
            line(
                dc,
                &[(18, 46), (18, 13), (34, 13), (43, 22), (43, 46), (17, 46)],
                NIGHT,
            );
            line(dc, &[(33, 13), (33, 23), (43, 23)], NIGHT);
            for b in [30, 37] {
                line(dc, &[(24, b), (37, b)], NIGHT);
            }
        }
        _ => {
            outline(15, 16, 30, 29, 6);
            for b in [24, 30, 36] {
                line(dc, &[(22, b), (38, b)], NIGHT);
            }
        }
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
            words(dc, 8, 10, &text(GetParent(d.hwndItem), id), 17, true, INK);
            if matches!(id, 78 | 79) {
                words(dc, 350, 11, "查看 ↗", 15, false, BLUE);
            } else {
                line(dc, &[(389, 17), (396, 24), (389, 31)], BLUE);
            }
        }
    }
    RestoreDC(dc, saved);
}

// Keep native text selection and line wrapping. The thumb follows the edit's actual lines.
unsafe fn scroll_info(h: HWND) -> (i32, i32, i32) {
    let e = GetDlgItem(h, 74);
    let count = SendMessageW(e, EM_GETLINECOUNT, 0, 0).max(1) as i32;
    let first = SendMessageW(e, EM_GETFIRSTVISIBLELINE, 0, 0) as i32;
    let dc = GetDC(e);
    let old = SelectObject(dc, SendMessageW(e, WM_GETFONT, 0, 0) as _);
    let mut tm = zeroed();
    GetTextMetricsW(dc, &mut tm);
    SelectObject(dc, old);
    ReleaseDC(e, dc);
    let mut r = zeroed();
    GetClientRect(e, &mut r);
    let visible = (r.bottom / tm.tmHeight.max(1)).max(1);
    let max = (count - visible).max(0);
    let size = (LEN * visible / count).clamp(30, LEN);
    (first, max, size)
}
unsafe fn scroll(h: HWND, delta: i32) {
    SendMessageW(GetDlgItem(h, 74), EM_LINESCROLL, 0, delta as _);
    InvalidateRect(h, null(), 0);
}
pub unsafe fn wheel(h: HWND, w: usize) {
    if current_page(h) == 72 {
        scroll(h, -3 * (w as i32 >> 16).signum());
    }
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
                let y = 130 + i as i32 * 110;
                badge(dc, 27, y + 25, i as i32);
                let top = y + if b.is_empty() { 20 } else { 9 };
                words(dc, 108, top, title, 21, true, INK);
                words(dc, 108, top + 33, a, 16, false, 0x354562);
                words(dc, 108, top + 57, b, 16, false, 0x354562);
                if i < 3 {
                    rule(y + 109);
                }
            }
        }
        75 => {
            header(dc, "项目说明");
            for (i, (title, a, b)) in [
                (
                    "早睡锁 SleepGate",
                    "按计划遮挡所有显示器，帮助你准时休息。",
                    "Windows 10 / 11 x64   ·   MIT 开源许可",
                ),
                (
                    "程序架构",
                    "Rust 与 Win32 原生界面，托盘和定时器共用主循环。",
                    "计划模块管理截止和放行，遮罩模块负责多屏锁屏。",
                ),
                (
                    "本地数据",
                    "计划和解锁记录保存在本机，临时口令仅存于内存。",
                    "默认目录为 %LOCALAPPDATA%\\SleepGate。",
                ),
                (
                    "版本更新",
                    "主动检查或下载时访问 GitHub，锁屏功能离线可用。",
                    "安装前验证数字签名并备份，启动失败时恢复旧版。",
                ),
            ]
            .iter()
            .enumerate()
            {
                let y = 139 + i as i32 * 105;
                words(dc, 26, y, title, 19, true, INK);
                words(dc, 26, y + 32, a, 15, false, MUTED);
                let path = if i == 2
                    && env::current_exe().ok().and_then(|p| data_root(&p).ok())
                        == Some(PathBuf::from(FORMAL_DATA))
                {
                    r"当前目录为 F:\ProgramData\SleepGate。"
                } else {
                    b
                };
                words(dc, 26, y + 56, path, 15, false, MUTED);
                if i < 3 {
                    rule(y + 93);
                }
            }
        }
        72 => {
            header(dc, "开源许可");
            badge(dc, 25, 151, 4);
            words(dc, 105, 143, "MIT License", 24, true, INK);
            words(
                dc,
                105,
                180,
                "Copyright © 2026 SleepGate contributors",
                15,
                false,
                0x354562,
            );
            rule(228);
            let (first, max, size) = scroll_info(h);
            if max > 0 {
                rect(dc, 443, TOP, 3, LEN, 3, 0xeef2f8);
                rect(
                    dc,
                    442,
                    TOP + (LEN - size) * first.min(max) / max,
                    5,
                    size,
                    5,
                    0x8ba0c7,
                );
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
            for y in [294, 343, 392, 441, 490] {
                rule(y);
            }
            say(
                dc,
                RECT {
                    left: 0,
                    top: 491,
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
        WM_COMMAND if a & 65535 == 74 => {
            if a >> 16 == EN_VSCROLL as usize {
                InvalidateRect(h, null(), 0);
            }
            0
        }
        WM_DESTROY => {
            let e = GetDlgItem(h, 74);
            if !e.is_null() {
                DeleteObject(SendMessageW(e, WM_GETFONT, 0, 0) as _);
            }
            0
        }
        WM_LBUTTONDOWN | WM_MOUSEMOVE if m == WM_LBUTTONDOWN || GetCapture() == h => {
            let mut r = zeroed();
            GetClientRect(h, &mut r);
            let x = b as i16 as i32 * W / r.right.max(1);
            let y = (b as i32 >> 16) * H / r.bottom.max(1);
            if m == WM_LBUTTONDOWN && y < 130 {
                SendMessageW(h, WM_NCLBUTTONDOWN, HTCAPTION as _, GetMessagePos() as _);
            } else if current_page(h) == 72
                && (GetCapture() == h || x >= 430 && (TOP..=TOP + LEN).contains(&y))
            {
                let (first, max, size) = scroll_info(h);
                if max > 0 {
                    let edit = GetDlgItem(h, 74);
                    if m == WM_LBUTTONDOWN {
                        let off = y - TOP - first * (LEN - size) / max;
                        SetWindowLongPtrW(
                            edit,
                            GWLP_USERDATA,
                            if (0..size).contains(&off) {
                                off
                            } else {
                                size / 2
                            } as _,
                        );
                        SetCapture(h);
                    }
                    let pos = y - TOP - GetWindowLongPtrW(edit, GWLP_USERDATA) as i32;
                    let dest = (pos * max + (LEN - size) / 2) / (LEN - size).max(1);
                    scroll(h, dest.clamp(0, max) - first);
                }
            }
            0
        }
        WM_LBUTTONUP if GetCapture() == h => {
            ReleaseCapture();
            0
        }
        _ => proc(h, m, a, b),
    }
}
