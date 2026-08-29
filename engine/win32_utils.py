"""
Native Windows API utilities using ctypes for process inspection,
hang detection, memory trimming, and priority adjustments.
"""

import sys
import ctypes
import subprocess
from ctypes import wintypes
from typing import List, Dict, Optional, Tuple, Set

# Windows Constants
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_SET_QUOTA = 0x0100
PROCESS_SET_INFORMATION = 0x0200
PROCESS_TERMINATE = 0x0001
PROCESS_SUSPEND_RESUME = 0x0800
PROCESS_ALL_ACCESS = 0x1F0FFF

IDLE_PRIORITY_CLASS = 0x00000040
BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
NORMAL_PRIORITY_CLASS = 0x00000020
ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
HIGH_PRIORITY_CLASS = 0x00000080

WM_CLOSE = 0x0010
WM_QUIT = 0x0012
SMTO_ABORTIFHUNG = 0x0002

is_windows = sys.platform == "win32"

if is_windows:
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    psapi = ctypes.windll.psapi
    ntdll = ctypes.windll.ntdll
else:
    user32 = None
    kernel32 = None
    psapi = None
    ntdll = None


def get_foreground_process_id() -> Optional[int]:
    """Returns the Process ID of the currently active/focused window on Windows."""
    if not is_windows or not user32:
        return None
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value
    except Exception:
        return None


def get_all_window_pids() -> Dict[int, List[int]]:
    """Returns mapping of PID -> list of HWNDs in a single fast pass."""
    if not is_windows or not user32:
        return {}
    
    pid_to_hwnds: Dict[int, List[int]] = {}
    
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    
    def enum_windows_callback(hwnd, lparam):
        if user32.IsWindowVisible(hwnd):
            curr_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(curr_pid))
            pid_val = curr_pid.value
            if pid_val > 0:
                if pid_val not in pid_to_hwnds:
                    pid_to_hwnds[pid_val] = []
                pid_to_hwnds[pid_val].append(hwnd)
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(enum_windows_callback), 0)
    except Exception:
        pass
    return pid_to_hwnds


def get_all_hung_pids() -> Set[int]:
    """Returns set of all PIDs that have an unresponsive/hung window."""
    if not is_windows or not user32:
        return set()
    
    hung_pids = set()
    pid_to_hwnds = get_all_window_pids()
    for pid, hwnds in pid_to_hwnds.items():
        for hwnd in hwnds:
            try:
                if user32.IsHungAppWindow(hwnd):
                    hung_pids.add(pid)
                    break
            except Exception:
                pass
    return hung_pids


def get_process_windows(pid: int) -> List[int]:
    """Returns list of HWND window handles belonging to a process ID."""
    all_map = get_all_window_pids()
    return all_map.get(pid, [])


def is_process_hung(pid: int) -> bool:
    """Checks whether process has a hung window."""
    if not is_windows or not user32:
        return False
    hwnds = get_process_windows(pid)
    for hwnd in hwnds:
        try:
            if user32.IsHungAppWindow(hwnd):
                return True
        except Exception:
            pass
    return False


def trim_process_memory(pid: int) -> Tuple[bool, str]:
    """
    Releases unused pages from working set back to available RAM using EmptyWorkingSet.
    Safe and doesn't terminate or alter execution state.
    """
    if not is_windows or not psapi or not kernel32:
        return False, "Not running on Windows"
    
    handle = None
    try:
        handle = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION, False, pid)
        if not handle:
            # Try limited info if elevated
            handle = kernel32.OpenProcess(PROCESS_ALL_ACCESS, False, pid)
        if not handle:
            return False, f"Could not open process handle (PID: {pid}, Error: {ctypes.GetLastError()})"
        
        success = psapi.EmptyWorkingSet(handle)
        if success:
            return True, f"Working set memory trimmed successfully for PID {pid}"
        else:
            return False, f"EmptyWorkingSet failed (Error: {ctypes.GetLastError()})"
    except Exception as e:
        return False, str(e)
    finally:
        if handle:
            kernel32.CloseHandle(handle)


