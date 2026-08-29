/**
 * TaskAutomator Web Dashboard Client
 * Real-time WebSocket streaming, process matrix rendering, and action dispatchers.
 */

let ws = null;
let currentProcesses = [];
let currentFilter = 'all';
let currentSort = 'cpu';
let searchQuery = '';
let currentSettings = {};

// Initialize on page load
document.addEventListener('DOMContentLoaded', () => {
  connectWebSocket();
  loadSettings();
});

function getAuthHeaders() {
  let username = window.sessionStorage.getItem('taskautomator_username');
  let password = window.sessionStorage.getItem('taskautomator_password');
  if (!username) {
    username = window.prompt('TaskAutomator username:', 'admin') || 'admin';
    window.sessionStorage.setItem('taskautomator_username', username);
  }
  if (!password) {
    password = window.prompt('TaskAutomator password:') || '';
    window.sessionStorage.setItem('taskautomator_password', password);
  }
  return {
    'Authorization': 'Basic ' + btoa(`${username}:${password}`),
    'Content-Type': 'application/json'
  };
}

async function apiFetch(url, options = {}) {
  const request = () => fetch(url, {
    ...options,
    headers: {...(options.headers || {}), ...getAuthHeaders()}
  });
  let response = await request();
  if (response.status === 401) {
    window.sessionStorage.removeItem('taskautomator_username');
    window.sessionStorage.removeItem('taskautomator_password');
    response = await request();
  }
  return response;
}


// ----------------------------------------------------
// WebSocket Connection
// ----------------------------------------------------
function connectWebSocket() {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  const wsUrl = `${protocol}//${window.location.host}/ws`;

  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    updateConnStatus(true);
  };

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      if (data.type === 'TELEMETRY_UPDATE' || data.type === 'INITIAL_STATE') {
        renderMetrics(data.metrics);
        currentProcesses = data.processes || [];
        renderProcessTable();
        renderEvents(data.events || []);
        if (data.settings) {
          currentSettings = data.settings;
          document.getElementById('autopilot-toggle').checked = data.settings.auto_pilot;
        }
      }
    } catch (err) {
      console.error('Error parsing WebSocket message:', err);
    }
  };

  ws.onclose = () => {
    updateConnStatus(false);
    setTimeout(connectWebSocket, 2000); // Reconnect after 2s
  };

  ws.onerror = () => {
    updateConnStatus(false);
  };
}

function updateConnStatus(connected) {
  const el = document.getElementById('conn-status');
  if (connected) {
    el.innerHTML = `<span style="width:8px; height:8px; border-radius:50%; background:var(--accent-emerald); display:inline-block; box-shadow:0 0 8px var(--accent-emerald);"></span><span>LIVE WATCHDOG</span>`;
    el.style.color = 'var(--accent-emerald)';
  } else {
    el.innerHTML = `<span style="width:8px; height:8px; border-radius:50%; background:var(--accent-rose); display:inline-block; box-shadow:0 0 8px var(--accent-rose);"></span><span>RECONNECTING...</span>`;
    el.style.color = 'var(--accent-rose)';
  }
}

// ----------------------------------------------------
// Render Telemetry & Health Gauges
// ----------------------------------------------------
function renderMetrics(m) {
  if (!m) return;

  // Health Score
  const healthVal = document.getElementById('val-health');
  const healthBar = document.getElementById('bar-health');
  const healthDesc = document.getElementById('health-desc');
  const score = m.health_score || 100;
  healthVal.textContent = score;
  healthBar.style.width = `${score}%`;

  if (score >= 80) {
    healthVal.style.color = 'var(--accent-emerald)';
    healthBar.className = 'progress-bar-fill fill-emerald';
    healthDesc.textContent = 'Optimal Responsiveness';
  } else if (score >= 50) {
    healthVal.style.color = 'var(--accent-amber)';
    healthBar.className = 'progress-bar-fill fill-amber';
    healthDesc.textContent = 'Moderate System Load';
  } else {
    healthVal.style.color = 'var(--accent-rose)';
    healthBar.className = 'progress-bar-fill fill-rose';
    healthDesc.textContent = 'High Load & Potential Lag';
  }

  // CPU
  document.getElementById('val-cpu').textContent = m.cpu_percent.toFixed(1);
  const cpuBar = document.getElementById('bar-cpu');
  cpuBar.style.width = `${Math.min(100, m.cpu_percent)}%`;
  if (m.cpu_percent > 80) {
    cpuBar.className = 'progress-bar-fill fill-rose';
  } else if (m.cpu_percent > 50) {
    cpuBar.className = 'progress-bar-fill fill-amber';
  } else {
    cpuBar.className = 'progress-bar-fill fill-cyan';
  }
  if (m.cpu_cores) {
    document.getElementById('cpu-cores-text').textContent = `${m.cpu_cores.length} Cores Active`;
  }

  // RAM
  document.getElementById('val-ram').textContent = m.ram_percent.toFixed(1);
  const ramBar = document.getElementById('bar-ram');
  ramBar.style.width = `${m.ram_percent}%`;
  if (m.ram_percent > 85) {
    ramBar.className = 'progress-bar-fill fill-rose';
  } else {
    ramBar.className = 'progress-bar-fill fill-cyan';
  }
  document.getElementById('ram-gb-text').textContent = `${m.ram_used_gb} GB / ${m.ram_total_gb} GB`;
  document.getElementById('ram-avail-text').textContent = `${m.ram_available_gb} GB Free`;

  // Disk & Power
  const totalIo = (m.disk_read_mb_s + m.disk_write_mb_s).toFixed(1);
  document.getElementById('val-disk-speed').textContent = totalIo;
  document.getElementById('disk-rw-text').textContent = `R: ${m.disk_read_mb_s} MB/s | W: ${m.disk_write_mb_s} MB/s`;

  if (m.battery) {
    const battText = m.battery.power_plugged ? '⚡ AC Power' : `🔋 Battery (${m.battery.percent}%)`;
    document.getElementById('battery-text').textContent = battText;
  }
}

