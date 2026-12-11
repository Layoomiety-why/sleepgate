"""Windows integration kept separate from policy; invoked only by the desktop UI."""
import ctypes
from ctypes import wintypes
import os
import sys
import threading


def desktop_layout():
    api = ctypes.windll.user32
    area = wintypes.RECT()
    if not api.SystemParametersInfoW(0x0030, 0, ctypes.byref(area), 0):
        raise ctypes.WinError()
    try:
        dpi = api.GetDpiForSystem()
    except AttributeError:
        dpi = 96
    scale = max(0.75, min(dpi / 96, (area.right - area.left - 60) / 1000, (area.bottom - area.top - 80) / 730))
    return scale, (area.left, area.top, area.right - area.left, area.bottom - area.top)


class TrayIcon:
    """Run the native Windows tray loop separately; send events, never call Tk."""
    def __init__(self, image_path, events):
        import pystray
        from PIL import Image
        self.ready = threading.Event()
        self.error = None
        self.icon = pystray.Icon('SleepGate', Image.open(image_path), '早睡锁 SleepGate · 后台运行', menu=pystray.Menu(
            pystray.MenuItem('打开设置', lambda icon, item: events.put('open'), default=True),
            pystray.MenuItem('退出程序', lambda icon, item: events.put('quit'))))
        def setup(icon):
            icon.visible = True
            self.ready.set()
        def run():
            try:
                self.icon.run(setup=setup)
            except Exception as exc:
                self.error = str(exc)
                self.ready.set()
        self.thread = threading.Thread(target=run, name='SleepGate-tray', daemon=True)
        self.thread.start()
        if not self.ready.wait(3) or self.error:
            self.close()
            raise RuntimeError(self.error or '系统托盘初始化超时')

    def close(self):
        self.icon.stop()
        if self.thread is not threading.current_thread():
            self.thread.join(timeout=1)

RUN_VALUE = 'SleepGate'

def set_autostart(enabled):
    import winreg
    command = '"' + sys.executable + '"'
    if not getattr(sys, 'frozen', False):
        command += ' "' + os.path.abspath(os.path.join(os.path.dirname(__file__), 'app.py')) + '"'
    command += ' --background'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Run') as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass

def monitors():
    result = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def callback(handle, dc, rect, param):
        r = rect.contents
        result.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True
    callback_ref = callback_type(callback)
    ctypes.windll.user32.EnumDisplayMonitors(None, None, callback_ref, 0)
    return result

def position_overlay(window, screen):
    """Use absolute virtual-desktop coordinates; Tk negative geometry is relative."""
    window.update_idletasks()
    api = ctypes.windll.user32
    api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    api.GetAncestor.restype = wintypes.HWND
    api.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    api.SetWindowPos.restype = wintypes.BOOL
    handle = api.GetAncestor(window.winfo_id(), 2)
    if not api.SetWindowPos(handle, wintypes.HWND(-1), *screen, 0x0010):
        raise ctypes.WinError()

class SingleInstance:
    def __init__(self, directory):
        import hashlib
        name = 'Local\\SleepGate-' + hashlib.sha256(os.path.abspath(directory).encode()).hexdigest()[:20]
        api = ctypes.windll.kernel32
        api.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        api.CreateMutexW.restype = wintypes.HANDLE
        self.handle = api.CreateMutexW(None, False, name)
        self.existing = api.GetLastError() == 183
        if not self.handle:
            raise ctypes.WinError()
        api.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        api.CreateEventW.restype = wintypes.HANDLE
        self.show_event = api.CreateEventW(None, False, False, name + '-show')
        if not self.show_event:
            self.close()
            raise ctypes.WinError()

    def request_show(self):
        api = ctypes.windll.kernel32
        api.SetEvent.argtypes = [wintypes.HANDLE]
        if not api.SetEvent(self.show_event):
            raise ctypes.WinError()

    def consume_show(self):
        api = ctypes.windll.kernel32
        api.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        return api.WaitForSingleObject(self.show_event, 0) == 0

    def close(self):
        api = ctypes.windll.kernel32
        api.CloseHandle.argtypes = [wintypes.HANDLE]
        for attribute in ('show_event', 'handle'):
            handle = getattr(self, attribute, None)
            if handle:
                api.CloseHandle(handle)
                setattr(self, attribute, None)

class KeyboardGuard:
    def __init__(self, should_block):
        self.should_block = should_block
        self.handle = None
        self.callback_ref = None

    def install(self):
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        callback_type = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        class Key(ctypes.Structure):
            _fields_ = [('vk', wintypes.DWORD), ('scan', wintypes.DWORD), ('flags', wintypes.DWORD), ('time', wintypes.DWORD), ('extra', ctypes.c_size_t)]
        user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = ctypes.c_ssize_t
        def callback(code, msg, data):
            if code >= 0 and self.should_block():
                k = ctypes.cast(data, ctypes.POINTER(Key)).contents
                alt = bool(k.flags & 0x20)
                ctrl = bool(user32.GetAsyncKeyState(0x11) & 0x8000)
                shift = bool(user32.GetAsyncKeyState(0x10) & 0x8000)
                if k.vk in (0x5B, 0x5C) or (alt and k.vk in (0x09, 0x1B, 0x73)) or (ctrl and k.vk == 0x1B):
                    return 1
            return user32.CallNextHookEx(self.handle, code, msg, data)
        self.callback_ref = callback_type(callback)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, callback_type, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        self.handle = user32.SetWindowsHookExW(13, self.callback_ref, kernel32.GetModuleHandleW(None), 0)
        if not self.handle:
            raise ctypes.WinError()

    def close(self):
        if self.handle:
            ctypes.windll.user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
            ctypes.windll.user32.UnhookWindowsHookEx(self.handle)
            self.handle = None
