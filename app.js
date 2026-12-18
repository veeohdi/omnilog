/* ═══════════════════════════════════════════════════
   OmniLog — App Logic
   ═══════════════════════════════════════════════════ */

document.addEventListener('DOMContentLoaded', () => {

    // ── DOM refs ────────────────────────────────────
    const $ = (id) => document.getElementById(id);

    const filenameInput   = $('log-filename');
    const appSubtitle     = $('app-subtitle');
    const prereqContent   = $('prereq-content');
    const appFilterInput  = $('app-filter');
    const appFilterHelp   = $('app-filter-help');
    const cmdClear        = $('cmd-clear');
    const cmdStart        = $('cmd-start');
    const stepClearDesc   = $('step-clear-desc');
    const btnClearText    = $('btn-clear-text');
    const btnClear        = $('btn-clear');
    const btnStart        = $('btn-start');
    const btnStop         = $('btn-stop');
    const btnDownloadSh   = $('btn-download-sh');
    const btnCopyLog      = $('btn-copy-log');
    const btnClearTerm    = $('btn-clear-terminal');
    const stepClear       = $('step-clear');
    const stepStart       = $('step-start');
    const stepStop        = $('step-stop');
    const recordingBar    = $('recording-bar');
    const terminalOutput  = $('terminal-output');
    const searchInput     = $('log-search');
    const searchClear     = $('btn-search-clear');
    const lineCount       = $('line-count');
    const matchCount      = $('match-count');
    const statusDot       = $('status-dot');
    const statusLabel     = $('status-label');
    const btnScreenshot   = $('btn-screenshot');
    const btnRecordStart  = $('btn-record-start');
    const btnRecordStop   = $('btn-record-stop');
    const btnCrash        = $('btn-crash');
    const btnHealthCheck  = $('btn-health-check');
    const advancedBadge   = $('advanced-badge');

    const deviceSelectGroup = $('device-select-group');
    const deviceSelect      = $('device-select');
    const btnRefreshDevices = $('btn-refresh-devices');
    const levelFilters      = $('level-filters');

    const btnWireless     = $('btn-wireless');
    const btnFileTransfer = $('btn-file-transfer');
    const btnMeminfo      = $('btn-meminfo');

    // ── Per-tab client ID for multi-tab heartbeat tracking ──
    const clientId = (window.crypto && typeof window.crypto.randomUUID === 'function')
        ? window.crypto.randomUUID()
        : `tab_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;

    // ── State ────────────────────────────────────────
    const MAX_LOG_BUFFER = 20000;
    const MAX_TERMINAL_LINES = 800;

    let isRecording       = false;
    let isScreenRecording = false;
    let logBuffer         = [];
    let eventSource       = null;
    let currentOS         = 'android';
    let searchTerm        = '';
    let activeLevelFilter = 'all';
    let pendingLines      = [];
    let renderFrameId     = null;
    let streamReconnectTimer = null;
    let statusResetTimer  = null;
    let currentDevice     = '';
    let isUploading       = false;

    // ── Utility: escape HTML to prevent XSS ─────────
    function escapeHtml(str) {
        str = String(str ?? '');
        return str
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    // ── Utility: safe JSON fetch wrapper ────────────
    async function apiFetch(url, options = {}) {
        const res = await fetch(url, options);
        const contentType = res.headers.get('content-type') || '';
        let data = null;
        if (contentType.includes('application/json')) {
            data = await res.json();
        } else {
            const rawText = await res.text();
            data = {
                status: 'error',
                message: `Server returned HTTP ${res.status}: ${rawText.slice(0, 120)}`
            };
        }
        return { ok: res.ok, status: res.status, data };
    }

    // ── Utility: clean filename ──────────────────────
    function getCleanFilename() {
        let name = filenameInput.value.trim();
        if (!name) name = 'bug_log';
        if (name.endsWith('.txt')) name = name.slice(0, -4);
        name = name.replace(/[^a-zA-Z0-9_\-]/g, '_').replace(/_+/g, '_').replace(/^_|_$/g, '');
        if (!name) name = 'bug_log';
        if (name.length > 64) name = name.slice(0, 64);
        return name;
    }

    // ── Toast system ─────────────────────────────────
    const toastContainer = $('toast-container');
    const TOAST_ICONS = {
        success: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>',
        error:   '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>',
        info:    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>',
        warn:    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    };

    function showToast(message, type = 'info', duration = 2500) {
        const el = document.createElement('div');
        el.className = `toast ${type}`;
        el.innerHTML = `${TOAST_ICONS[type] || ''}<div class="toast-content">${escapeHtml(message)}</div>`;
        toastContainer.appendChild(el);
        setTimeout(() => {
            el.classList.add('toast-exit');
            setTimeout(() => el.remove(), 320);
        }, duration);
    }

    // ── Status indicator ─────────────────────────────
    function setStatus(state, label) {
        statusDot.className = `status-dot ${state}`;
        statusLabel.textContent = label;
    }

    // ── Step state helpers ───────────────────────────
    function setStepActive(card)   { card.classList.remove('step-disabled', 'step-done'); card.classList.add('step-active'); }
    function setStepDone(card)     { card.classList.remove('step-active', 'step-disabled'); card.classList.add('step-done'); }
    function setStepDisabled(card) { card.classList.remove('step-active', 'step-done'); card.classList.add('step-disabled'); }
    function setStepIdle(card)     { card.classList.remove('step-active', 'step-done', 'step-disabled'); }

    // ── Filename update ──────────────────────────────
    filenameInput.addEventListener('input', () => {
        const name = getCleanFilename();
        document.querySelectorAll('.display-filename').forEach(el => el.textContent = name);
        updateCmdStart(name);
    });

    function updateCmdStart(name) {
        if (currentOS === 'ios') {
            cmdStart.innerHTML = `idevicesyslog &gt; <span class="display-filename">${escapeHtml(name)}</span>.txt`;
        } else {
            cmdStart.innerHTML = `adb logcat -v threadtime &gt; <span class="display-filename">${escapeHtml(name)}</span>.txt`;
        }
    }

    // ── OS Toggle ────────────────────────────────────
    document.querySelectorAll('input[name="os-toggle"]').forEach(radio => {
        radio.addEventListener('change', (e) => {
            if (isRecording || isScreenRecording) {
                const prevRadio = document.querySelector(`input[name="os-toggle"][value="${currentOS}"]`);
                if (prevRadio) prevRadio.checked = true;
                showToast('Stop active recording before switching OS.', 'warn');
                return;
            }

            currentOS = e.target.value;
            document.documentElement.dataset.os = currentOS;

            const name = getCleanFilename();

            if (currentOS === 'ios') {
                if (appSubtitle) appSubtitle.textContent = 'iOS Log Mode';
                if (prereqContent) prereqContent.innerHTML = '<strong>Requirement:</strong> Install libimobiledevice for iOS support: <code class="inline-code">sudo apt-get install libimobiledevice-utils</code>';
                if (appFilterHelp) appFilterHelp.textContent = 'Filters iOS syslog lines containing this keyword or process name.';
                if (cmdClear) cmdClear.textContent = 'Not required for iOS';
                if (stepClearDesc) stepClearDesc.textContent = 'iOS streams live logs and does not require manual clearing.';
                if (btnClearText) btnClearText.textContent = 'Not needed';
                if (btnClear) btnClear.disabled = true;
                if (stepClear) setStepDisabled(stepClear);

                updateCmdStart(name);

                // Hide Android-only tools
                if (btnRecordStart) btnRecordStart.classList.add('hidden');
                if (btnRecordStop) btnRecordStop.classList.add('hidden');
                if (btnCrash) btnCrash.classList.add('hidden');
                if (btnWireless) btnWireless.classList.add('hidden');
                if (btnFileTransfer) btnFileTransfer.classList.add('hidden');
                if (btnMeminfo) btnMeminfo.classList.add('hidden');
                if (advancedBadge) advancedBadge.textContent = 'iOS: screenshot & health';
                if (deviceSelectGroup) deviceSelectGroup.classList.add('hidden');
            } else {
                if (appSubtitle) appSubtitle.textContent = 'Android Log Mode';
                if (prereqContent) prereqContent.innerHTML = '<strong>Requirement:</strong> ADB is bundled — no install needed for Android. For iOS, run: <code class="inline-code">sudo apt-get install libimobiledevice-utils</code>';
                if (appFilterHelp) appFilterHelp.innerHTML = 'Filters Android logs via logcat regex (<code class="inline-code">-e</code>), e.g. package name or tag.';
                if (cmdClear) cmdClear.textContent = 'adb logcat -c';
                if (stepClearDesc) stepClearDesc.textContent = 'Wipe previous device logs to ensure a clean capture.';
                if (btnClearText) btnClearText.textContent = 'Clear Logs';
                if (btnClear) btnClear.disabled = false;
                if (stepClear) setStepIdle(stepClear);

                updateCmdStart(name);

                // Restore Android-only tools
                if (btnRecordStart) btnRecordStart.classList.remove('hidden');
                if (btnCrash) btnCrash.classList.remove('hidden');
                if (btnWireless) btnWireless.classList.remove('hidden');
                if (btnFileTransfer) btnFileTransfer.classList.remove('hidden');
                if (btnMeminfo) btnMeminfo.classList.remove('hidden');
                if (advancedBadge) advancedBadge.textContent = 'Android Only';
                if (deviceSelectGroup) deviceSelectGroup.classList.remove('hidden');
            }
        });
    });

    // ── Device picker (multi-device support) ─────────
    async function refreshDevices() {
        if (!deviceSelect) return;
        try {
            const { data } = await apiFetch('/api/devices');
            const devices = (data.status === 'success' && Array.isArray(data.devices)) ? data.devices : [];

            const previous = currentDevice;
            deviceSelect.innerHTML = '';

            if (devices.length === 0) {
                const opt = document.createElement('option');
                opt.value = '';
                opt.textContent = 'No devices detected';
                deviceSelect.appendChild(opt);
                deviceSelect.disabled = true;
                currentDevice = '';
                return;
            }

            deviceSelect.disabled = false;
            devices.forEach(d => {
                const opt = document.createElement('option');
                opt.value = d.serial;
                opt.textContent = d.model ? `${d.model} (${d.serial})` : d.serial;
                deviceSelect.appendChild(opt);
            });

            if (previous && devices.some(d => d.serial === previous)) {
                deviceSelect.value = previous;
                currentDevice = previous;
            } else {
                deviceSelect.value = devices[0].serial;
                currentDevice = devices[0].serial;
            }
        } catch (e) {
            // Keep stale list on transient error
        }
    }

    if (deviceSelect) {
        deviceSelect.addEventListener('change', () => { currentDevice = deviceSelect.value; });
    }
    if (btnRefreshDevices) {
        btnRefreshDevices.addEventListener('click', refreshDevices);
    }
    refreshDevices();

    // ── Terminal helpers ─────────────────────────────
    function updateLineCount() {
        const visible = terminalOutput.querySelectorAll('.log-line:not(.hidden-filter)').length;
        const total = terminalOutput.querySelectorAll('.log-line').length;
        if (activeLevelFilter === 'all') {
            lineCount.textContent = `${total} line${total !== 1 ? 's' : ''}`;
        } else {
            lineCount.textContent = `${visible} / ${total} lines`;
        }
    }

    function matchesLevelFilter(type) {
        if (activeLevelFilter === 'all') return true;
        if (activeLevelFilter === 'error') return type === 'error' || type === 'fatal';
        return type === activeLevelFilter;
    }

    function highlightText(rawText, term) {
        if (!term) return escapeHtml(rawText);
        const escapedTerm = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
        const regex = new RegExp(`(${escapedTerm})`, 'gi');
        const parts = String(rawText).split(regex);
        return parts.map(part => {
            if (part.toLowerCase() === term.toLowerCase()) {
                return `<mark>${escapeHtml(part)}</mark>`;
            }
            return escapeHtml(part);
        }).join('');
    }

    function refreshSearchMatchCount() {
        if (!searchTerm) {
            matchCount.classList.add('hidden');
            return;
        }
        let hits = 0;
        const lowerTerm = searchTerm.toLowerCase();
        for (const div of terminalOutput.querySelectorAll('.log-line:not(.hidden-filter)')) {
            const raw = div.getAttribute('data-raw') || div.textContent || '';
            if (raw.toLowerCase().includes(lowerTerm)) {
                hits++;
            }
        }
        matchCount.textContent = `${hits} match${hits !== 1 ? 'es' : ''}`;
        matchCount.classList.remove('hidden');
    }

    function flushPendingLines() {
        renderFrameId = null;
        if (!pendingLines.length) return;

        const isNearBottom = (terminalOutput.scrollHeight - terminalOutput.scrollTop - terminalOutput.clientHeight) < 40;
        const batch = pendingLines;
        pendingLines = [];

        const toRender = batch.length > MAX_TERMINAL_LINES
            ? batch.slice(batch.length - MAX_TERMINAL_LINES)
            : batch;

        const frag = document.createDocumentFragment();
        for (const { message, type } of toRender) {
            const div = document.createElement('div');
            div.className = `log-line ${type}`;
            div.dataset.level = type;
            div.setAttribute('data-raw', message);
            if (!matchesLevelFilter(type)) {
                div.classList.add('hidden-filter');
            }
            const innerContent = highlightText(message, searchTerm);
            div.innerHTML = `<span class="${type}">${innerContent}</span>`;
            frag.appendChild(div);
        }
        terminalOutput.appendChild(frag);

        // Keep DOM lean: max 800 lines
        while (terminalOutput.children.length > MAX_TERMINAL_LINES) {
            terminalOutput.removeChild(terminalOutput.firstChild);
        }

        updateLineCount();
        if (searchTerm) {
            refreshSearchMatchCount();
        }

        // Smart auto-scroll: only scroll if user was already at/near the bottom
        if (isNearBottom) {
            terminalOutput.scrollTop = terminalOutput.scrollHeight;
        }
    }

    function logToTerminal(message, type = 'sys', { isDeviceLog = false } = {}) {
        if (isDeviceLog) {
            logBuffer.push(message);
            if (logBuffer.length > MAX_LOG_BUFFER + 2000) {
                logBuffer.splice(0, logBuffer.length - MAX_LOG_BUFFER);
            }
        }

        pendingLines.push({ message, type });
        if (!renderFrameId) {
            renderFrameId = requestAnimationFrame(flushPendingLines);
        }
    }

    // ── Log level colorizer (handles Android V/D/I/W/E/F) ──
    function parseLogLine(line) {
        const lvlMatch = line.match(/^\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}\.\d+\s+\d+\s+\d+\s+([VDIWEF])\s/);
        if (lvlMatch) {
            const lvl = lvlMatch[1];
            if (lvl === 'E' || lvl === 'F') return lvl === 'F' ? 'fatal' : 'error';
            if (lvl === 'W') return 'warn';
            if (lvl === 'I') return 'info';
            if (lvl === 'D') return 'debug';
            if (lvl === 'V') return 'verbose';
        }
        const lower = line.toLowerCase();
        if (line.includes(' F ') || lower.includes('fatal')) return 'fatal';
        if (line.includes(' E ') || lower.includes('error')) return 'error';
        if (line.includes(' W ') || lower.includes('warn')) return 'warn';
        if (line.includes(' D ')) return 'debug';
        return 'info';
    }

    // ── Level filter pills ───────────────────────────
    if (levelFilters) {
        levelFilters.addEventListener('click', (e) => {
            const pill = e.target.closest('.level-pill');
            if (!pill) return;
            activeLevelFilter = pill.dataset.level || 'all';
            levelFilters.querySelectorAll('.level-pill').forEach(p => p.classList.remove('active'));
            pill.classList.add('active');

            for (const div of terminalOutput.querySelectorAll('.log-line')) {
                const lvl = div.dataset.level || 'sys';
                div.classList.toggle('hidden-filter', !matchesLevelFilter(lvl));
            }
            updateLineCount();
            refreshSearchMatchCount();
        });
    }

    // ── Live search ──────────────────────────────────
    searchInput.addEventListener('input', (e) => {
        searchTerm = e.target.value.trim();
        searchClear.classList.toggle('hidden', !e.target.value);

        for (const div of terminalOutput.querySelectorAll('.log-line')) {
            const typeSpan = div.querySelector('span');
            const raw = div.getAttribute('data-raw') || (typeSpan ? typeSpan.textContent : div.textContent);
            if (!div.hasAttribute('data-raw')) {
                div.setAttribute('data-raw', raw);
            }

            const innerContent = highlightText(raw, searchTerm);
            if (typeSpan) {
                typeSpan.innerHTML = innerContent;
            } else {
                div.innerHTML = innerContent;
            }
        }

        refreshSearchMatchCount();
    });

    searchClear.addEventListener('click', () => {
        searchInput.value = '';
        searchInput.dispatchEvent(new Event('input'));
        searchInput.focus();
    });

    // ── Clear terminal button ────────────────────────
    btnClearTerm.addEventListener('click', () => {
        pendingLines = [];
        if (renderFrameId) {
            cancelAnimationFrame(renderFrameId);
            renderFrameId = null;
        }
        terminalOutput.innerHTML = '';
        logBuffer = [];
        updateLineCount();
        logToTerminal('Terminal cleared.', 'sys');
        refreshSearchMatchCount();
    });

    // ── Copy log ─────────────────────────────────────
    btnCopyLog.addEventListener('click', () => {
        if (!logBuffer.length) { showToast('Nothing to copy yet.', 'warn'); return; }
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(logBuffer.join('\n')).then(() => {
                showToast('Logs copied to clipboard!', 'success');
            }).catch(() => {
                showToast('Clipboard access denied by browser.', 'error');
            });
        } else {
            const ta = document.createElement('textarea');
            ta.value = logBuffer.join('\n');
            document.body.appendChild(ta);
            ta.select();
            try { document.execCommand('copy'); showToast('Logs copied!', 'success'); }
            catch { showToast('Copy failed.', 'error'); }
            document.body.removeChild(ta);
        }
    });

    // ── Download .sh script ──────────────────────────
    btnDownloadSh.addEventListener('click', () => {
        const baseName = getCleanFilename();
        const filename = `${baseName}.txt`;
        const appFilter = appFilterInput ? appFilterInput.value.trim() : '';
        const serialFlag = currentDevice ? ` -s "${currentDevice}"` : '';
        let script = '';
        if (currentOS === 'ios') {
            script = `#!/usr/bin/env bash
echo "=== OmniLog — iOS ==="
if ! command -v idevicesyslog &>/dev/null; then
    echo "libimobiledevice not installed. Run: sudo apt-get install libimobiledevice-utils"
    exit 1
fi
echo "Recording to ${filename}... Press Ctrl+C when done."
${appFilter ? `idevicesyslog | grep -i "${appFilter.replace(/"/g, '\\"')}" > "${filename}"` : `idevicesyslog > "${filename}"`}
echo "Saved to ${filename}"
`;
        } else {
            const filterFlag = appFilter ? ` -e "${appFilter.replace(/"/g, '\\"')}"` : '';
            script = `#!/usr/bin/env bash
echo "=== OmniLog — Android ==="
if ! command -v adb &>/dev/null; then
    echo "ADB not installed. Run: sudo apt-get install adb"
    exit 1
fi
echo "Clearing old logs..."
adb${serialFlag} logcat -c
echo "Recording to ${filename}... Press Ctrl+C when done."
adb${serialFlag} logcat -v threadtime${filterFlag} > "${filename}"
echo "Saved to ${filename}"
`;
        }
        const blob = new Blob([script], { type: 'text/x-sh' });
        const url  = URL.createObjectURL(blob);
        const a    = document.createElement('a');
        a.href     = url;
        a.download = 'collect_logs.sh';
        a.click();
        URL.revokeObjectURL(url);
        showToast('Shell script downloaded!', 'success');
    });

    // ── Clear logs API ───────────────────────────────
    btnClear.addEventListener('click', async () => {
        if (currentOS === 'ios') return;
        btnClear.disabled = true;
        setStepActive(stepClear);
        logToTerminal('> adb logcat -c', 'sys');

        try {
            const { data } = await apiFetch('/api/clear', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ os: currentOS, device: currentDevice })
            });

            if (data.status === 'success') {
                setStepDone(stepClear);
                logToTerminal('Device log buffer cleared successfully.', 'success');
                showToast('Old logs cleared — ready to record!', 'success');
            } else {
                setStepIdle(stepClear);
                logToTerminal(`Clear Error: ${data.message}`, 'error');
                showToast(`Clear failed: ${data.message}`, 'error');
            }
        } catch (e) {
            setStepIdle(stepClear);
            logToTerminal(`Server error: ${e.message}`, 'error');
            showToast('Cannot reach server. Is it running?', 'error');
        } finally {
            btnClear.disabled = false;
        }
    });

    function clearStreamReconnect() {
        if (streamReconnectTimer) {
            clearTimeout(streamReconnectTimer);
            streamReconnectTimer = null;
        }
    }

    function connectLogStream(retryCount = 0) {
        clearStreamReconnect();
        if (eventSource) {
            eventSource.close();
            eventSource = null;
        }
        eventSource = new EventSource('/api/stream');
        eventSource.onmessage = (event) => {
            if (!event.data) return;
            retryCount = 0;
            if (event.data.startsWith('[SYS]')) {
                const sysMsg = event.data.slice(6);
                logToTerminal(sysMsg, 'sys');
                if (sysMsg.includes('Log process ended') && isRecording) {
                    isRecording = false;
                    if (eventSource) { eventSource.close(); eventSource = null; }
                    resetUI();
                    showToast('Device log stream ended.', 'warn', 4000);
                }
            } else {
                logToTerminal(event.data, parseLogLine(event.data), { isDeviceLog: true });
            }
        };
        eventSource.onerror = async () => {
            if (eventSource) { eventSource.close(); eventSource = null; }
            if (!isRecording) return;

            try {
                const { data } = await apiFetch('/api/status');
                if (!isRecording) return;

                if (data && data.logging === true) {
                    if (retryCount === 0) {
                        logToTerminal('[Live view disconnected — server is still capturing to disk; reconnecting...]', 'sys');
                    }
                    const delay = Math.min(1000 * (retryCount + 1), 5000);
                    streamReconnectTimer = setTimeout(() => {
                        if (isRecording) connectLogStream(retryCount + 1);
                    }, delay);
                    return;
                }
                if (data && data.logging === false) {
                    isRecording = false;
                    resetUI();
                    showToast('Log capture ended on server.', 'warn', 4000);
                    return;
                }
            } catch (e) {
                if (!isRecording) return;
            }

            if (retryCount < 5) {
                if (retryCount === 0) {
                    logToTerminal('[Stream disconnected — attempting reconnect...]', 'sys');
                }
                const delay = Math.min(1000 * (retryCount + 1), 5000);
                streamReconnectTimer = setTimeout(() => {
                    if (isRecording) connectLogStream(retryCount + 1);
                }, delay);
            } else {
                isRecording = false;
                logToTerminal('[Stream disconnected]', 'sys');
                resetUI();
                showToast('Lost connection to log stream.', 'warn', 4000);
            }
        };
    }

    // ── Start logging API ────────────────────────────
    btnStart.addEventListener('click', async () => {
        const filename = getCleanFilename();
        if (statusResetTimer) {
            clearTimeout(statusResetTimer);
            statusResetTimer = null;
        }

        btnStart.disabled = true;
        btnClear.disabled = true;
        btnStop.disabled  = true;
        setStepActive(stepStart);
        setStepDisabled(stepClear);

        const appFilter = appFilterInput ? appFilterInput.value.trim() : '';

        if (currentOS === 'ios') {
            const filterText = appFilter ? ` | filter: ${appFilter}` : '';
            logToTerminal(`> idevicesyslog${filterText} > ${filename}.txt`, 'sys');
        } else {
            const filterText = appFilter ? ` | filter: ${appFilter}` : '';
            logToTerminal(`> adb logcat -v threadtime${filterText} > ${filename}.txt`, 'sys');
        }

        try {
            const { data } = await apiFetch('/api/start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ filename, os: currentOS, app_filter: appFilter, device: currentDevice })
            });

            if (data.status === 'success') {
                isRecording = true;
                btnStop.disabled = false;
                setStepDone(stepStart);
                setStepActive(stepStop);
                recordingBar.classList.remove('hidden');
                setStatus('recording', 'Recording');

                showToast('Recording started — reproduce your bug now!', 'info', 5000);

                logBuffer = [];
                connectLogStream();
            } else {
                logToTerminal(`Start Error: ${data.message}`, 'error');
                showToast(`Failed to start: ${data.message}`, 'error');
                resetUI();
            }
        } catch (e) {
            logToTerminal(`Server error: ${e.message}`, 'error');
            showToast('Cannot reach server. Is it running?', 'error');
            resetUI();
        }
    });

    // ── Stop logging ─────────────────────────────────
    async function stopLogging(forceUIReset = false) {
        if (!isRecording && !forceUIReset) return;

        const filename = getCleanFilename();
        isRecording = false;

        clearStreamReconnect();
        if (eventSource) { eventSource.close(); eventSource = null; }

        logToTerminal('^C', 'sys');

        if (!forceUIReset) {
            try {
                await apiFetch('/api/stop', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: '{}'
                });
                resetUI({ keepStatus: true, keepStepDone: true });
                setStatus('success', 'Saved');
                logToTerminal(`Log saved to collected_data/${filename}/`, 'success');
                showToast(`Saved to collected_data/${filename}/`, 'success', 5000);

                statusResetTimer = setTimeout(() => {
                    statusResetTimer = null;
                    if (!isRecording) {
                        setStatus('idle', 'Idle');
                        setStepIdle(stepStop);
                    }
                }, 4000);
                return;
            } catch (e) {
                logToTerminal(`Error stopping: ${e.message}`, 'error');
                showToast(`Stop failed: ${e.message}`, 'error');
            }
        }
        resetUI();
    }

    function resetUI({ keepStatus = false, keepStepDone = false } = {}) {
        btnStart.disabled = false;
        btnStop.disabled  = true;
        if (currentOS !== 'ios') btnClear.disabled = false;
        recordingBar.classList.add('hidden');
        setStepIdle(stepStart);
        if (keepStepDone) {
            setStepDone(stepStop);
        } else {
            setStepIdle(stepStop);
        }
        if (currentOS !== 'ios') setStepIdle(stepClear);
        if (!keepStatus) setStatus('idle', 'Idle');
    }

    btnStop.addEventListener('click', () => stopLogging());

    // Ctrl+C shortcut
    document.addEventListener('keydown', (e) => {
        if (e.ctrlKey && (e.key === 'c' || e.key === 'C') && isRecording) {
            const activeTag = document.activeElement ? document.activeElement.tagName : '';
            if (activeTag === 'INPUT' || activeTag === 'TEXTAREA' || activeTag === 'SELECT') return;
            if (!window.getSelection().toString()) {
                e.preventDefault();
                stopLogging();
            }
        }
    });

    // ── Modal Management ─────────────────────────────
    let stopMeminfoPollingFn = () => {};

    function closeAllModals() {
        document.querySelectorAll('.modal-overlay:not(.hidden)').forEach(m => m.classList.add('hidden'));
        stopMeminfoPollingFn();
    }

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape') {
            closeAllModals();
        }
    });

    document.querySelectorAll('.modal-overlay').forEach(overlay => {
        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) {
                closeAllModals();
            }
        });
    });

    // ── Advanced: Screenshot ─────────────────────────
    btnScreenshot.addEventListener('click', async () => {
        btnScreenshot.disabled = true;
        logToTerminal(`> ${currentOS === 'ios' ? 'idevicescreenshot' : 'adb exec-out screencap -p'} screenshot.png`, 'sys');
        try {
            const filename = getCleanFilename();
            const { data } = await apiFetch('/api/screenshot', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ filename, os: currentOS, device: currentDevice })
            });
            if (data.status === 'success') {
                logToTerminal(data.message, 'success');
                showToast(data.message, 'success');
            } else {
                logToTerminal(`Screenshot Error: ${data.message}`, 'error');
                showToast(`Screenshot failed: ${data.message}`, 'error');
            }
        } catch (e) {
            logToTerminal(`Error: ${e.message}`, 'error');
            showToast('Server error during screenshot.', 'error');
        } finally {
            btnScreenshot.disabled = false;
        }
    });

    // ── Advanced: Screen Record ──────────────────────
    let recordTimerInterval = null;
    let recordStartTime = 0;
    const recordTimerDesc = $('record-timer-desc');

    function updateRecordTimer() {
        if (!recordTimerDesc) return;
        const elapsed = Math.floor((Date.now() - recordStartTime) / 1000);
        const m = String(Math.floor(elapsed / 60)).padStart(2, '0');
        const s = String(elapsed % 60).padStart(2, '0');
        if (elapsed >= 180) {
            recordTimerDesc.textContent = `${m}:${s} (3m max limit reached)`;
        } else {
            recordTimerDesc.textContent = `${m}:${s} - Tap to stop`;
        }
    }

    function clearRecordTimer() {
        if (recordTimerInterval) clearInterval(recordTimerInterval);
        recordTimerInterval = null;
        if (recordTimerDesc) recordTimerDesc.textContent = 'Save video to collected_data';
    }

    btnRecordStart.addEventListener('click', async () => {
        btnRecordStart.disabled = true;
        logToTerminal('> adb shell screenrecord /sdcard/bug_record.mp4', 'sys');
        try {
            const filename = getCleanFilename();
            const { data } = await apiFetch('/api/record/start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ filename, os: currentOS, device: currentDevice })
            });
            if (data.status === 'success') {
                isScreenRecording = true;
                logToTerminal('Screen recording started on device.', 'sys');
                showToast('Screen recording — tap Stop when done.', 'info');

                recordStartTime = Date.now();
                updateRecordTimer();
                recordTimerInterval = setInterval(updateRecordTimer, 1000);

                btnRecordStart.classList.add('hidden');
                btnRecordStop.classList.remove('hidden');
                btnRecordStop.disabled = false;
            } else {
                logToTerminal(`Record Error: ${data.message}`, 'error');
                showToast(`Record failed: ${data.message}`, 'error');
                btnRecordStart.disabled = false;
            }
        } catch (e) {
            logToTerminal(`Error: ${e.message}`, 'error');
            showToast('Server error starting recording.', 'error');
            btnRecordStart.disabled = false;
        }
    });

    btnRecordStop.addEventListener('click', async () => {
        btnRecordStop.disabled = true;
        logToTerminal('Stopping screen record and pulling video...', 'sys');
        try {
            const filename = getCleanFilename();
            const { data } = await apiFetch('/api/record/stop', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ filename, os: currentOS, device: currentDevice })
            });
            if (data.status === 'success') {
                logToTerminal(data.message, 'success');
                showToast(data.message, 'success');
            } else {
                logToTerminal(`Record Stop Error: ${data.message}`, 'error');
                showToast(`Stop failed: ${data.message}`, 'error');
            }
        } catch (e) {
            logToTerminal(`Error: ${e.message}`, 'error');
            showToast('Server error stopping recording.', 'error');
        } finally {
            isScreenRecording = false;
            clearRecordTimer();
            btnRecordStop.classList.add('hidden');
            btnRecordStart.classList.remove('hidden');
            btnRecordStart.disabled = false;
        }
    });

    // ── System Health Check ─────────────────────────
    if (btnHealthCheck) {
        btnHealthCheck.addEventListener('click', async () => {
            btnHealthCheck.disabled = true;
            logToTerminal('Running System Health Check...', 'sys');
            try {
                const { data } = await apiFetch(`/api/health?os=${encodeURIComponent(currentOS)}&device=${encodeURIComponent(currentDevice)}`);
                if (data.connected) {
                    logToTerminal(`Health Check Pass: ${data.message}`, 'success');
                    showToast(data.message, 'success');
                    if (currentOS === 'android') refreshDevices();
                } else {
                    logToTerminal(`Health Check Fail: ${data.message}`, 'error');
                    showToast(data.message, 'error');
                }
            } catch (e) {
                logToTerminal(`Health Check Error: ${e.message}`, 'error');
                showToast('Server error during health check.', 'error');
            } finally {
                btnHealthCheck.disabled = false;
            }
        });
    }

    // ── Advanced: Crash log ──────────────────────────
    btnCrash.addEventListener('click', async () => {
        btnCrash.disabled = true;
        logToTerminal('> adb logcat -b crash -d', 'sys');
        try {
            const filename = getCleanFilename();
            const { data } = await apiFetch('/api/crash', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ filename, os: currentOS, device: currentDevice })
            });
            if (data.status === 'success') {
                logToTerminal(data.message, 'success');
                showToast(data.message, 'success');
            } else {
                logToTerminal(`Crash Error: ${data.message}`, 'error');
                showToast(`Crash dump failed: ${data.message}`, 'error');
            }
        } catch (e) {
            logToTerminal(`Error: ${e.message}`, 'error');
            showToast('Server error.', 'error');
        } finally {
            btnCrash.disabled = false;
        }
    });

    // ── Advanced: Wireless Connect Modal ─────────────
    const modalWireless         = $('wireless-modal');
    const btnWirelessClose      = $('btn-wireless-close');
    const tabConnect            = $('tab-wireless-connect');
    const tabPair               = $('tab-wireless-pair');
    const tabUsb                = $('tab-wireless-usb');
    const secConnect            = $('wireless-connect-section');
    const secPair               = $('wireless-pair-section');
    const secUsb                = $('wireless-usb-section');
    const inputWirelessIp       = $('wireless-ip');
    const btnWirelessConnect    = $('btn-wireless-connect');
    const btnWirelessDisconnect = $('btn-wireless-disconnect');
    const inputPairIp           = $('pair-ip');
    const inputPairCode         = $('pair-code');
    const btnPairSubmit         = $('btn-wireless-pair-submit');
    const btnTcpip              = $('btn-wireless-tcpip');

    if (btnWireless && modalWireless) {
        const switchTab = (activeTab, activeSec) => {
            [tabConnect, tabPair, tabUsb].forEach(t => {
                t.classList.remove('btn-primary');
                t.classList.add('btn-outline');
            });
            activeTab.classList.remove('btn-outline');
            activeTab.classList.add('btn-primary');

            [secConnect, secPair, secUsb].forEach(s => s.classList.add('hidden'));
            activeSec.classList.remove('hidden');
        };

        tabConnect.addEventListener('click', () => switchTab(tabConnect, secConnect));
        tabPair.addEventListener('click', () => switchTab(tabPair, secPair));
        tabUsb.addEventListener('click', () => switchTab(tabUsb, secUsb));

        btnWireless.addEventListener('click', () => {
            modalWireless.classList.remove('hidden');
            switchTab(tabConnect, secConnect);
            inputWirelessIp.focus();
        });

        const closeWirelessModal = () => {
            modalWireless.classList.add('hidden');
        };
        if (btnWirelessClose) btnWirelessClose.addEventListener('click', closeWirelessModal);

        btnWirelessConnect.addEventListener('click', async () => {
            const ip = inputWirelessIp.value.trim();
            if (!ip || ip === '192.168.') {
                showToast('Please enter a valid IP address', 'warn');
                return;
            }
            closeWirelessModal();
            btnWireless.disabled = true;
            logToTerminal(`> adb connect ${ip}`, 'sys');
            try {
                const { data } = await apiFetch('/api/connect_wireless', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ ip })
                });
                if (data.status === 'success') {
                    logToTerminal(data.message, 'success');
                    showToast(data.message, 'success');
                    refreshDevices();
                } else {
                    logToTerminal(`Connect Error: ${data.message}`, 'error');
                    showToast(`Connection failed: ${data.message}`, 'error');
                }
            } catch (e) {
                logToTerminal(`Error: ${e.message}`, 'error');
                showToast('Server error.', 'error');
            } finally {
                btnWireless.disabled = false;
            }
        });

        if (inputWirelessIp) {
            inputWirelessIp.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') btnWirelessConnect.click();
            });
        }

        if (btnWirelessDisconnect) {
            btnWirelessDisconnect.addEventListener('click', async () => {
                closeWirelessModal();
                btnWireless.disabled = true;
                logToTerminal('> adb disconnect', 'sys');
                try {
                    const { data } = await apiFetch('/api/disconnect_wireless', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({})
                    });
                    if (data.status === 'success') {
                        logToTerminal(data.message, 'success');
                        showToast('Disconnected all wireless devices', 'success');
                        refreshDevices();
                    } else {
                        logToTerminal(`Disconnect Error: ${data.message}`, 'error');
                        showToast(`Disconnect failed: ${data.message}`, 'error');
                    }
                } catch (e) {
                    logToTerminal(`Error: ${e.message}`, 'error');
                    showToast('Server error.', 'error');
                } finally {
                    btnWireless.disabled = false;
                }
            });
        }

        if (btnPairSubmit) {
            btnPairSubmit.addEventListener('click', async () => {
                const ip = inputPairIp.value.trim();
                const code = inputPairCode.value.trim();
                if (!ip || !code) {
                    showToast('IP/Port and Pairing Code are required', 'warn');
                    return;
                }

                btnPairSubmit.disabled = true;
                logToTerminal(`> adb pair ${ip} ******`, 'sys');
                try {
                    const { data } = await apiFetch('/api/wireless/pair', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ ip, code })
                    });
                    if (data.status === 'success') {
                        logToTerminal(data.message, 'success');
                        showToast(data.message, 'success');
                        inputWirelessIp.value = ip.split(':')[0];
                        switchTab(tabConnect, secConnect);
                    } else {
                        logToTerminal(`Pair Error: ${data.message}`, 'error');
                        showToast(`Pairing failed: ${data.message}`, 'error');
                    }
                } catch (e) {
                    logToTerminal(`Error: ${e.message}`, 'error');
                    showToast('Server error.', 'error');
                } finally {
                    btnPairSubmit.disabled = false;
                }
            });

            [inputPairIp, inputPairCode].forEach(inp => {
                if (inp) {
                    inp.addEventListener('keydown', (e) => {
                        if (e.key === 'Enter') btnPairSubmit.click();
                    });
                }
            });
        }

        if (btnTcpip) {
            btnTcpip.addEventListener('click', async () => {
                btnTcpip.disabled = true;
                logToTerminal('> adb tcpip 5555', 'sys');
                try {
                    const { data } = await apiFetch('/api/wireless/tcpip', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ device: currentDevice })
                    });
                    if (data.status === 'success') {
                        logToTerminal(data.message, 'success');
                        showToast(data.message, 'success');
                        switchTab(tabConnect, secConnect);
                    } else {
                        logToTerminal(`TCP Mode Error: ${data.message}`, 'error');
                        showToast(`TCP failed: ${data.message}`, 'error');
                    }
                } catch (e) {
                    logToTerminal(`Error: ${e.message}`, 'error');
                    showToast('Server error.', 'error');
                } finally {
                    btnTcpip.disabled = false;
                }
            });
        }
    }

    // ── File Transfer ────────────────────────────────
    const modalFileTransfer     = $('file-transfer-modal');
    const btnFileTransferClose  = $('btn-file-transfer-close');
    const tabPush               = $('tab-push');
    const tabPull               = $('tab-pull');
    const sectionPush           = $('file-push-section');
    const sectionPull           = $('file-pull-section');
    const fileDropZone          = $('file-drop-zone');
    const fileInput             = $('file-input');
    const btnPullList           = $('btn-pull-list');
    const pullPath              = $('pull-path');
    const fileListContainer     = $('file-list-container');
    const btnPullUp             = $('btn-pull-up');
    const btnPullHome           = $('btn-pull-home');
    const pullBreadcrumbs       = $('pull-breadcrumbs');

    if (btnFileTransfer && modalFileTransfer) {
        btnFileTransfer.addEventListener('click', () => {
            modalFileTransfer.classList.remove('hidden');
        });
    }

    if (btnFileTransferClose && modalFileTransfer) {
        btnFileTransferClose.addEventListener('click', () => {
            modalFileTransfer.classList.add('hidden');
        });
    }

    if (tabPush && tabPull) {
        tabPush.addEventListener('click', () => {
            tabPush.classList.replace('btn-outline', 'btn-primary');
            tabPull.classList.replace('btn-primary', 'btn-outline');
            sectionPush.classList.remove('hidden');
            sectionPull.classList.add('hidden');
        });
        tabPull.addEventListener('click', () => {
            tabPull.classList.replace('btn-outline', 'btn-primary');
            tabPush.classList.replace('btn-primary', 'btn-outline');
            sectionPull.classList.remove('hidden');
            sectionPush.classList.add('hidden');
            loadFileList();
        });
    }

    if (fileDropZone) {
        const preventDefaults = (e) => { e.preventDefault(); e.stopPropagation(); };
        ['dragenter', 'dragover', 'dragleave', 'drop'].forEach(eventName => {
            fileDropZone.addEventListener(eventName, preventDefaults, false);
        });

        ['dragenter', 'dragover'].forEach(eventName => {
            fileDropZone.addEventListener(eventName, () => fileDropZone.classList.add('dragover'), false);
        });
        ['dragleave', 'drop'].forEach(eventName => {
            fileDropZone.addEventListener(eventName, () => fileDropZone.classList.remove('dragover'), false);
        });

        fileDropZone.addEventListener('drop', (e) => {
            handleFiles(e.dataTransfer.files);
        });

        fileDropZone.addEventListener('click', () => {
            if (!isUploading) fileInput.click();
        });
        fileInput.addEventListener('change', function() {
            handleFiles(this.files);
        });
    }

    async function handleFiles(files) {
        if (!files || files.length === 0 || isUploading) return;
        isUploading = true;
        const dropLabel = fileDropZone.querySelector('p');
        const total = files.length;

        try {
            for (let i = 0; i < total; i++) {
                const file = files[i];
                const formData = new FormData();
                formData.append('file', file);
                formData.append('device', currentDevice);

                const progressPrefix = total > 1 ? `(${i + 1}/${total}) ` : '';
                logToTerminal(`Uploading ${progressPrefix}${file.name} to device...`, 'sys');
                if (dropLabel) dropLabel.textContent = `Uploading ${progressPrefix}${file.name}...`;

                try {
                    const { data } = await apiFetch('/api/files/push', {
                        method: 'POST',
                        body: formData
                    });
                    if (data.status === 'success') {
                        showToast(data.message, 'success');
                        logToTerminal(data.message, 'success');
                    } else {
                        showToast(`Push failed: ${data.message}`, 'error');
                        logToTerminal(`Push failed: ${data.message}`, 'error');
                    }
                } catch (e) {
                    showToast('Server error uploading file', 'error');
                    logToTerminal(`Error: ${e.message}`, 'error');
                }
            }
        } finally {
            isUploading = false;
            if (dropLabel) dropLabel.textContent = 'Drop files here or click to upload';
            fileInput.value = '';
        }
    }

    // Pull Logic
    if (btnPullList) {
        btnPullList.addEventListener('click', loadFileList);
        pullPath.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') loadFileList();
        });
    }

    if (btnPullUp) {
        btnPullUp.addEventListener('click', () => {
            const current = pullPath.value.trim();
            pullPath.value = getParentDirectory(current);
            loadFileList();
        });
    }

    if (btnPullHome) {
        btnPullHome.addEventListener('click', () => {
            pullPath.value = '/sdcard/Download/';
            loadFileList();
        });
    }

    function getParentDirectory(path) {
        let trimmed = path.trim().replace(/\/+$/, '');
        if (!trimmed || trimmed === '/' || trimmed === '.') {
            return '/';
        }
        let parts = trimmed.split('/');
        parts.pop();
        let parent = parts.join('/');
        if (!parent) parent = '/';
        if (!parent.endsWith('/')) parent += '/';
        return parent;
    }

    async function loadFileList() {
        const path = pullPath.value.trim() || '/sdcard/Download/';
        fileListContainer.innerHTML = '<div style="padding: 1rem; text-align: center; color: var(--text-muted);">Loading...</div>';
        try {
            const { data } = await apiFetch('/api/files/list', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ path, device: currentDevice })
            });

            if (data.status === 'success') {
                pullPath.value = data.path;
                if (pullBreadcrumbs) {
                    pullBreadcrumbs.textContent = data.path;
                }
                if (btnPullUp) {
                    btnPullUp.disabled = (data.path === '/' || data.path === '');
                }
                renderFileList(data.files, data.path);
            } else {
                fileListContainer.innerHTML = `<div style="padding: 1rem; color: var(--color-danger);">${escapeHtml(data.message)}</div>`;
            }
        } catch (e) {
            fileListContainer.innerHTML = `<div style="padding: 1rem; color: var(--color-danger);">Error: ${escapeHtml(e.message)}</div>`;
        }
    }

    async function downloadDeviceFile(remotePath, filename) {
        logToTerminal(`Pulling ${remotePath}...`, 'sys');
        showToast(`Pulling ${filename}...`, 'info');
        try {
            const url = `/api/files/pull?path=${encodeURIComponent(remotePath)}&device=${encodeURIComponent(currentDevice)}`;
            const res = await fetch(url);
            if (!res.ok) {
                const contentType = res.headers.get('content-type') || '';
                let errMsg = `HTTP ${res.status}`;
                if (contentType.includes('application/json')) {
                    const errJson = await res.json();
                    errMsg = errJson.message || errMsg;
                } else {
                    errMsg = (await res.text()).slice(0, 120) || errMsg;
                }
                showToast(`Pull failed: ${errMsg}`, 'error');
                logToTerminal(`Pull failed: ${errMsg}`, 'error');
                return;
            }
            const blob = await res.blob();
            const blobUrl = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = blobUrl;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            setTimeout(() => URL.revokeObjectURL(blobUrl), 1000);
            showToast(`Downloaded ${filename}`, 'success');
            logToTerminal(`Downloaded ${filename}`, 'success');
        } catch (e) {
            showToast(`Pull failed: ${e.message}`, 'error');
            logToTerminal(`Pull failed: ${e.message}`, 'error');
        }
    }

    function renderFileList(files, currentPath) {
        fileListContainer.innerHTML = '';
        if (files.length === 0) {
            fileListContainer.innerHTML = '<div style="padding: 1rem; text-align: center; color: var(--text-muted);">Empty folder</div>';
            return;
        }

        files.sort((a, b) => {
            if (a.is_dir && !b.is_dir) return -1;
            if (!a.is_dir && b.is_dir) return 1;
            return a.name.localeCompare(b.name);
        });

        files.forEach(f => {
            const div = document.createElement('div');
            div.className = 'file-item';

            const icon = f.is_dir
                ? `<svg class="file-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg>`
                : `<svg class="file-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"></path><polyline points="13 2 13 9 20 9"></polyline></svg>`;

            div.innerHTML = `${icon} <span style="flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">${escapeHtml(f.name)}</span>`;

            div.addEventListener('click', () => {
                const newPath = currentPath.endsWith('/') ? currentPath + f.name : currentPath + '/' + f.name;
                if (f.is_dir) {
                    pullPath.value = newPath + '/';
                    loadFileList();
                } else {
                    downloadDeviceFile(newPath, f.name);
                }
            });
            fileListContainer.appendChild(div);
        });
    }

    // ── Advanced: Memory Monitor (dumpsys meminfo) ───
    const modalMeminfo         = $('meminfo-modal');
    const btnMeminfoClose      = $('btn-meminfo-close');
    const inputMeminfoPackage  = $('meminfo-package');
    const btnMeminfoSnapshot   = $('btn-meminfo-snapshot');
    const btnMeminfoPollToggle = $('btn-meminfo-poll-toggle');
    const btnMeminfoClear      = $('btn-meminfo-clear');
    const meminfoOutput        = $('meminfo-output');
    const meminfoStatusText    = $('meminfo-status-text');

    let meminfoPollTimer       = null;
    let isMeminfoPolling       = false;
    let isMeminfoFetching      = false;
    let meminfoConsecutiveErrs = 0;

    if (btnMeminfo && modalMeminfo) {
        btnMeminfo.addEventListener('click', () => {
            if (currentOS === 'ios') {
                showToast('Memory Monitor is only supported for Android devices.', 'warn');
                return;
            }
            if (appFilterInput && appFilterInput.value.trim() && !inputMeminfoPackage.value.trim()) {
                inputMeminfoPackage.value = appFilterInput.value.trim();
            }
            modalMeminfo.classList.remove('hidden');
            inputMeminfoPackage.focus();
        });

        function stopMeminfoPolling() {
            isMeminfoPolling = false;
            if (meminfoPollTimer) {
                clearTimeout(meminfoPollTimer);
                meminfoPollTimer = null;
            }
            meminfoConsecutiveErrs = 0;
            btnMeminfoPollToggle.textContent = 'Start Polling (5s)';
            btnMeminfoPollToggle.classList.remove('btn-primary');
            btnMeminfoPollToggle.classList.add('btn-outline');
        }
        stopMeminfoPollingFn = stopMeminfoPolling;

        const closeMeminfoModal = () => {
            modalMeminfo.classList.add('hidden');
            stopMeminfoPolling();
        };

        if (btnMeminfoClose) btnMeminfoClose.addEventListener('click', closeMeminfoModal);

        async function fetchMeminfo(saveToFile = true) {
            if (isMeminfoFetching) return;
            isMeminfoFetching = true;
            btnMeminfoSnapshot.disabled = true;

            const pkg = inputMeminfoPackage.value.trim();
            const filename = getCleanFilename();
            const cmdText = pkg ? `> adb shell dumpsys meminfo ${pkg}` : `> adb shell dumpsys meminfo`;

            meminfoStatusText.textContent = `Fetching meminfo${pkg ? ` for ${pkg}` : ''}...`;

            try {
                const { data } = await apiFetch('/api/meminfo', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        package: pkg,
                        filename,
                        device: currentDevice,
                        os: currentOS,
                        save: saveToFile
                    })
                });

                if (data.status === 'success') {
                    meminfoConsecutiveErrs = 0;
                    const timeStr = new Date().toLocaleTimeString();
                    meminfoOutput.textContent = `=== [${timeStr}] meminfo (${data.package}) ===\n\n${data.meminfo}`;
                    meminfoStatusText.textContent = `[${timeStr}] ${data.message}`;
                    logToTerminal(`${cmdText} -> ${data.message}`, 'success');
                    if (saveToFile) {
                        showToast('Meminfo snapshot saved!', 'success');
                    }
                } else {
                    meminfoConsecutiveErrs++;
                    meminfoStatusText.textContent = `Error: ${data.message}`;
                    meminfoOutput.textContent = `[Error] ${data.message}`;
                    logToTerminal(`Meminfo Error: ${data.message}`, 'error');
                    showToast(`Meminfo failed: ${data.message}`, 'error');
                }
            } catch (e) {
                meminfoConsecutiveErrs++;
                meminfoStatusText.textContent = `Server error: ${e.message}`;
                meminfoOutput.textContent = `[Server Error] ${e.message}`;
                logToTerminal(`Meminfo Error: ${e.message}`, 'error');
                showToast('Server error running meminfo.', 'error');
            } finally {
                isMeminfoFetching = false;
                btnMeminfoSnapshot.disabled = false;

                if (isMeminfoPolling) {
                    if (meminfoConsecutiveErrs >= 3) {
                        stopMeminfoPolling();
                        meminfoStatusText.textContent = 'Polling stopped after 3 consecutive errors.';
                        showToast('Memory polling stopped after repeated errors.', 'warn');
                    } else {
                        meminfoPollTimer = setTimeout(() => fetchMeminfo(false), 5000);
                    }
                }
            }
        }

        btnMeminfoSnapshot.addEventListener('click', () => {
            fetchMeminfo(true);
        });

        if (inputMeminfoPackage) {
            inputMeminfoPackage.addEventListener('keydown', (e) => {
                if (e.key === 'Enter') fetchMeminfo(true);
            });
        }

        btnMeminfoPollToggle.addEventListener('click', () => {
            if (isMeminfoPolling) {
                stopMeminfoPolling();
                meminfoStatusText.textContent = 'Live polling stopped.';
            } else {
                isMeminfoPolling = true;
                meminfoConsecutiveErrs = 0;
                btnMeminfoPollToggle.textContent = 'Stop Polling';
                btnMeminfoPollToggle.classList.remove('btn-outline');
                btnMeminfoPollToggle.classList.add('btn-primary');
                meminfoStatusText.textContent = 'Live polling active (every 5s)...';
                fetchMeminfo(false);
            }
        });

        btnMeminfoClear.addEventListener('click', () => {
            meminfoOutput.textContent = 'Output cleared.';
            meminfoStatusText.textContent = 'Ready.';
        });
    }

    // ── Sync active server capture state on load ─────
    async function syncServerStatus() {
        try {
            const { data } = await apiFetch('/api/status');
            if (!data || data.status !== 'ok') return;
            if (data.logging && !isRecording) {
                isRecording = true;
                btnStart.disabled = true;
                btnClear.disabled = true;
                btnStop.disabled = false;
                setStepDone(stepStart);
                setStepActive(stepStop);
                setStepDisabled(stepClear);
                recordingBar.classList.remove('hidden');
                setStatus('recording', 'Recording');
                logToTerminal('[Resumed active log capture session from server]', 'sys');
                connectLogStream();
            }
            if (data.recording && !isScreenRecording) {
                isScreenRecording = true;
                btnRecordStart.classList.add('hidden');
                btnRecordStop.classList.remove('hidden');
                btnRecordStop.disabled = false;
            }
        } catch (e) {
            // Ignore on initial load if server isn't reachable yet
        }
    }
    syncServerStatus();

    // ── Heartbeat & Auto-Shutdown on Window Close ────
    function sendHeartbeat() {
        fetch(`/api/heartbeat?client_id=${encodeURIComponent(clientId)}`).catch(() => {});
    }

    sendHeartbeat();
    setInterval(sendHeartbeat, 2500);

    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
            sendHeartbeat();
        }
    });

    window.addEventListener('pagehide', () => {
        const url = `/api/tab_closed?client_id=${encodeURIComponent(clientId)}`;
        const payload = JSON.stringify({ client_id: clientId });
        if (navigator.sendBeacon) {
            navigator.sendBeacon(url, payload);
        } else {
            fetch(url, { method: 'POST', keepalive: true, body: payload }).catch(() => {});
        }
    });

}); // end DOMContentLoaded