// ----------------------------------------------------
// Process Table Rendering & Filtering
// ----------------------------------------------------
function setFilter(filterType, btn) {
  currentFilter = filterType;
  document.querySelectorAll('.filter-tab').forEach(el => el.classList.remove('active'));
  if (btn) btn.classList.add('active');
  renderProcessTable();
}

function setSort(sortKey) {
  currentSort = sortKey;
  renderProcessTable();
}

function handleSearch(val) {
  searchQuery = val.toLowerCase().trim();
  renderProcessTable();
}

function renderProcessTable() {
  const tbody = document.getElementById('proc-table-body');
  if (!tbody) return;

  // Filter
  let filtered = currentProcesses.filter(p => {
    // Search query
    if (searchQuery) {
      const matchName = p.name.toLowerCase().includes(searchQuery);
      const matchPid = p.pid.toString().includes(searchQuery);
      if (!matchName && !matchPid) return false;
    }

    // Category Filter
    if (currentFilter === 'high') {
      return p.cpu_percent > 15 || p.memory_mb > 600;
    } else if (currentFilter === 'hung') {
      return p.is_hung;
    } else if (currentFilter === 'bloat') {
      return p.is_bloatware;
    } else if (currentFilter === 'system') {
      return p.is_protected;
    }
    return true;
  });

  // Sort
  if (currentSort === 'cpu') {
    filtered.sort((a, b) => (b.is_hung - a.is_hung) || (b.cpu_percent - a.cpu_percent));
  } else if (currentSort === 'memory') {
    filtered.sort((a, b) => (b.is_hung - a.is_hung) || (b.memory_mb - a.memory_mb));
  }

  // Count badge
  document.getElementById('proc-count').textContent = `${filtered.length} of ${currentProcesses.length}`;

  // Hung badge in header
  const hungCount = currentProcesses.filter(p => p.is_hung).length;
  const hungBadge = document.getElementById('hung-count-badge');
  if (hungCount > 0) {
    hungBadge.style.display = 'inline';
    hungBadge.textContent = `${hungCount} HUNG APP${hungCount > 1 ? 'S' : ''}`;
  } else {
    hungBadge.style.display = 'none';
  }

  // Render Rows
  tbody.innerHTML = filtered.map(p => {
    let chipClass = 'chip-bg';
    if (p.is_hung) chipClass = 'chip-hung';
    else if (p.is_protected) chipClass = 'chip-system';
    else if (p.is_foreground) chipClass = 'chip-foreground';
    else if (p.is_bloatware) chipClass = 'chip-bloat';
    else if (p.cpu_percent > 20 || p.memory_mb > 1000) chipClass = 'chip-high';

    return `
      <tr>
        <td>
          <div class="proc-name-cell">
            <span style="font-weight:600;">${escapeHtml(p.name)}</span>
            <span class="proc-pid">#${p.pid}</span>
          </div>
        </td>
        <td style="font-family:'JetBrains Mono', monospace; font-weight:600; color:${p.cpu_percent > 20 ? 'var(--accent-amber)' : 'inherit'};">
          ${p.cpu_percent.toFixed(1)}%
        </td>
        <td style="font-family:'JetBrains Mono', monospace; color:${p.memory_mb > 800 ? 'var(--accent-blue)' : 'inherit'};">
          ${p.memory_mb.toFixed(1)} MB
        </td>
        <td>
          <span class="category-chip ${chipClass}">${escapeHtml(p.category)}</span>
        </td>
        <td>
          <div class="action-btn-group">
            ${!p.is_protected ? `
              <button class="btn-table-action" onclick="actionTrim(${p.pid}, '${escapeHtml(p.name)}')" title="Trim RAM working set">
                Trim RAM
              </button>
              <button class="btn-table-action" onclick="actionThrottle(${p.pid}, '${escapeHtml(p.name)}')" title="Lower CPU Priority to IDLE">
                Throttle
              </button>
              <button class="btn-table-action danger" onclick="actionKill(${p.pid}, '${escapeHtml(p.name)}')" title="Graceful close / terminate">
                Close
              </button>
            ` : `
              <span style="font-size:11px; color:var(--text-muted); padding:4px 6px;">Protected</span>
            `}
          </div>
        </td>
      </tr>
    `;
  }).join('');
}

