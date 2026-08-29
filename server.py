"""
FastAPI & WebSocket Server for TaskAutomator.
Provides real-time telemetry streaming, REST APIs for manual & automated process actions,
whitelist configurations, and serves the Control Center web UI.
"""

import os
import sys
import asyncio
import json
from typing import Optional, Dict, Any
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Body, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
import secrets

from engine.config import ConfigManager, SettingsModel
from engine.whitelist import WhitelistManager
from engine.optimizer import ProcessOptimizer, EventLogManager
from engine.monitor import SystemMonitor
from engine.rules import RulesEngine


# Initialize Singletons
config_mgr = ConfigManager()
whitelist_mgr = WhitelistManager()
event_logger = EventLogManager()
optimizer = ProcessOptimizer(whitelist_mgr, event_logger)
monitor = SystemMonitor(whitelist_mgr)
rules_engine = RulesEngine(config_mgr, optimizer, whitelist_mgr, event_logger)

# Background Monitoring Task State
monitor_task = None
connected_clients: list[WebSocket] = []

security = HTTPBasic(auto_error=False)

def authenticate(credentials: Optional[HTTPBasicCredentials] = Depends(security)):
    expected_username = os.getenv("TASKAUTOMATOR_USERNAME", "admin")
    expected_password = os.getenv("TASKAUTOMATOR_PASSWORD")
    if not expected_password:
        raise HTTPException(status_code=503, detail="Set TASKAUTOMATOR_PASSWORD before using the control API")
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    correct_username = secrets.compare_digest(credentials.username, expected_username)
    correct_password = secrets.compare_digest(credentials.password, expected_password)
    if not (correct_username and correct_password):
        raise HTTPException(status_code=401, detail="Incorrect username or password")
    return credentials.username



async def background_monitoring_loop():
    """Continuous background loop for gathering metrics, evaluating rules, and broadcasting to WebSockets."""
    while True:
        try:
            settings = config_mgr.settings
            interval = max(1.0, settings.monitor_interval)
            cycle_start = asyncio.get_running_loop().time()
            monitor.cpu_sample_interval = interval
            
            # 1. Gather Metrics & Process List in thread pool to keep event loop instant
            metrics = await asyncio.to_thread(monitor.get_system_metrics)
            processes = await asyncio.to_thread(monitor.get_process_list, 80)
            
            # 2. Evaluate Auto-Pilot Rules
            actions = await asyncio.to_thread(rules_engine.evaluate_and_remediate, metrics, processes)
            
            # 3. Prepare Broadcast Payload
            payload = {
                "type": "TELEMETRY_UPDATE",
                "metrics": metrics,
                "processes": processes,
                "events": event_logger.get_events(limit=40),
                "settings": settings.model_dump(),
                "recent_actions": actions
            }
            
            # 4. Broadcast to active WebSockets
            dead_clients = []
            for ws in connected_clients:
                try:
                    await ws.send_text(json.dumps(payload))
                except Exception:
                    dead_clients.append(ws)
                    
            for ws in dead_clients:
                if ws in connected_clients:
                    connected_clients.remove(ws)
                    
            elapsed = asyncio.get_running_loop().time() - cycle_start
            await asyncio.sleep(max(0.0, interval - elapsed))
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[TaskAutomator Monitor Error] {e}")
            await asyncio.sleep(2.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global monitor_task
    # Startup: Add initial boot event & launch background loop
    event_logger.add_event("SYSTEM_BOOT", "TaskAutomator System Watchdog initialized & running", severity="info")
    monitor_task = asyncio.create_task(background_monitoring_loop())
    yield
    # Shutdown
    if monitor_task:
        monitor_task.cancel()


app = FastAPI(title="TaskAutomator Core API", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response

# Static files & Web UI directory
WEB_DIR = os.path.join(os.path.dirname(__file__), "web")
if getattr(sys, "frozen", False):
    NATIVE_CLIENT_PATH = os.path.join(os.path.dirname(sys.executable), os.path.basename(sys.executable))
else:
    NATIVE_CLIENT_PATH = os.path.join(os.path.dirname(__file__), "dist", "TaskAutomatorNative.exe")
if not os.path.exists(WEB_DIR):
    os.makedirs(WEB_DIR, exist_ok=True)

app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
async def get_index():
    index_file = os.path.join(WEB_DIR, "index.html")
    if os.path.exists(index_file):
        return FileResponse(index_file)
    return {"status": "TaskAutomator API Running. Web interface index.html not found."}


@app.get("/api/download/native")
async def download_native_client(user: str = Depends(authenticate)):
    """Download the Windows native client through the authenticated tunnel."""
    if not os.path.isfile(NATIVE_CLIENT_PATH):
        raise HTTPException(status_code=404, detail="Native client build is not available")
    return FileResponse(
        NATIVE_CLIENT_PATH,
        filename=os.path.basename(NATIVE_CLIENT_PATH),
        media_type="application/octet-stream",
    )


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    connected_clients.append(websocket)
    try:
        # Send initial immediate snapshot
        metrics = monitor.get_system_metrics()
        processes = monitor.get_process_list(limit=100)
        await websocket.send_text(json.dumps({
            "type": "INITIAL_STATE",
            "metrics": metrics,
            "processes": processes,
            "events": event_logger.get_events(limit=40),
            "settings": config_mgr.settings.model_dump()
        }))
        while True:
            # Keep alive and receive incoming client commands
            data = await websocket.receive_text()
            # Handle potential ping/pong or client action messages
    except WebSocketDisconnect:
        if websocket in connected_clients:
            connected_clients.remove(websocket)


# ----------------------------------------------------
# Process Action Request Models & Endpoints
# ----------------------------------------------------
class ProcessActionRequest(BaseModel):
    pid: int
    name: Optional[str] = None
    force: Optional[bool] = False


class WhitelistModifyRequest(BaseModel):
    action: str # "add_whitelist", "remove_whitelist", "add_blacklist", "remove_blacklist"
    name: str


@app.post("/api/action/boost")
async def action_system_boost(user: str = Depends(authenticate)):
    """Executes a 1-click System Boost (Trims RAM across all background processes)."""
    result = optimizer.system_boost()
    return result


@app.post("/api/action/disk-cleanup")
async def action_disk_cleanup(user: str = Depends(authenticate)):
    """Removes stale files from Windows temporary directories only."""
    return optimizer.cleanup_temporary_files()


@app.post("/api/action/trim")
async def action_trim_ram(req: ProcessActionRequest, user: str = Depends(authenticate)):
    """Trims working set memory for the specified PID."""
    success, message = optimizer.trim_process_ram(req.pid, req.name)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}


@app.post("/api/action/throttle")
async def action_throttle_priority(req: ProcessActionRequest, user: str = Depends(authenticate)):
    """Lowers process CPU priority to IDLE."""
    success, message = optimizer.throttle_process(req.pid, req.name)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}


