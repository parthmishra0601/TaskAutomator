# 🚀 TaskAutomator

TaskAutomator is a Windows system monitoring and performance-management app that detects resource-heavy processes and automatically applies safe recovery actions when a laptop becomes slow or unstable — no more manually digging through Task Manager.

## 💡 What It Does

TaskAutomator continuously monitors CPU, RAM, disk, battery, and running processes. When usage crosses configurable thresholds, it follows a safety-first recovery strategy, escalating from low-risk to higher-risk actions:

1. Clean temporary files
2. Reduce priority of resource-heavy background processes
3. Re-check system performance
4. If still above threshold → close selected non-critical, non-whitelisted applications

## ✨ Key Features

- Real-time monitoring: CPU, RAM, disk, battery, and per-process usage
- Automated optimization: temp file cleanup, process throttling, priority management, app closure
- Process protection: protected system-process list, user whitelist, configurable termination rules
- Web dashboard: live metrics, alerts, and optimization history via a FastAPI-served browser UI
- Logging: transparent record of all detected events and automated actions

## 🏗️ Architecture


Windows OS → System Monitor → Decision Engine (thresholds, safety rules, whitelist)
                                      │
                     ┌────────────────┴────────────────┐
              Optimization Engine              Logging & Alerts
                     │
              FastAPI API → Browser Dashboard


## 🛠️ Tech Stack

Backend: Python, FastAPI · Frontend: HTML/CSS/JS · Deployment: Docker, Cloudflare · OS: Windows

## ⚙️ Installation & Run

bash
git clone https://github.com/<your-username>/TaskAutomator.git
cd TaskAutomator
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload


Dashboard: `http://127.0.0.1:8000`

## 🔧 Configuration

python
CPU_THRESHOLD = 85
MEMORY_THRESHOLD = 85
DISK_THRESHOLD = 90

ENABLE_TEMP_CLEANUP = True
ENABLE_PROCESS_THROTTLING = True
ENABLE_AUTO_TERMINATION = False

PROTECTED_PROCESSES = ["explorer.exe", "winlogon.exe", "csrss.exe", "services.exe"]
USER_WHITELIST = ["code.exe", "chrome.exe", "teams.exe"]


## 🔐 Safety

Automatic termination only occurs when a process is not protected or whitelisted, resource usage exceeds thresholds, lower-risk actions have already failed, and auto-termination is explicitly enabled.

## 🐳 Docker

bash
docker build -t taskautomator .
docker run -p 8000:8000 taskautomator

> Some Windows-specific monitoring features require host OS access and may run outside the container.

## 🚧 Future Improvements

ML-based performance prediction · intelligent process classification · Windows Service mode · mobile notifications · multi-device cloud dashboard · advanced storage analyzer · cross-platform (Linux/macOS) support · Windows installer

## ⚠️ Disclaimer

Incorrect configuration of automatic process management may terminate applications unexpectedly. Review automation settings carefully before enabling termination.

## 🤝 Contributions

Contributions and suggestions are welcome — feel free to fork and submit a PR.

## ⭐ Support

If you find TaskAutomator useful, consider giving the repo a star.