// ----------------------------------------------------
// Render Event Logs
// ----------------------------------------------------
function renderEvents(events) {
  const container = document.getElementById('events-list');
  if (!container) return;

  document.getElementById('event-count').textContent = `${events.length} events`;

  container.innerHTML = events.map(e => `
    <div class="event-item severity-${e.severity}">
      <div class="event-meta">
        <span style="font-weight:700; text-transform:uppercase; letter-spacing:0.5px;">${e.event_type}</span>
        <span>${e.timestamp}</span>
      </div>
      <div class="event-msg">${escapeHtml(e.message)}</div>
      ${e.metric ? `<span class="event-metric-tag">${escapeHtml(e.metric)}</span>` : ''}
    </div>
  `).join('');
}

// ----------------------------------------------------
// Action Handlers (REST API)
// ----------------------------------------------------
async function triggerSystemBoost() {
  const btn = document.getElementById('btn-boost');
  btn.style.opacity = '0.7';
  btn.textContent = 'OPTIMIZING...';

  try {
    const res = await apiFetch('/api/action/boost', { 
      method: 'POST',
      headers: getAuthHeaders()
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'System Boost could not be completed');
    showToast(data.message || 'System Boost completed successfully!');
  } catch (err) {
    showToast('Failed to execute boost: ' + err.message, 'error');
  } finally {
    btn.style.opacity = '1';
    btn.innerHTML = `<svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor"><path d="M13 2L3 14h9l-1 8 10-12h-9l1-8z"/></svg> BOOST SYSTEM`;
  }
}

async function actionTrim(pid, name) {
  try {
    const res = await apiFetch('/api/action/trim', {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ pid, name })
    });
    const data = await res.json();
    if (!res.ok) {
      const detail = data.detail || 'Memory trim failed';
      if (detail.includes('Windows denied access') || detail.includes('protected system process')) {
        showToast(detail);
        return;
      }
      throw new Error(detail);
    }
    showToast(data.message || `Trimmed memory for ${name}`);
  } catch (err) {
    showToast(`Failed to trim ${name}: ${err.message}`, 'error');
  }
}

async function actionThrottle(pid, name) {
  try {
    const res = await apiFetch('/api/action/throttle', {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ pid, name })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Throttle failed');
    showToast(data.message || `Throttled ${name}`);
  } catch (err) {
    showToast(`Failed to throttle ${name}: ${err.message}`, 'error');
  }
}

async function actionKill(pid, name) {
  if (!confirm(`Are you sure you want to close/terminate '${name}' (PID: ${pid})?`)) {
    return;
  }
  try {
    const res = await apiFetch('/api/action/kill', {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ pid, name, force: false })
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'The process could not be closed');
    showToast(data.message || `Terminated ${name}`);
  } catch (err) {
    showToast(`Failed to terminate ${name}: ${err.message}`, 'error');
  }
}

async function toggleAutoPilot(enabled) {
  try {
    await apiFetch('/api/settings', {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify({ auto_pilot: enabled })
    });
    showToast(`Auto-Pilot is now ${enabled ? 'ENABLED' : 'DISABLED'}`);
  } catch (err) {
    showToast('Failed to update Auto-Pilot: ' + err.message, 'error');
  }
}

