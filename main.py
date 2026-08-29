"""
TaskAutomator Main Application Entrypoint.
Launches the background process monitor, Auto-Pilot watchdog, and web control center.
"""

import sys
import os
import argparse
import getpass
import socket
import webbrowser
import threading
import time
import uvicorn


if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass


def parse_args():
    parser = argparse.ArgumentParser(description="TaskAutomator - Intelligent Background Process Watchdog")
    parser.add_argument("--host", default="127.0.0.1", help="Host address to bind the dashboard server")
    parser.add_argument("--port", type=int, default=8765, help="Port for the web dashboard server")
    parser.add_argument("--no-browser", action="store_true", help="Do not automatically open web browser on startup")
    parser.add_argument("--boost", action="store_true", help="Perform immediate one-shot System Boost and exit")
    parser.add_argument("--daemon", action="store_true", help="Run in headless background daemon mode (no web server)")
    return parser.parse_args()


def run_one_shot_boost():
    from engine.whitelist import WhitelistManager
    from engine.optimizer import ProcessOptimizer, EventLogManager
    print("==================================================")
    print("[TaskAutomator] Executing System Boost...")
    print("==================================================")
    wl = WhitelistManager()
    logger = EventLogManager()
    opt = ProcessOptimizer(wl, logger)
    res = opt.system_boost()
    print(f"Result: {res['message']}")
    print("==================================================")


def run_headless_daemon():
    from engine.config import ConfigManager
    from engine.whitelist import WhitelistManager
    from engine.optimizer import ProcessOptimizer, EventLogManager
    from engine.monitor import SystemMonitor
    from engine.rules import RulesEngine

    print("[TaskAutomator] Running in Headless Background Watchdog Mode...")
    print("Press Ctrl+C to stop.")
    
    cfg = ConfigManager()
    wl = WhitelistManager()
    logger = EventLogManager()
    opt = ProcessOptimizer(wl, logger)
    mon = SystemMonitor(wl)
    rules = RulesEngine(cfg, opt, wl, logger)

    try:
        while True:
            cycle_start = time.monotonic()
            mon.cpu_sample_interval = max(1.0, cfg.settings.monitor_interval)
            metrics = mon.get_system_metrics()
            procs = mon.get_process_list(limit=80)
            actions = rules.evaluate_and_remediate(metrics, procs)
            if actions:
                for act in actions:
                    print(f"[{time.strftime('%X')}] Auto-Mitigation: {act}")
            elapsed = time.monotonic() - cycle_start
            time.sleep(max(0.0, cfg.settings.monitor_interval - elapsed))
    except KeyboardInterrupt:
        print("\nStopping TaskAutomator Daemon.")


def open_browser_delayed(url: str, delay: float = 1.2):
    def _open():
        time.sleep(delay)
        webbrowser.open(url)
    threading.Thread(target=_open, daemon=True).start()


def find_available_port(start_port: int) -> int:
    """Return the first available localhost port from the requested port onward."""
    for port in range(start_port, start_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError(f"No available localhost port found near {start_port}")


def main():
    args = parse_args()

    if args.boost:
        run_one_shot_boost()
        sys.exit(0)

    if args.daemon:
        run_headless_daemon()
        sys.exit(0)

    if not os.getenv("TASKAUTOMATOR_PASSWORD"):
        try:
            password = getpass.getpass("Enter TaskAutomator password: ")
        except (EOFError, KeyboardInterrupt):
            print("\n[TaskAutomator] Startup cancelled.")
            sys.exit(1)
        if not password:
            print("[TaskAutomator] ERROR: A password is required to start the web server.")
            sys.exit(1)
        os.environ["TASKAUTOMATOR_PASSWORD"] = password

    requested_port = args.port
    args.port = find_available_port(requested_port)
    if args.port != requested_port:
        print(f"[TaskAutomator] Port {requested_port} is busy; using port {args.port}.")

    dashboard_url = f"http://{args.host}:{args.port}"
    print("========================================================")
    print(f"[TaskAutomator] Watchdog & Dashboard starting at: {dashboard_url}")
    print("[TaskAutomator] Real-time telemetry, auto-pilot hang & leak protection active.")
    print("========================================================")

    if not args.no_browser and not getattr(sys, "frozen", False):
        open_browser_delayed(dashboard_url)

    from server import app
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
