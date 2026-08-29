"""
Optimization and remediation engine for TaskAutomator.
Applies graduated mitigations: RAM trimming, Priority throttling,
Process suspension, and Safe termination.
"""

import time
import datetime
import os
import subprocess
import tempfile
from pathlib import Path
import psutil
from typing import Dict, Any, List, Optional, Tuple
from .win32_utils import (
    trim_process_memory,
    set_process_priority_idle,
    suspend_process,
    resume_process,
    send_graceful_close,
    is_windows,
    system_restart,
    system_shutdown,
    system_sleep
)
from .whitelist import WhitelistManager


class EventLogManager:
    def __init__(self, max_entries: int = 150):
        self.max_entries = max_entries
        self.events: List[Dict[str, Any]] = []

    def add_event(self, event_type: str, message: str, pid: Optional[int] = None, 
                  proc_name: Optional[str] = None, severity: str = "info", metric: Optional[str] = None):
        entry = {
            "id": f"evt-{int(time.time() * 1000)}-{len(self.events)}",
            "timestamp": datetime.datetime.now().strftime("%H:%M:%S"),
            "iso_time": datetime.datetime.now().isoformat(),
            "event_type": event_type, # 'RAM_TRIM', 'THROTTLE', 'SUSPEND', 'KILL', 'HANG_DETECTED', 'SYSTEM_BOOST', 'AUTO_ACTION'
            "message": message,
            "pid": pid,
            "proc_name": proc_name,
            "severity": severity, # 'info', 'warning', 'critical', 'success'
            "metric": metric
        }
        self.events.insert(0, entry)
        if len(self.events) > self.max_entries:
            self.events.pop()
        return entry

    def get_events(self, limit: int = 50) -> List[Dict[str, Any]]:
        return self.events[:limit]


