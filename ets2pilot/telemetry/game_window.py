"""Game window activation and background input notifications after explicit UI actions."""
import ctypes
from ctypes import wintypes

class GameWindow:
    def __init__(self):
        self.api=ctypes.WinDLL('user32',use_last_error=True)
        self.callback=ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)
        self.api.EnumWindows.argtypes=(self.callback,wintypes.LPARAM)
        self.api.GetWindowThreadProcessId.argtypes=(wintypes.HWND,ctypes.POINTER(wintypes.DWORD))
        self.api.IsWindowVisible.argtypes=(wintypes.HWND,)
        self.api.IsIconic.argtypes=(wintypes.HWND,)
        self.api.ShowWindow.argtypes=(wintypes.HWND,ctypes.c_int)
        self.api.SetForegroundWindow.argtypes=(wintypes.HWND,)
        self.api.GetForegroundWindow.restype=wintypes.HWND

    def foreground_pid(self):
        pid=wintypes.DWORD()
        self.api.GetWindowThreadProcessId(self.api.GetForegroundWindow(),ctypes.byref(pid))
        return pid.value

    def window_handle(self,pid):
        """Exact producer PID and engine class, never a desktop/title substring capture."""
        handles=[]
        self.api.GetClassNameW.argtypes=(wintypes.HWND,wintypes.LPWSTR,ctypes.c_int)
        @self.callback
        def visit(hwnd,_):
            owner=wintypes.DWORD();self.api.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
            name=ctypes.create_unicode_buffer(64);self.api.GetClassNameW(hwnd,name,64)
            if owner.value==pid and name.value=='prism3d':handles.append(hwnd)
            return True
        self.api.EnumWindows(visit,0)
        return handles[0] if handles else None

    def activate(self,pid):
        if not pid: return False
        matches=[]
        @self.callback
        def visit(hwnd,_):
            owner=wintypes.DWORD()
            self.api.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
            if owner.value==pid and self.api.IsWindowVisible(hwnd): matches.append(hwnd)
            return True
        self.api.EnumWindows(visit,0)
        if not matches: return False
        hwnd=matches[0]
        if self.api.IsIconic(hwnd): self.api.ShowWindow(hwnd,9)
        self.api.SetForegroundWindow(hwnd)
        return self.foreground_pid()==pid

    def notify_active(self,pid,active):
        """Notify input focus without changing the Windows foreground window."""
        handles=[]
        self.api.GetClassNameW.argtypes=(wintypes.HWND,wintypes.LPWSTR,ctypes.c_int)
        @self.callback
        def visit(hwnd,_):
            owner=wintypes.DWORD(); self.api.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
            name=ctypes.create_unicode_buffer(64);self.api.GetClassNameW(hwnd,name,64)
            if owner.value==pid and name.value=='prism3d':handles.append(hwnd)
            return True
        self.api.EnumWindows(visit,0)
        if not handles:return False
        self.api.SendMessageTimeoutW.argtypes=(wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM,wintypes.UINT,wintypes.UINT,ctypes.POINTER(ctypes.c_size_t))
        self.api.SendMessageTimeoutW.restype=ctypes.c_size_t
        result=ctypes.c_size_t()
        message=0x0007 if active else 0x0008 # WM_SETFOCUS / WM_KILLFOCUS
        return bool(self.api.SendMessageTimeoutW(handles[0],message,0,0,2,300,ctypes.byref(result)))
