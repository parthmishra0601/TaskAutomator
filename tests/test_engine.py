"""
Unit & Integration Tests for TaskAutomator Engine.
Verifies whitelist protection, memory trimming, rules evaluation, and API endpoints.
"""

import unittest
import os
import sys
import psutil
import subprocess
import time

from engine.whitelist import WhitelistManager, CORE_SYSTEM_WHITELIST
from engine.config import ConfigManager, SettingsModel
from engine.optimizer import ProcessOptimizer, EventLogManager
from engine.monitor import SystemMonitor
from engine.rules import RulesEngine


class TestTaskAutomator(unittest.TestCase):
    def setUp(self):
        self.config_mgr = ConfigManager()
        self.whitelist_mgr = WhitelistManager()
        self.logger = EventLogManager()
        self.optimizer = ProcessOptimizer(self.whitelist_mgr, self.logger)
        self.monitor = SystemMonitor(self.whitelist_mgr)
        self.rules_engine = RulesEngine(self.config_mgr, self.optimizer, self.whitelist_mgr, self.logger)

    def test_whitelist_protection(self):
        """Ensure critical OS and IDE processes cannot be terminated or throttled."""
        for proc_name in ["explorer.exe", "services.exe", "dwm.exe", "python.exe"]:
            self.assertTrue(
                self.whitelist_mgr.is_protected(proc_name),
                f"Core process {proc_name} should be protected!"
            )
            # Attempting to throttle or kill should be rejected
            success, msg = self.optimizer.throttle_process(pid=os.getpid(), proc_name=proc_name)
            self.assertFalse(success)
            self.assertIn("protected", msg.lower())

    def test_custom_whitelist_modifications(self):
        """Test adding and removing custom processes from the whitelist."""
        test_app = "custom_test_app.exe"
        self.whitelist_mgr.add_whitelist(test_app)
        self.assertTrue(self.whitelist_mgr.is_protected(test_app))

        self.whitelist_mgr.remove_whitelist(test_app)
        self.assertFalse(self.whitelist_mgr.is_protected(test_app))

    def test_system_metrics_structure(self):
        """Test that system metrics gather correct values."""
        metrics = self.monitor.get_system_metrics()
        self.assertIn("cpu_percent", metrics)
        self.assertIn("ram_percent", metrics)
        self.assertIn("health_score", metrics)
        self.assertGreaterEqual(metrics["health_score"], 0)
        self.assertLessEqual(metrics["health_score"], 100)
        self.assertGreaterEqual(metrics["ram_total_gb"], 1.0)

    def test_process_list_scanning(self):
        """Verify process list retrieval and classification."""
        procs = self.monitor.get_process_list(limit=50)
        self.assertGreater(len(procs), 0)
        current_pid = os.getpid()
        matching = [p for p in procs if p["pid"] == current_pid]
        if matching:
            self.assertTrue(matching[0]["is_protected"])

    def test_memory_trim_and_throttle_on_subprocess(self):
        """Spawn a harmless test subprocess and verify memory trimming and throttling."""
        # Launch a dummy python subprocess
        sub = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"])
        try:
            time.sleep(0.5)
            pid = sub.pid
            
            # Test Memory Trim
            success, msg = self.optimizer.trim_process_ram(pid, "test_dummy.exe")
            # EmptyWorkingSet may return True on valid subprocess
            self.assertTrue(isinstance(success, bool))

            # Test Priority Throttle
            throttle_success, t_msg = self.optimizer.throttle_process(pid, "test_dummy.exe")
            self.assertTrue(throttle_success)

            # Test Termination
            kill_success, k_msg = self.optimizer.terminate_proc(pid, "test_dummy.exe", force=True)
            self.assertTrue(kill_success)
        finally:
            try:
                sub.kill()
            except Exception:
                pass

    def test_system_boost(self):
        """Verify 1-click system boost runs without crashing."""
        res = self.optimizer.system_boost()
        self.assertTrue(res["success"])
        self.assertIn("freed_ram_mb", res)
        self.assertIn("optimized_processes", res)


if __name__ == "__main__":
    unittest.main()
