"""
Whitelist and process classification rules for TaskAutomator.
Ensures critical OS processes, active work environments, and user-specified programs
are protected from accidental throttling or termination.
"""

import os
import json
from typing import Set, Dict, Any, List, Optional

# Strict OS-level processes that must NEVER be terminated or suspended
CORE_SYSTEM_WHITELIST = {
    # Windows Kernel & Session Managers
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", 
    "wininit.exe", "services.exe", "lsass.exe", "lsm.exe", "svchost.exe",
    "winlogon.exe", "fontdrvhost.exe", "dwm.exe", "sihost.exe",
    "taskhostw.exe", "explorer.exe", "ctfmon.exe", "conhost.exe",
    
    # Audio, Graphics & Essential Drivers
    "audiodg.exe", "spoolsv.exe", "nvdisplay.container.exe", "nvcontainer.exe",
    "igfxem.exe", "igfxtray.exe", "hkcmd.exe", "amdrsserv.exe",
    "rtkngui64.exe", "ravbg64.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    
    # Windows Security & Defender
    "msmpeng.exe", "nissrv.exe", "securityhealthservice.exe", "smartscreen.exe",
    "mpcmdrun.exe", "securityhealthsystray.exe",
    "qhactivedefense.exe",
    
    # Development IDEs and TaskAutomator Process
    "antigravity.exe", "code.exe", "py.exe", "python.exe", "pythonw.exe", "node.exe"
}

# Known bloatware, aggressive background telemetry, or updaters
DEFAULT_BLOATWARE_CANDIDATES = {
    "googlecrashhandler.exe", "googlecrashhandler64.exe", "adobeupdateservice.exe",
    "onedrivestandaloneupdater.exe", "microsoftedgeupdate.exe", "edgecrashhandler.exe",
    "ccleaner64.exe", "skypehost.exe", "spotifywebhelper.exe", "gamemanagerservice.exe",
    "epicwebhelper.exe", "steamwebhelper.exe", "discordcanary.exe", "discordupdater.exe"
}

DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config.json")


class WhitelistManager:
    def __init__(self, config_path: str = DEFAULT_CONFIG_PATH):
        self.config_path = config_path
        self.custom_whitelist: Set[str] = set()
        self.custom_blacklist: Set[str] = set()
        self.protected_pids: Set[int] = {os.getpid()}  # TaskAutomator self-protection
        self.load()

    def load(self):
        """Loads whitelist and blacklist from config file if exists."""
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.custom_whitelist = set(name.lower() for name in data.get("whitelist", []))
                    self.custom_blacklist = set(name.lower() for name in data.get("blacklist", []))
            except Exception:
                pass

    def save(self):
        """Persists custom whitelist/blacklist to config file."""
        data = {}
        if os.path.exists(self.config_path):
            try:
                with open(self.config_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                pass
        data["whitelist"] = sorted(list(self.custom_whitelist))
        data["blacklist"] = sorted(list(self.custom_blacklist))
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    def is_protected(self, name: str, pid: Optional[int] = None) -> bool:
        """Returns True if the process cannot be killed or suspended."""
        if pid and pid in self.protected_pids:
            return True
        n = name.lower() if name else ""
        if n in CORE_SYSTEM_WHITELIST or n in self.custom_whitelist:
            return True
        return False

    def is_blacklisted(self, name: str) -> bool:
        """Returns True if the process is marked as unwanted bloatware."""
        n = name.lower() if name else ""
        return n in self.custom_blacklist or n in DEFAULT_BLOATWARE_CANDIDATES

    def add_whitelist(self, name: str):
        self.custom_whitelist.add(name.lower())
        self.save()

    def remove_whitelist(self, name: str):
        self.custom_whitelist.discard(name.lower())
        self.save()

    def add_blacklist(self, name: str):
        self.custom_blacklist.add(name.lower())
        self.save()

    def remove_blacklist(self, name: str):
        self.custom_blacklist.discard(name.lower())
        self.save()

    def get_lists(self) -> Dict[str, List[str]]:
        return {
            "core_whitelist": sorted(list(CORE_SYSTEM_WHITELIST)),
            "custom_whitelist": sorted(list(self.custom_whitelist)),
            "custom_blacklist": sorted(list(self.custom_blacklist)),
            "default_bloatware": sorted(list(DEFAULT_BLOATWARE_CANDIDATES))
        }