@app.post("/api/action/suspend")
async def action_suspend_process(req: ProcessActionRequest, user: str = Depends(authenticate)):
    """Suspends the specified process."""
    success, message = optimizer.suspend_proc(req.pid, req.name)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}


@app.post("/api/action/resume")
async def action_resume_process(req: ProcessActionRequest, user: str = Depends(authenticate)):
    """Resumes a suspended process."""
    success, message = optimizer.resume_proc(req.pid, req.name)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}


@app.post("/api/action/kill")
async def action_kill_process(req: ProcessActionRequest, user: str = Depends(authenticate)):
    """Closes or terminates a process."""
    success, message = optimizer.terminate_proc(req.pid, req.name, force=req.force)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}


@app.post("/api/action/power/restart")
async def action_power_restart(request: Request, user: str = Depends(authenticate)):
    if request.headers.get("X-TaskAutomator-Confirm") != "restart":
        raise HTTPException(status_code=400, detail="Power action confirmation is required")
    if not config_mgr.settings.power_actions_enabled:
        raise HTTPException(status_code=403, detail="Power actions are disabled in settings")
    success, message = optimizer.system_restart()
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}

@app.post("/api/action/power/shutdown")
async def action_power_shutdown(request: Request, user: str = Depends(authenticate)):
    if request.headers.get("X-TaskAutomator-Confirm") != "shutdown":
        raise HTTPException(status_code=400, detail="Power action confirmation is required")
    if not config_mgr.settings.power_actions_enabled:
        raise HTTPException(status_code=403, detail="Power actions are disabled in settings")
    success, message = optimizer.system_shutdown()
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}

@app.post("/api/action/power/sleep")
async def action_power_sleep(request: Request, user: str = Depends(authenticate)):
    if request.headers.get("X-TaskAutomator-Confirm") != "sleep":
        raise HTTPException(status_code=400, detail="Power action confirmation is required")
    if not config_mgr.settings.power_actions_enabled:
        raise HTTPException(status_code=403, detail="Power actions are disabled in settings")
    success, message = optimizer.system_sleep()
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {"success": True, "message": message}


# ----------------------------------------------------
# Settings & Configuration Endpoints
# ----------------------------------------------------
@app.get("/api/settings")
async def get_settings():
    return config_mgr.settings.model_dump()


@app.post("/api/settings")
async def update_settings(updates: Dict[str, Any] = Body(...), user: str = Depends(authenticate)):
    new_settings = config_mgr.update(updates)
    return new_settings.model_dump()


@app.get("/api/whitelist")
async def get_whitelists():
    return whitelist_mgr.get_lists()


@app.post("/api/whitelist")
async def modify_whitelist(req: WhitelistModifyRequest, user: str = Depends(authenticate)):
    target = req.name.strip().lower()
    if not target:
        raise HTTPException(status_code=400, detail="Process name cannot be empty")
        
    if req.action == "add_whitelist":
        whitelist_mgr.add_whitelist(target)
    elif req.action == "remove_whitelist":
        whitelist_mgr.remove_whitelist(target)
    elif req.action == "add_blacklist":
        whitelist_mgr.add_blacklist(target)
    elif req.action == "remove_blacklist":
        whitelist_mgr.remove_blacklist(target)
    else:
        raise HTTPException(status_code=400, detail=f"Invalid action: {req.action}")
        
    return whitelist_mgr.get_lists()


@app.get("/api/events")
async def get_events():
    return event_logger.get_events(limit=80)
