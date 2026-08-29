"""
Configuration management for TaskAutomator settings, thresholds, and operational modes.
"""

import os
import json
import sys
from pydantic import BaseModel, Field
from typing import List

if getattr(sys, "frozen", False):
    CONFIG_FILE_PATH = os.path.join(os.path.dirname(sys.executable), "config.json")
else:
    CONFIG_FILE_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.json")


class SettingsModel(BaseModel):
    # Operating Modes
    auto_pilot: bool = Field(default=True, description="Automatically take corrective actions when thresholds are exceeded")
    action_mode: str = Field(default="safe_graduated", description="Action policy: 'safe_graduated' (trim & throttle first), 'aggressive' (terminate bloat/hung), 'notify_only'")
    
    # Thresholds
    cpu_high_threshold: float = Field(default=85.0, description="CPU usage % threshold triggering system alert")
    ram_high_threshold: float = Field(default=85.0, description="RAM usage % threshold triggering memory optimization")
    process_cpu_threshold: float = Field(default=50.0, description="Single process CPU % considered a runaway hog")
    process_ram_threshold_mb: float = Field(default=1500.0, description="Single process RAM usage (MB) considered excessive")
    high_load_sustain_seconds: int = Field(default=6, description="Seconds high load must persist before automated action")
    health_kill_threshold: float = Field(default=80.0, description="Health score below which known unnecessary background processes may be closed")
    
    # Enabled Auto-Remediations
    auto_trim_ram: bool = Field(default=True, description="Flush process working sets during high RAM pressure")
    auto_cleanup_temp: bool = Field(default=True, description="Remove stale temporary files when disk usage is high")
    disk_cleanup_threshold: float = Field(default=90.0, description="Disk usage percentage that triggers temporary-file cleanup")
    auto_throttle_priority: bool = Field(default=True, description="Lower background CPU hog priority to IDLE")
    auto_kill_hung_apps: bool = Field(default=True, description="Close or kill unresponsive windows")
    auto_kill_bloatware: bool = Field(default=True, description="Terminate known unnecessary background processes under sustained critical load")
    allow_foreground_termination: bool = Field(default=False, description="Allow known unnecessary foreground processes to be closed during health-triggered cleanup")
    auto_suspend_bloatware: bool = Field(default=False, description="Pause known bloatware threads during gaming/high-load")
    
    # General
    monitor_interval: float = Field(default=1.5, description="Polling interval in seconds")
    desktop_notifications: bool = Field(default=True, description="Show desktop toast alerts for mitigations")
    power_actions_enabled: bool = Field(default=False, description="Allow restart, shutdown, and sleep actions")
    
    # Lists
    whitelist: List[str] = Field(default_factory=list)
    blacklist: List[str] = Field(default_factory=list)


class ConfigManager:
    def __init__(self, filepath: str = CONFIG_FILE_PATH):
        self.filepath = filepath
        self.settings = SettingsModel()
        self.load()

    def load(self) -> SettingsModel:
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.settings = SettingsModel(**data)
            except Exception:
                pass
        return self.settings

    def save(self, updated_settings: SettingsModel) -> bool:
        self.settings = updated_settings
        try:
            with open(self.filepath, "w", encoding="utf-8") as f:
                f.write(self.settings.model_dump_json(indent=2))
            return True
        except Exception:
            return False

    def update(self, partial_dict: dict) -> SettingsModel:
        current = self.settings.model_dump()
        current.update(partial_dict)
        self.settings = SettingsModel(**current)
        self.save(self.settings)
        return self.settings