def set_process_priority_idle(pid: int) -> Tuple[bool, str]:
    """Sets process priority class to IDLE so background tasks don't starve foreground apps."""
    if not is_windows or not kernel32:
        return False, "Not running on Windows"
    
    handle = None
    try:
        handle = kernel32.OpenProcess(PROCESS_SET_INFORMATION, False, pid)
        if not handle:
            return False, f"Could not open process for priority update (Error: {ctypes.GetLastError()})"
        
        success = kernel32.SetPriorityClass(handle, IDLE_PRIORITY_CLASS)
        if success:
            return True, f"Priority lowered to IDLE for PID {pid}"
        else:
            return False, f"Failed to set priority (Error: {ctypes.GetLastError()})"
    except Exception as e:
        return False, str(e)
    finally:
        if handle:
            kernel32.CloseHandle(handle)


def suspend_process(pid: int) -> Tuple[bool, str]:
    """Suspends process execution threads via ntdll.NtSuspendProcess."""
    if not is_windows or not ntdll or not kernel32:
        return False, "Not running on Windows"
    
    handle = None
    try:
        handle = kernel32.OpenProcess(PROCESS_SUSPEND_RESUME, False, pid)
        if not handle:
            return False, f"Cannot open process for suspension (Error: {ctypes.GetLastError()})"
        
        status = ntdll.NtSuspendProcess(handle)
        if status == 0:
            return True, f"Process {pid} suspended"
        return False, f"NtSuspendProcess returned status {status}"
    except Exception as e:
        return False, str(e)
    finally:
        if handle:
            kernel32.CloseHandle(handle)


def resume_process(pid: int) -> Tuple[bool, str]:
    """Resumes suspended process threads via ntdll.NtResumeProcess."""
    if not is_windows or not ntdll or not kernel32:
        return False, "Not running on Windows"
    
    handle = None
    try:
        handle = kernel32.OpenProcess(PROCESS_SUSPEND_RESUME, False, pid)
        if not handle:
            return False, f"Cannot open process for resume (Error: {ctypes.GetLastError()})"
        
        status = ntdll.NtResumeProcess(handle)
        if status == 0:
            return True, f"Process {pid} resumed"
        return False, f"NtResumeProcess returned status {status}"
    except Exception as e:
        return False, str(e)
    finally:
        if handle:
            kernel32.CloseHandle(handle)


def send_graceful_close(pid: int) -> Tuple[bool, str]:
    """Sends WM_CLOSE message to top level windows of process."""
    if not is_windows or not user32:
        return False, "Not running on Windows"
    
    hwnds = get_process_windows(pid)
    if not hwnds:
        return False, "No window handles found for process"
    
    closed_any = False
    for hwnd in hwnds:
        try:
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            closed_any = True
        except Exception:
            pass
            
    if closed_any:
        return True, f"Sent graceful close (WM_CLOSE) to {len(hwnds)} windows of PID {pid}"
    return False, "Failed to send WM_CLOSE"

def system_restart() -> Tuple[bool, str]:
    """Initiates a system restart."""
    import os
    if not is_windows:
        return False, "Not running on Windows"
    try:
        subprocess.run(["shutdown", "/r", "/t", "1", "/f"], check=True, capture_output=True, text=True)
        return True, "System restart initiated"
    except Exception as e:
        return False, str(e)

def system_shutdown() -> Tuple[bool, str]:
    """Initiates a system shutdown."""
    import os
    if not is_windows:
        return False, "Not running on Windows"
    try:
        subprocess.run(["shutdown", "/s", "/t", "1", "/f"], check=True, capture_output=True, text=True)
        return True, "System shutdown initiated"
    except Exception as e:
        return False, str(e)

def system_sleep() -> Tuple[bool, str]:
    """Initiates system sleep/hibernate."""
    import os
    if not is_windows:
        return False, "Not running on Windows"
    try:
        # Requires powrprof.dll SetSuspendState
        ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
        return True, "System sleep initiated"
    except Exception as e:
        # Fallback using rundll32
        try:
            subprocess.run(
                ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
                check=True,
                capture_output=True,
                text=True,
            )
            return True, "System sleep initiated"
        except Exception as e2:
            return False, str(e2)
