"""Windows integration kept separate from policy; invoked only by the desktop UI."""
import base64
import ctypes
from ctypes import wintypes
import os
import sys
import threading
import uuid

APP_USER_MODEL_ID = 'SleepGate.Desktop'


class _DataBlob(ctypes.Structure):
    _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]


def _password_crypt(value, decrypt=False):
    """DPAPI current-user storage, with OS dialogs explicitly disabled."""
    buffer = ctypes.create_string_buffer(value)
    source = _DataBlob(len(value), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = _DataBlob()
    api = ctypes.WinDLL('crypt32', use_last_error=True)
    function = api.CryptUnprotectData if decrypt else api.CryptProtectData
    function.argtypes = [ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    function.restype = wintypes.BOOL
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError(ctypes.get_last_error(), '无法读取或保存本机口令，请点击更新口令重试。')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        free = ctypes.windll.kernel32.LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(ctypes.cast(target.data, ctypes.c_void_p))


def protect_password(value):
    return base64.b64encode(_password_crypt(value.encode('utf-8'))).decode('ascii')


def unprotect_password(value):
    try:
        return _password_crypt(base64.b64decode(value, validate=True), decrypt=True).decode('utf-8')
    except (ValueError, UnicodeError, TypeError):
        raise ValueError('本机口令显示记录无效，请点击更新口令。') from None


def set_app_identity():
    """Give our windows a taskbar group independent of the launching process."""
    api = ctypes.windll.shell32
    api.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
    api.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
    result = api.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    if result < 0:
        raise OSError(result, '无法设置 SleepGate 独立任务栏标识')


def current_app_identity():
    api = ctypes.windll.shell32
    value = ctypes.c_wchar_p()
    api.GetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.POINTER(ctypes.c_wchar_p)]
    api.GetCurrentProcessExplicitAppUserModelID.restype = ctypes.c_long
    result = api.GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value))
    if result < 0:
        raise OSError(result, '无法读取任务栏标识')
    try:
        return value.value
    finally:
        ctypes.windll.ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(value, ctypes.c_void_p))


class _Guid(ctypes.Structure):
    _fields_ = [('a', wintypes.DWORD), ('b', wintypes.WORD), ('c', wintypes.WORD), ('d', wintypes.BYTE * 8)]


class _PropertyKey(ctypes.Structure):
    _fields_ = [('fmtid', _Guid), ('pid', wintypes.DWORD)]


class _VariantValue(ctypes.Union):
    _fields_ = [('text', ctypes.c_wchar_p), ('padding', ctypes.c_void_p * 2)]


class _PropVariant(ctypes.Structure):
    _fields_ = [('vt', wintypes.WORD), ('r1', wintypes.WORD), ('r2', wintypes.WORD),
                ('r3', wintypes.WORD), ('value', _VariantValue)]


def window_app_identity(window, value=None):
    """Set/read the window's explicit ID, which takes precedence over its host."""
    window.update_idletasks()
    api = ctypes.windll.user32
    api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    api.GetAncestor.restype = wintypes.HWND
    hwnd = api.GetAncestor(window.winfo_id(), 2)
    guid = lambda text: _Guid.from_buffer_copy(uuid.UUID(text).bytes_le)
    key = _PropertyKey(guid('9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3'), 5)
    iid = guid('886d8eeb-8cf2-4446-8d02-cdba1dbdcf99')
    ole = ctypes.windll.ole32
    ole.CoInitialize.argtypes = [ctypes.c_void_p]
    ole.CoInitialize.restype = ctypes.c_long
    initialized = ole.CoInitialize(None) in (0, 1)
    store = ctypes.c_void_p()
    release = None
    result = _PropVariant()
    try:
        shell = ctypes.windll.shell32
        shell.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)]
        shell.SHGetPropertyStoreForWindow.restype = ctypes.c_long
        def checked(hr):
            if hr < 0:
                raise OSError(hr, '无法设置或读取窗口的独立任务栏标识')
        checked(shell.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid), ctypes.byref(store)))
        table = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        release = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(table[2])
        if value is not None:
            variant = _PropVariant()
            variant.vt = 31  # VT_LPWSTR; SetValue copies this Python-owned string.
            variant.value.text = value
            setter = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PropertyKey), ctypes.POINTER(_PropVariant))(table[6])
            checked(setter(store, ctypes.byref(key), ctypes.byref(variant)))
            commit = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(table[7])
            checked(commit(store))
        getter = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PropertyKey), ctypes.POINTER(_PropVariant))(table[5])
        checked(getter(store, ctypes.byref(key), ctypes.byref(result)))
        return result.value.text if result.vt == 31 else None
    finally:
        ole.PropVariantClear.argtypes = [ctypes.POINTER(_PropVariant)]
        ole.PropVariantClear(ctypes.byref(result))
        if release is not None:
            release(store)
        if initialized:
            ole.CoUninitialize()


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
            pystray.MenuItem('退出并停用定时限制', lambda icon, item: events.put('quit'))))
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
