"""
System and Process Performance Monitoring Engine for TaskAutomator.
Gathers real-time telemetry on CPU, RAM, Disk I/O, individual processes,
foreground focus, and detects hung/frozen applications.
"""

import time
import os
import psutil
from typing import Dict, Any, List, Optional
from .win32_utils import get_foreground_process_id, get_all_hung_pids
from .whitelist import WhitelistManager


class SystemMonitor:
    def __init__(self, whitelist_mgr: WhitelistManager, sample_interval: float = 1.0):
        self.whitelist_mgr = whitelist_mgr
        self._last_disk_io = None
        self._last_disk_time = None
        self.cpu_history: List[float] = []
        self.ram_history: List[float] = []
        self.max_history_len = 30
        
        self.cpu_sample_interval = max(0.5, sample_interval)

    def get_system_metrics(self) -> Dict[str, Any]:
        """Calculates global hardware and OS performance metrics."""
        # Use one shared sampling window. Sampling total and per-core CPU in
        # separate calls makes the dashboard appear to disagree with itself.
        cpu_cores = psutil.cpu_percent(percpu=True, interval=self.cpu_sample_interval)
        cpu_pct = sum(cpu_cores) / len(cpu_cores) if cpu_cores else 0.0
        
        mem = psutil.virtual_memory()
        swap = psutil.swap_memory()
        
        # Disk Usage & I/O Rate
        disk = psutil.disk_usage(os.path.abspath(os.sep))
        curr_time = time.time()
        curr_disk_io = psutil.disk_io_counters()
        
        read_speed_mb = 0.0
        write_speed_mb = 0.0
        if self._last_disk_io and self._last_disk_time:
            dt = curr_time - self._last_disk_time
            if dt > 0:
                read_speed_mb = (curr_disk_io.read_bytes - self._last_disk_io.read_bytes) / (1024 * 1024 * dt)
                write_speed_mb = (curr_disk_io.write_bytes - self._last_disk_io.write_bytes) / (1024 * 1024 * dt)
                
        self._last_disk_io = curr_disk_io
        self._last_disk_time = curr_time

        # Battery if available
        battery = psutil.sensors_battery()
        battery_info = None
        if battery:
            battery_info = {
                "percent": round(battery.percent, 1),
                "power_plugged": battery.power_plugged,
                "secsleft": battery.secsleft if battery.secsleft != psutil.POWER_TIME_UNLIMITED else -1
            }

        # Track short history for trends
        self.cpu_history.append(cpu_pct)
        self.ram_history.append(mem.percent)
        if len(self.cpu_history) > self.max_history_len:
            self.cpu_history.pop(0)
        if len(self.ram_history) > self.max_history_len:
            self.ram_history.pop(0)

        # Normalize each resource against its usable range so elevated load is
        # visible even when it has not reached the emergency threshold.
        cpu_stress = max(0.0, (cpu_pct - 20.0) / 80.0)
        ram_stress = max(0.0, (mem.percent - 50.0) / 50.0)
        swap_stress = swap.percent / 100.0
        disk_stress = disk.percent / 100.0
        health_penalty = (cpu_stress * 40.0) + (ram_stress * 40.0) + (swap_stress * 10.0) + (disk_stress * 10.0)
        health_score = max(0, min(100, int(round(100 - health_penalty))))

        return {
            "cpu_percent": round(cpu_pct, 1),
            "cpu_cores": [round(c, 1) for c in cpu_cores],
            "ram_total_gb": round(mem.total / (1024 ** 3), 2),
            "ram_used_gb": round(mem.used / (1024 ** 3), 2),
            "ram_available_gb": round(mem.available / (1024 ** 3), 2),
            "ram_percent": round(mem.percent, 1),
            "swap_percent": round(swap.percent, 1),
            "disk_percent": round(disk.percent, 1),
            "disk_read_mb_s": round(read_speed_mb, 2),
            "disk_write_mb_s": round(write_speed_mb, 2),
            "battery": battery_info,
            "health_score": health_score,
            "cpu_history": self.cpu_history,
            "ram_history": self.ram_history
        }

    def get_process_list(self, limit: int = 150) -> List[Dict[str, Any]]:
        """
        Scans running processes, flags hung/unresponsive tasks, classifies status,
        and annotates memory and CPU usage.
        """
        foreground_pid = get_foreground_process_id()
        hung_pids = get_all_hung_pids()
        logical_cpu_count = psutil.cpu_count() or 1
        processes = []

        # Iterate processes
        for proc in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_info', 'memory_percent', 'status', 'num_threads', 'create_time']):
            try:
                info = proc.info
                pid = info['pid']
                name = info['name'] or "Unknown"
                
                # Check memory
                mem_rss = info['memory_info'].rss / (1024 * 1024) if info['memory_info'] else 0
                # psutil reports process CPU as a percentage of one logical
                # core. Normalize it to the whole machine, like Task Manager.
                cpu = (info['cpu_percent'] or 0.0) / logical_cpu_count
                
                # Categorization & Protection Checks
                is_protected = self.whitelist_mgr.is_protected(name, pid)
                is_bloat = self.whitelist_mgr.is_blacklisted(name)
                is_fg = (pid == foreground_pid)
                is_hung = (pid in hung_pids) and not is_protected

                # Determine high-level category tag
                if is_hung:
                    category = "Hung / Frozen"
                elif is_protected:
                    category = "System / Protected"
                elif is_fg:
                    category = "Active Foreground"
                elif is_bloat:
                    category = "Bloat / Telemetry"
                elif cpu > 25.0 or mem_rss > 1000.0:
                    category = "High Resource"
                else:
                    category = "Background"

                processes.append({
                    "pid": pid,
                    "name": name,
                    "cpu_percent": round(cpu, 1),
                    "memory_mb": round(mem_rss, 1),
                    "memory_percent": round(info['memory_percent'] or 0.0, 1),
                    "threads": info['num_threads'] or 1,
                    "status": info['status'],
                    "is_foreground": is_fg,
                    "is_hung": is_hung,
                    "is_protected": is_protected,
                    "is_bloatware": is_bloat,
                    "category": category
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        # Sort by resource impact (combination of CPU and Memory)
        processes.sort(key=lambda x: (x['is_hung'], x['cpu_percent'] * 2 + (x['memory_mb'] / 100)), reverse=True)
        return processes[:limit]
