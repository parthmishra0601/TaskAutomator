"""
Rules and Auto-Pilot engine for TaskAutomator.
Evaluates continuous telemetry, detects runaway anomalies, and triggers
graduated mitigations safely based on configured thresholds.
"""

import time
from typing import Dict, Any, List, Optional
from .config import ConfigManager, SettingsModel
from .optimizer import ProcessOptimizer, EventLogManager
from .whitelist import WhitelistManager


class RulesEngine:
    def __init__(self, config_mgr: ConfigManager, optimizer: ProcessOptimizer, 
                 whitelist_mgr: WhitelistManager, logger: EventLogManager):
        self.config_mgr = config_mgr
        self.optimizer = optimizer
        self.whitelist_mgr = whitelist_mgr
        self.logger = logger
        
        # State tracking for sustained overload detection
        self.high_cpu_start_time: Optional[float] = None
        self.high_ram_start_time: Optional[float] = None
        self.pid_high_cpu_times: Dict[int, float] = {} # pid -> start_time
        self.pid_action_cooldown: Dict[int, float] = {} # pid -> last action time
        self.last_system_boost_time: float = 0.0
        self.last_disk_cleanup_time: float = 0.0

    def evaluate_and_remediate(self, metrics: Dict[str, Any], processes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Main rules evaluation loop called on every monitor tick.
        Returns a list of actions executed or alerts generated.
        """
        settings = self.config_mgr.settings
        actions_taken = []
        now = time.time()

        # Clean up stale cooldown entries
        self.pid_action_cooldown = {
            pid: t for pid, t in self.pid_action_cooldown.items() if now - t < 120
        }

        # Track sustained total CPU pressure separately from individual hogs.
        # A short spike should not trigger a system-wide cleanup.
        cpu_percent = metrics.get("cpu_percent", 0.0)
        if cpu_percent >= settings.cpu_high_threshold:
            if self.high_cpu_start_time is None:
                self.high_cpu_start_time = now
        else:
            self.high_cpu_start_time = None

        # ----------------------------------------------------
        # Rule 1: Detect Hung / Unresponsive Applications
        # ----------------------------------------------------
        for proc in processes:
            pid = proc["pid"]
            name = proc["name"]
            
            if proc.get("is_hung"):
                # Report event immediately if not already alerted
                if pid not in self.pid_action_cooldown:
                    self.logger.add_event(
                        event_type="HANG_DETECTED",
                        message=f"Application '{name}' (PID: {pid}) has become unresponsive/frozen",
                        pid=pid,
                        proc_name=name,
                        severity="critical"
                    )
                    
                    if settings.auto_pilot and settings.auto_kill_hung_apps:
                        if not self.whitelist_mgr.is_protected(name, pid):
                            success, msg = self.optimizer.terminate_proc(pid, name, force=False)
                            self.pid_action_cooldown[pid] = now
                            actions_taken.append({"type": "AUTO_KILL_HUNG", "pid": pid, "name": name, "message": msg})
                    else:
                        self.pid_action_cooldown[pid] = now

        # ----------------------------------------------------
        # Rule 2: Runaway Single Process CPU Hog
        # ----------------------------------------------------
        current_pids = set()
        for proc in processes:
            pid = proc["pid"]
            name = proc["name"]
            cpu = proc["cpu_percent"]
            is_protected = proc.get("is_protected", False)
            is_fg = proc.get("is_foreground", False)
            current_pids.add(pid)

            # Ignore protected processes or current user-focused window
            if is_protected or is_fg:
                continue

            if cpu >= settings.process_cpu_threshold:
                if pid not in self.pid_high_cpu_times:
                    self.pid_high_cpu_times[pid] = now
                elif now - self.pid_high_cpu_times[pid] >= settings.high_load_sustain_seconds:
                    # Sustained CPU hog detected!
                    if pid not in self.pid_action_cooldown:
                        if settings.auto_pilot and settings.auto_throttle_priority:
                            success, msg = self.optimizer.throttle_process(pid, name)
                            if success:
                                self.pid_action_cooldown[pid] = now
                                actions_taken.append({"type": "AUTO_THROTTLE", "pid": pid, "name": name, "message": msg})
                        else:
                            self.logger.add_event(
                                event_type="HIGH_LOAD_ALERT",
                                message=f"Background process '{name}' (PID: {pid}) is consuming {cpu}% CPU continuously",
                                pid=pid,
                                proc_name=name,
                                severity="warning",
                                metric=f"{cpu}% CPU"
                            )
                            self.pid_action_cooldown[pid] = now
            else:
                self.pid_high_cpu_times.pop(pid, None)

        # Clean dead PIDs from tracker
        self.pid_high_cpu_times = {
            pid: t for pid, t in self.pid_high_cpu_times.items() if pid in current_pids
        }

        # ----------------------------------------------------
        # Rule 3: High System RAM Pressure & Memory Leak Relief
        # ----------------------------------------------------
        ram_percent = metrics.get("ram_percent", 0.0)
        if ram_percent >= settings.ram_high_threshold:
            if not self.high_ram_start_time:
                self.high_ram_start_time = now
            elif now - self.high_ram_start_time >= 4: # Persisted for 4 seconds
                # Check if we did a boost recently (cooldown: 45s)
                if now - self.last_system_boost_time >= 45:
                    if settings.auto_pilot and settings.auto_trim_ram:
                        # Auto-trim top memory consumers in background
                        foreground_pid = next(
                            (proc["pid"] for proc in processes if proc.get("is_foreground")),
                            None,
                        )
                        boost_res = self.optimizer.system_boost(foreground_pid=foreground_pid)
                        self.last_system_boost_time = now
                        actions_taken.append({"type": "AUTO_RAM_BOOST", "data": boost_res})
                    else:
                        self.logger.add_event(
                            event_type="RAM_PRESSURE",
                            message=f"System RAM is critically high at {ram_percent}%",
                            severity="critical",
                            metric=f"{ram_percent}% RAM"
                        )
                        self.last_system_boost_time = now
        else:
            self.high_ram_start_time = None

        # Rule 3a: Recover from sustained total CPU pressure.
        if (
            settings.auto_pilot
            and settings.auto_trim_ram
            and self.high_cpu_start_time is not None
            and now - self.high_cpu_start_time >= settings.high_load_sustain_seconds
            and now - self.last_system_boost_time >= 45
        ):
            foreground_pid = next(
                (proc["pid"] for proc in processes if proc.get("is_foreground")),
                None,
            )
            boost_res = self.optimizer.system_boost(foreground_pid=foreground_pid)
            self.last_system_boost_time = now
            actions_taken.append({"type": "AUTO_CPU_RECOVERY", "data": boost_res})

        # Rule 3b: Free only stale temporary files when the system drive is full.
        disk_percent = metrics.get("disk_percent", 0.0)
        if (
            settings.auto_pilot
            and settings.auto_cleanup_temp
            and disk_percent >= settings.disk_cleanup_threshold
            and now - self.last_disk_cleanup_time >= 600
        ):
            cleanup_result = self.optimizer.cleanup_temporary_files()
            self.last_disk_cleanup_time = now
            actions_taken.append({"type": "AUTO_DISK_CLEANUP", "data": cleanup_result})

        # ----------------------------------------------------
        # Rule 4: Bloatware / Background Telemetry Suspension
        # ----------------------------------------------------
        if settings.auto_pilot and settings.auto_suspend_bloatware:
            for proc in processes:
                pid = proc["pid"]
                name = proc["name"]
                if proc.get("is_bloatware") and not proc.get("is_protected"):
                    if pid not in self.pid_action_cooldown:
                        success, msg = self.optimizer.suspend_proc(pid, name)
                        if success:
                            self.pid_action_cooldown[pid] = now
                            actions_taken.append({"type": "AUTO_SUSPEND_BLOAT", "pid": pid, "name": name, "message": msg})

        # ----------------------------------------------------
        # Rule 5: Critical System Hang/Slowdown Protection
        # ----------------------------------------------------
        health_score = metrics.get("health_score", 100)
        if health_score < settings.health_kill_threshold and settings.auto_pilot and settings.auto_kill_bloatware:
            if now - self.last_system_boost_time >= 30: # Limit frequency
                self.logger.add_event(
                    event_type="CRITICAL_HEALTH",
                    message=f"System health is below the cleanup threshold ({health_score} < {settings.health_kill_threshold}). Reviewing known unnecessary background processes.",
                    severity="critical"
                )
                for proc in processes:
                    pid = proc["pid"]
                    name = proc["name"]
                    foreground_allowed = settings.allow_foreground_termination or not proc.get("is_foreground")
                    if not proc.get("is_protected") and foreground_allowed:
                        # A low health score is not evidence that an arbitrary
                        # background process is safe to kill. Restrict cleanup
                        # to known unnecessary background processes.
                        if proc.get("is_bloatware"):
                            if pid not in self.pid_action_cooldown:
                                success, msg = self.optimizer.terminate_proc(pid, name, force=True)
                                self.pid_action_cooldown[pid] = now
                                if success:
                                    actions_taken.append({"type": "AUTO_KILL_SLOWDOWN", "pid": pid, "name": name, "message": msg})
                self.last_system_boost_time = now

        return actions_taken