async function triggerPowerAction(action) {
  if (!confirm(`Are you sure you want to ${action} the system?`)) return;
  try {
    const res = await apiFetch(`/api/action/power/${action}`, {
      method: 'POST',
      headers: {...getAuthHeaders(), 'X-TaskAutomator-Confirm': action}
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || `The system could not ${action}`);
    showToast(data.message || `Initiated ${action}`);
  } catch (err) {
    showToast(`Failed to ${action}: ${err.message}`, 'error');
  }
}

async function downloadNativeClient() {
  try {
    const res = await apiFetch('/api/download/native');
    if (!res.ok) {
      const data = await res.json();
      throw new Error(data.detail || 'Native client download failed');
    }
    const blob = await res.blob();
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = 'TaskAutomatorNativePortable.exe';
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(link.href);
    showToast('Native client download started');
  } catch (err) {
    showToast(`Failed to download native client: ${err.message}`, 'error');
  }
}

// ----------------------------------------------------
// Settings Modal
// ----------------------------------------------------
async function loadSettings() {
  try {
    const res = await apiFetch('/api/settings');
    const data = await res.json();
    currentSettings = data;

    document.getElementById('cfg-cpu-thresh').value = data.cpu_high_threshold || 85;
    document.getElementById('lbl-cpu-thresh').textContent = (data.cpu_high_threshold || 85) + '%';
    
    document.getElementById('cfg-ram-thresh').value = data.ram_high_threshold || 85;
    document.getElementById('lbl-ram-thresh').textContent = (data.ram_high_threshold || 85) + '%';

    const healthKill = document.getElementById('cfg-health-kill');
    if (healthKill) {
      healthKill.value = data.health_kill_threshold || 80;
      document.getElementById('lbl-health-kill').textContent = (data.health_kill_threshold || 80) + '/100';
    }

    document.getElementById('cfg-kill-hung').checked = data.auto_kill_hung_apps ?? true;
    const killBloat = document.getElementById('cfg-kill-bloat');
    if (killBloat) killBloat.checked = data.auto_kill_bloatware ?? true;
    const foregroundKill = document.getElementById('cfg-foreground-kill');
    if (foregroundKill) foregroundKill.checked = data.allow_foreground_termination ?? false;
    document.getElementById('cfg-throttle-cpu').checked = data.auto_throttle_priority ?? true;
    document.getElementById('cfg-trim-ram').checked = data.auto_trim_ram ?? true;
  } catch (err) {
    console.error('Failed to load settings:', err);
  }
}

function openSettingsModal() {
  loadSettings();
  document.getElementById('settings-modal').classList.add('active');
}

function closeSettingsModal(e) {
  if (e && e.target !== e.currentTarget && !e.target.classList.contains('btn-icon') && !e.target.classList.contains('btn-table-action')) {
    return;
  }
  document.getElementById('settings-modal').classList.remove('active');
}

function resetLogin() {
  window.sessionStorage.removeItem('taskautomator_username');
  window.sessionStorage.removeItem('taskautomator_password');
  window.location.reload();
}

async function saveSettings() {
  const updates = {
    cpu_high_threshold: parseFloat(document.getElementById('cfg-cpu-thresh').value),
    ram_high_threshold: parseFloat(document.getElementById('cfg-ram-thresh').value),
    health_kill_threshold: parseFloat(document.getElementById('cfg-health-kill')?.value || 80),
    auto_kill_hung_apps: document.getElementById('cfg-kill-hung').checked,
    auto_kill_bloatware: document.getElementById('cfg-kill-bloat')?.checked ?? true,
    allow_foreground_termination: document.getElementById('cfg-foreground-kill')?.checked ?? false,
    auto_throttle_priority: document.getElementById('cfg-throttle-cpu').checked,
    auto_trim_ram: document.getElementById('cfg-trim-ram').checked
  };

  try {
    await apiFetch('/api/settings', {
      method: 'POST',
      headers: getAuthHeaders(),
      body: JSON.stringify(updates)
    });
    showToast('Settings saved successfully!');
    document.getElementById('settings-modal').classList.remove('active');
  } catch (err) {
    showToast('Failed to save settings: ' + err.message, 'error');
  }
}

// ----------------------------------------------------
// Utilities
// ----------------------------------------------------
function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  if (!container) return;

  const toast = document.createElement('div');
  toast.className = 'toast';
  if (type === 'error') {
    toast.style.borderColor = 'var(--accent-rose)';
    toast.style.color = 'var(--accent-rose)';
  } else {
    toast.style.borderColor = 'var(--accent-cyan)';
  }
  toast.textContent = message;

  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    toast.style.transform = 'translateX(100%)';
    toast.style.transition = 'all 0.3s ease';
    setTimeout(() => toast.remove(), 300);
  }, 4000);
}

function escapeHtml(text) {
  if (!text) return '';
  return text.toString()
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}