class ProcessOptimizer:
    def __init__(self, whitelist_mgr: WhitelistManager, event_logger: EventLogManager):
        self.whitelist_mgr = whitelist_mgr
        self.logger = event_logger
        self.action_history: Dict[int, float] = {}  # pid -> last action timestamp to prevent hammering

    def trim_process_ram(self, pid: int, proc_name: Optional[str] = None) -> Tuple[bool, str]:
        """Trims working set memory for a given process."""
        try:
            p = psutil.Process(pid)
            name = p.name()
            if self.whitelist_mgr.is_protected(name, pid):
                return False, f"Cannot trim protected system process ({name})"
            mem_before = p.memory_info().rss / (1024 * 1024)
            
            success, msg = trim_process_memory(pid)
            if success:
                time.sleep(0.05)
                try:
                    mem_after = p.memory_info().rss / (1024 * 1024)
                    diff = max(0.0, mem_before - mem_after)
                    summary = f"Trimmed {diff:.1f} MB from {name} (PID: {pid})"
                    self.logger.add_event(
                        event_type="RAM_TRIM",
                        message=summary,
                        pid=pid,
                        proc_name=name,
                        severity="success",
                        metric=f"-{diff:.1f} MB"
                    )
                    return True, summary
                except Exception:
                    return True, f"Trimmed memory for {name}"
            if "Error: 5" in msg or "Could not open process handle" in msg:
                skipped = f"Skipped {name}: Windows denied access to its memory (the process was not changed)"
                self.logger.add_event("RAM_TRIM_SKIPPED", skipped, pid=pid, proc_name=name, severity="info")
                return False, skipped
            return False, msg
        except (psutil.NoSuchProcess, psutil.AccessDenied) as e:
            return False, f"Process {pid} error: {e}"

    def throttle_process(self, pid: int, proc_name: Optional[str] = None) -> Tuple[bool, str]:
        """Lowers process CPU priority to IDLE."""
        if self.whitelist_mgr.is_protected(proc_name or "", pid):
            return False, f"Cannot throttle protected system process ({proc_name})"

        try:
            p = psutil.Process(pid)
            name = proc_name or p.name()
            
            # Using psutil + win32
            if is_windows:
                p.nice(psutil.IDLE_PRIORITY_CLASS)
            else:
                p.nice(19)
                
            summary = f"Throttled {name} (PID: {pid}) priority to IDLE"
            self.logger.add_event(
                event_type="THROTTLE",
                message=summary,
                pid=pid,
                proc_name=name,
                severity="warning"
            )
            return True, summary
        except Exception as e:
            return False, str(e)

    def suspend_proc(self, pid: int, proc_name: Optional[str] = None) -> Tuple[bool, str]:
        """Pauses/suspends process execution."""
        if self.whitelist_mgr.is_protected(proc_name or "", pid):
            return False, f"Cannot suspend protected process ({proc_name})"

        try:
            p = psutil.Process(pid)
            name = proc_name or p.name()
            p.suspend()
            summary = f"Suspended process {name} (PID: {pid})"
            self.logger.add_event(
                event_type="SUSPEND",
                message=summary,
                pid=pid,
                proc_name=name,
                severity="warning"
            )
            return True, summary
        except Exception as e:
            return False, str(e)

    def resume_proc(self, pid: int, proc_name: Optional[str] = None) -> Tuple[bool, str]:
        """Resumes a previously suspended process."""
        try:
            p = psutil.Process(pid)
            name = proc_name or p.name()
            p.resume()
            summary = f"Resumed process {name} (PID: {pid})"
            self.logger.add_event(
                event_type="RESUME",
                message=summary,
                pid=pid,
                proc_name=name,
                severity="info"
            )
            return True, summary
        except Exception as e:
            return False, str(e)

    def terminate_proc(self, pid: int, proc_name: Optional[str] = None, force: bool = False) -> Tuple[bool, str]:
        """Gracefully or forcefully closes a process."""
        try:
            p = psutil.Process(pid)
            actual_name = p.name()
            name = actual_name
            # The watchdog itself remains protected by PID. A separate Python
            # child process may be a user workload, so do not inherit the
            # runtime's broad interpreter-name protection.
            protected = self.whitelist_mgr.is_protected(name, pid)
            if actual_name.casefold() == "python.exe" and pid != os.getpid():
                protected = self.whitelist_mgr.is_protected(name)
                protected = protected and name.casefold() != "python.exe"
            if protected:
                return False, f"Cannot terminate protected system process ({name})"

            if not force and is_windows:
                # Try sending graceful WM_CLOSE first
                send_graceful_close(pid)
                # Wait briefly
                try:
                    p.wait(timeout=1.2)
                    summary = f"Gracefully closed {name} (PID: {pid})"
                    self.logger.add_event("KILL", summary, pid=pid, proc_name=name, severity="critical")
                    return True, summary
                except psutil.TimeoutExpired:
                    pass

            # Force terminate
            p.kill()
            try:
                p.wait(timeout=2.0)
            except psutil.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(pid), "/T", "/F"],
                        check=False,
                        capture_output=True,
                        text=True,
                    )
                    try:
                        p.wait(timeout=2.0)
                    except psutil.TimeoutExpired:
                        message = f"Could not confirm termination of {name} (PID: {pid})"
                        self.logger.add_event("KILL_FAILED", message, pid=pid, proc_name=name, severity="critical")
                        return False, message
            summary = f"Terminated {name} (PID: {pid})"
            self.logger.add_event("KILL", summary, pid=pid, proc_name=name, severity="critical")
            return True, summary
        except psutil.NoSuchProcess:
            return True, f"Process {pid} already exited"
        except Exception as e:
            return False, f"Failed to terminate: {e}"

    def system_boost(self, foreground_pid: Optional[int] = None) -> Dict[str, Any]:
        """
        Executes a 1-click system RAM purge and optimizer:
        - Trims working sets across all non-protected, background processes.
        - Returns total memory freed and count of optimized processes.
        """
        initial_virtual_mem = psutil.virtual_memory()
        optimized_count = 0
        failed_count = 0
        
        for proc in psutil.process_iter(['pid', 'name', 'memory_info']):
            try:
                pid = proc.info['pid']
                name = proc.info['name']
                
                # Don't trim current foreground app or self
                if pid == foreground_pid or self.whitelist_mgr.is_protected(name, pid):
                    continue
                
                # Check memory size (only trim processes using > 15 MB)
                rss_mb = proc.info['memory_info'].rss / (1024 * 1024) if proc.info['memory_info'] else 0
                if rss_mb > 15:
                    success, _ = trim_process_memory(pid)
                    if success:
                        optimized_count += 1
                    else:
                        failed_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        time.sleep(0.2)
        after_virtual_mem = psutil.virtual_memory()
        freed_mb = max(0.0, (after_virtual_mem.available - initial_virtual_mem.available) / (1024 * 1024))
        
        result_msg = f"System Boost completed: Optimized {optimized_count} processes, freed ~{freed_mb:.1f} MB RAM."
        self.logger.add_event(
            event_type="SYSTEM_BOOST",
            message=result_msg,
            severity="success",
            metric=f"+{freed_mb:.1f} MB Available"
        )
        
        return {
            "success": True,
            "optimized_processes": optimized_count,
            "freed_ram_mb": round(freed_mb, 1),
            "ram_used_percent": after_virtual_mem.percent,
            "message": result_msg
        }

    def cleanup_temporary_files(self, minimum_age_hours: int = 24) -> Dict[str, Any]:
        """Remove stale files from the current user's system temp directory."""
        cutoff = time.time() - (minimum_age_hours * 3600)
        temp_paths = {Path(tempfile.gettempdir())}
        if os.name == "nt":
            local_app_data = os.getenv("LOCALAPPDATA")
            if local_app_data:
                local_path = Path(local_app_data)
                temp_paths.update({
                    local_path / "Temp",
                    local_path / "Microsoft" / "Windows" / "INetCache",
                    local_path / "D3DSCache",
                })
        else:
            temp_paths.add(Path.home() / ".cache")

        deleted_files = 0
        freed_bytes = 0
        for temp_path in temp_paths:
            if not temp_path.is_dir():
                continue
            for path in temp_path.rglob("*"):
                try:
                    if path.is_file() and path.stat().st_mtime < cutoff:
                        size = path.stat().st_size
                        path.unlink()
                        deleted_files += 1
                        freed_bytes += size
                except (OSError, PermissionError):
                    continue

        freed_mb = round(freed_bytes / (1024 * 1024), 1)
        message = f"Temporary cleanup removed {deleted_files} stale files and freed ~{freed_mb:.1f} MB."
        self.logger.add_event("DISK_CLEANUP", message, severity="success", metric=f"+{freed_mb:.1f} MB"
        )
        return {"success": True, "deleted_files": deleted_files, "freed_mb": freed_mb, "message": message}

    def system_restart(self) -> Tuple[bool, str]:
        self.logger.add_event("POWER", "System restart requested", severity="critical")
        return system_restart()

    def system_shutdown(self) -> Tuple[bool, str]:
        self.logger.add_event("POWER", "System shutdown requested", severity="critical")
        return system_shutdown()

    def system_sleep(self) -> Tuple[bool, str]:
        self.logger.add_event("POWER", "System sleep requested", severity="warning")
        return system_sleep()
