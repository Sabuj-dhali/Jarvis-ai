// static/js/jarvis_front.js
// Jarvis front-end (Mode A) — full, robust implementation.
// Features:
// - Browser mic (Web Speech API) + waveform visualizer
// - Browser speech synthesis for replies (toggleable)
// - Backend voice toggle (calls /api/voice/start and /api/voice/stop)
// - Send commands to /process
// - Dashboard: filters, pagination, clear, download, chart
// - Dark mode, shortcuts, toasts

(() => {
  const $ = (sel, root = document) => (root || document).querySelector(sel);
  const $$ = (sel, root = document) => Array.from((root || document).querySelectorAll(sel));
  const isDashboard = () => window.location.pathname && (window.location.pathname.startsWith('/dashboard') || window.location.endsWith('/dashboard'));

  // Elements (may be null on pages that don't include them)
  const input = $('#commandInput');
  const sendBtn = $('#sendBtn');
  const micBtn = $('#micBtn');
  const responseDiv = $('#response');

  const logsContainer = $('#dashboard-logs');
  const filterType = $('#filterType');
  const filterTime = $('#filterTime');
  const clearLogsBtn = $('#clearLogsBtn');
  const downloadBtn = $('#downloadBtn');
  const prevBtn = $('#prevPage');
  const nextBtn = $('#nextPage');
  const pageSizeSelect = $('#pageSize');
  const pauseAuto = $('#pauseAuto');
  const darkToggle = $('#darkToggle');

  // Wave canvas
  const waveCanvas = $('#waveCanvas');

  // State
  let audioCtx, analyser, sourceNode, dataArray, rafId;
  let activityChart = null;
  let page = 0;
  let PAGE_SIZE = 12;
  let autoRefreshId = null;
  const AUTO_INTERVAL = 3000;

  // ---------- Utilities ----------
  function getToastContainer(){
    let el = document.getElementById('jf_toast');
    if (!el) {
      el = document.createElement('div');
      el.id = 'jf_toast';
      Object.assign(el.style, { position: 'fixed', right: '20px', bottom: '20px', zIndex: 2000, maxWidth: '360px' });
      document.body.appendChild(el);
    }
    return el;
  }

  function showToast(title, body, type='default', timeout=3200){
    const container = getToastContainer();
    const t = document.createElement('div');
    t.className = 'jf_toast_item shadow-sm';
    Object.assign(t.style, { background: '#fff', color: '#111', padding: '10px 12px', borderRadius: '8px', marginTop: '10px', boxShadow: '0 6px 22px rgba(0,0,0,0.08)', fontSize: '14px' });
    if (type === 'danger') t.style.borderLeft = '4px solid #d9534f';
    if (type === 'info') t.style.borderLeft = '4px solid #0b2545';
    if (type === 'success') t.style.borderLeft = '4px solid #2ee6b6';
    t.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center"><strong style="font-size:14px">${escapeHtml(title)}</strong><button aria-label='close' class='btn-close btn-close-white ms-2' style='filter:invert(1);opacity:.6'></button></div><div style='margin-top:6px'>${escapeHtml(body)}</div>`;
    container.appendChild(t);
    const closeBtn = t.querySelector('.btn-close');
    closeBtn.addEventListener('click', ()=> t.remove());
    setTimeout(()=>{ try{ t.style.transition='opacity .25s'; t.style.opacity='0'; setTimeout(()=>t.remove(),300);}catch(e){} }, timeout);
  }

  function escapeHtml(s=''){ return String(s).replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m])); }

  async function safeFetch(url, opts={}, retries=1, backoff=300){
    for (let i=0;i<=retries;i++){
      try {
        const res = await fetch(url, opts);
        if (!res.ok) throw new Error('HTTP ' + res.status);
        return res;
      } catch (err) {
        if (i === retries) throw err;
        await new Promise(r => setTimeout(r, backoff*(i+1)));
      }
    }
  }

  function pulseButton(btn){ if(!btn) return; btn.animate([{transform:'scale(1)'},{transform:'scale(1.03)'},{transform:'scale(1)'}],{duration:220}); }

  // ---------- Navbar toggles (robust) ----------
  function ensureNavbarTogglesAndHandlers() {
    // Poll until navbar element exists, then attach
    const navSelectorCandidates = [
      '.navbar .navbar-collapse .navbar-nav',
      '.navbar .container',
      '.navbar'
    ];
    let navContainer = null;
    for (const sel of navSelectorCandidates) {
      navContainer = document.querySelector(sel);
      if (navContainer) break;
    }
    if (!navContainer) {
      // try again shortly
      setTimeout(ensureNavbarTogglesAndHandlers, 120);
      return;
    }

    // VoiceReply toggle (browser TTS)
    let vBtn = document.getElementById('voiceReplyToggle');
    if (!vBtn) {
      const li = document.createElement('li'); li.className = 'nav-item ms-2';
      vBtn = document.createElement('button');
      vBtn.id = 'voiceReplyToggle';
      vBtn.className = 'btn btn-outline-light btn-sm';
      li.appendChild(vBtn);
      navContainer.appendChild(li);
    }
    // initialize
    const vOn = localStorage.getItem('jarvis_voice_reply') !== 'false';
    vBtn.textContent = vOn ? 'VoiceReply: On' : 'VoiceReply: Off';
    vBtn.title = 'Toggle browser spoken replies';
    vBtn.onclick = () => {
      const cur = localStorage.getItem('jarvis_voice_reply') !== 'false';
      localStorage.setItem('jarvis_voice_reply', cur ? 'false' : 'true');
      vBtn.textContent = cur ? 'VoiceReply: Off' : 'VoiceReply: On';
      showToast('VoiceReply', cur ? 'Browser voice replies OFF' : 'Browser voice replies ON', 'info');
    };

    // BackendVoice toggle (server-side voice thread)
    let bBtn = document.getElementById('backendVoiceToggle');
    if (!bBtn) {
      const li2 = document.createElement('li'); li2.className = 'nav-item ms-2';
      bBtn = document.createElement('button');
      bBtn.id = 'backendVoiceToggle';
      bBtn.className = 'btn btn-outline-warning btn-sm';
      bBtn.textContent = 'BackendVoice: Off';
      bBtn.dataset.on = 'false';
      bBtn.title = 'Start/Stop backend voice assistant (server)';
      li2.appendChild(bBtn);
      navContainer.appendChild(li2);
    }

    // Handler
    bBtn.onclick = async () => {
      const isOn = bBtn.dataset.on === 'true';
      try {
        if (!isOn) {
          const res = await fetch('/api/voice/start', { method: 'POST' });
          if (res.ok) {
            bBtn.dataset.on = 'true';
            bBtn.textContent = 'BackendVoice: On';
            bBtn.classList.remove('btn-outline-warning'); bBtn.classList.add('btn-warning');
            showToast('Backend voice', 'Requested server to start voice (check server console).', 'success');
          } else {
            const json = await res.json().catch(()=>({}));
            showToast('Backend voice', json.error || `Start failed: ${res.status}`, 'danger');
          }
        } else {
          const res = await fetch('/api/voice/stop', { method: 'POST' });
          if (res.ok) {
            bBtn.dataset.on = 'false';
            bBtn.textContent = 'BackendVoice: Off';
            bBtn.classList.remove('btn-warning'); bBtn.classList.add('btn-outline-warning');
            showToast('Backend voice', 'Requested server to stop voice.', 'info');
          } else {
            const json = await res.json().catch(()=>({}));
            showToast('Backend voice', json.error || `Stop failed: ${res.status}`, 'danger');
          }
        }
      } catch (e) {
        console.error('Backend voice toggle error', e);
        showToast('Error', 'Could not reach server for backend voice', 'danger');
      }
    };

    return;
  }

  // ---------- Speech synthesis ----------
  function speakReply(text){
    try {
      if (!text) return;
      const enabled = localStorage.getItem('jarvis_voice_reply');
      if (enabled === 'false') return;
      if (!window.speechSynthesis) return;
      window.speechSynthesis.cancel();
      const ut = new SpeechSynthesisUtterance(String(text));
      const voices = window.speechSynthesis.getVoices();
      if (voices && voices.length) {
        const preferred = voices.find(v => /en-?in/i.test(v.lang)) || voices.find(v => /en/i.test(v.lang));
        if (preferred) ut.voice = preferred;
      }
      try { ut.lang = 'en-IN'; } catch(e){}
      ut.rate = 1.0;
      window.speechSynthesis.speak(ut);
    } catch (e) { console.warn('speakReply failed', e); }
  }

  // ---------- Send command ----------
  async function sendCommand(text){
    if (!text || !text.trim()) return;
    const trimmed = text.trim();
    if (responseDiv) responseDiv.innerHTML = `<div class="spinner-border spinner-border-sm me-2" role="status"></div> Thinking...`;
    if (sendBtn) { sendBtn.disabled = true; sendBtn.classList.add('disabled'); }
    try {
      const res = await safeFetch('/process', {
        method: 'POST',
        headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ command: trimmed })
      }, 2, 400);
      const data = await res.json();
      const reply = data?.reply ?? 'No response';
      if (responseDiv) responseDiv.innerText = reply;
      showToast('Jarvis', reply, 'info', 3000);
      speakReply(reply);
      pulseButton(sendBtn);
    } catch (e) {
      console.error('sendCommand error', e);
      if (responseDiv) responseDiv.innerText = 'Server error';
      showToast('Error', 'Could not reach server', 'danger');
    } finally {
      if (sendBtn) { sendBtn.disabled = false; sendBtn.classList.remove('disabled'); }
    }
  }

  // ---------- Mic + waveform ----------
  function resizeWaveCanvas() {
    if (!waveCanvas) return;
    const dpr = window.devicePixelRatio || 1;
    waveCanvas.width = Math.max(300, waveCanvas.clientWidth) * dpr;
    waveCanvas.height = 80 * dpr;
  }

  async function initWave(){
    if (!waveCanvas) return;
    if (!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)();
    analyser = audioCtx.createAnalyser();
    analyser.fftSize = 1024;
    dataArray = new Uint8Array(analyser.fftSize);
    resizeWaveCanvas();
  }

  async function startWaveFromStream(stream){
    if (!audioCtx) await initWave();
    if (!audioCtx) return;
    if (sourceNode) try { sourceNode.disconnect(); } catch(e) {}
    sourceNode = audioCtx.createMediaStreamSource(stream);
    sourceNode.connect(analyser);
    if (!rafId) {
      (function loop(){
        analyser.getByteTimeDomainData(dataArray);
        const ctx = waveCanvas.getContext('2d');
        ctx.clearRect(0,0,waveCanvas.width,waveCanvas.height);
        ctx.fillStyle = getComputedStyle(document.body).backgroundColor || '#0b2545';
        ctx.fillRect(0,0,waveCanvas.width,waveCanvas.height);
        ctx.lineWidth = 2;
        ctx.strokeStyle = '#2ee6b6';
        ctx.beginPath();
        const slice = waveCanvas.width / analyser.fftSize;
        let x = 0;
        for (let i=0;i<analyser.fftSize;i++){
          const v = dataArray[i] / 128.0;
          const y = v * waveCanvas.height / 2;
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
          x += slice;
        }
        ctx.lineTo(waveCanvas.width, waveCanvas.height/2);
        ctx.stroke();
        rafId = requestAnimationFrame(loop);
      })();
    }
  }

  function stopWave(){
    if (rafId) { cancelAnimationFrame(rafId); rafId = null; }
    if (sourceNode) { try { sourceNode.disconnect(); } catch(e){} sourceNode = null; }
    if (waveCanvas) { const ctx = waveCanvas.getContext('2d'); ctx.clearRect(0,0,waveCanvas.width,waveCanvas.height); }
  }

  function setupMicAndWave(){
    if (!micBtn) return;
    micBtn.addEventListener('click', async () => {
      const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SpeechRecognition) {
        alert('Speech recognition not supported in this browser. Use Chrome/Edge.');
        return;
      }
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
        startWaveFromStream(stream);
      } catch (e) { console.warn('Waveform init failed', e); }

      const recognition = new SpeechRecognition();
      recognition.lang = 'en-IN';
      recognition.interimResults = false;
      recognition.maxAlternatives = 1;

      micBtn.disabled = true;
      const orig = micBtn.innerHTML;
      micBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-1" role="status"></span> Listening...';

      recognition.start();
      recognition.onresult = (event) => {
        const spoken = event.results[0][0].transcript;
        if (input) input.value = spoken;
        sendCommand(spoken);
      };
      recognition.onend = () => { micBtn.disabled = false; micBtn.innerHTML = orig; stopWave(); };
      recognition.onerror = (err) => { micBtn.disabled = false; micBtn.innerHTML = orig; stopWave(); showToast('Mic error', err.error || 'Speech recognition error', 'danger'); };
    });
  }

  // ---------- Dark mode ----------
  function initDarkMode(){
    try {
      const saved = localStorage.getItem('jarvis_dark') || 'false';
      if (saved === 'true') document.body.classList.add('dark');
      if (darkToggle) {
        darkToggle.addEventListener('click', () => {
          document.body.classList.toggle('dark');
          const now = document.body.classList.contains('dark');
          localStorage.setItem('jarvis_dark', now ? 'true' : 'false');
        });
      }
    } catch (e) { console.warn('Dark mode init error', e); }
  }

  // ---------- Shortcuts ----------
  function setupShortcuts(){
    $$('.shortcut-btn').forEach(btn => btn.addEventListener('click', () => {
      const c = btn.getAttribute('data-cmd');
      if (c) { if (input) input.value = c; sendCommand(c); }
    }));
    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { if (input) sendCommand(input.value); }
      if (e.key === '/' && document.activeElement.tagName !== 'INPUT') { e.preventDefault(); if (input) { input.focus(); input.select(); } }
      if (e.key === 'd' && (e.ctrlKey || e.metaKey)) { if (darkToggle) darkToggle.click(); }
    });
  }

  // ---------- Dashboard: logs, filters, pagination ----------
  async function fetchFilteredLogs() {
    if (!logsContainer) return [];
    const type = filterType ? filterType.value : 'all';
    const time = filterTime ? filterTime.value : 'all';
    const res = await safeFetch(`/api/logs/filter?type=${encodeURIComponent(type)}&time=${encodeURIComponent(time)}`);
    const data = await res.json();
    return data;
  }

  function renderLogs(logs) {
    if (!logsContainer) return;
    const list = logs.slice().reverse();
    const start = page * PAGE_SIZE;
    const pageItems = list.slice(start, start + PAGE_SIZE);
    if (!pageItems.length) { logsContainer.innerHTML = '<p class="text-muted">No logs on this page.</p>'; return; }

    logsContainer.innerHTML = pageItems.map(l => {
      const ts = l.ts ? new Date(l.ts * 1000).toLocaleString() : '';
      const cmd = l.command ? `<p class="mb-1"><strong>Command:</strong> ${escapeHtml(l.command)}</p>` : '';
      const rep = l.reply ? `<p class="mb-0 text-primary"><strong>Reply:</strong> ${escapeHtml(l.reply)}</p>` : '';
      return `<div class="border rounded p-3 mb-3 bg-white">
        <div class="d-flex justify-content-between align-items-start">
          <div><span class="badge bg-secondary me-2">${escapeHtml(l.type)}</span><small class="text-muted">${ts}</small></div>
          <div class="btn-group btn-group-sm">
            <button data-ts='${l.ts}' class='btn btn-outline-secondary copy-log'>Copy</button>
            <button data-ts='${l.ts}' class='btn btn-outline-primary open-in-new'>Open</button>
          </div>
        </div>
        ${cmd}${rep}
      </div>`;
    }).join('');

    // actions
    $$('.copy-log', logsContainer).forEach(b => b.addEventListener('click', async (ev) => {
      const ts = ev.currentTarget.getAttribute('data-ts');
      const item = logs.find(x => String(x.ts) === String(ts));
      if (item) { try { await navigator.clipboard.writeText(JSON.stringify(item, null, 2)); showToast('Copied', 'Log copied', 'success'); } catch (e) { showToast('Error', 'Cannot copy', 'danger'); } }
    }));
    $$('.open-in-new', logsContainer).forEach(b => b.addEventListener('click', (ev) => {
      const ts = ev.currentTarget.getAttribute('data-ts');
      const item = logs.find(x => String(x.ts) === String(ts));
      if (item) { const w = window.open('', '_blank'); w.document.write('<pre>' + escapeHtml(JSON.stringify(item, null, 2)) + '</pre>'); w.document.title = 'Log ' + ts; }
    }));

    if (prevBtn) prevBtn.classList.toggle('disabled', page === 0);
    if (nextBtn) nextBtn.classList.toggle('disabled', (page+1)*PAGE_SIZE >= list.length);
  }

  async function loadAndRender(){
    try {
      const logs = await fetchFilteredLogs();
      renderLogs(logs);
      updateChartFromLogs(logs);
    } catch (e) { console.error('Load logs error', e); }
  }

  function setupPaginationControls() {
    if (prevBtn) prevBtn.addEventListener('click', () => { if (page > 0) { page--; loadAndRender(); }});
    if (nextBtn) nextBtn.addEventListener('click', () => { page++; loadAndRender(); });
    if (pageSizeSelect) pageSizeSelect.addEventListener('change', () => { PAGE_SIZE = parseInt(pageSizeSelect.value || '12', 10); page = 0; localStorage.setItem('jarvis_page_size', PAGE_SIZE); loadAndRender(); });
  }

  function setupFilterControls() {
    if (filterType) filterType.addEventListener('change', () => { page = 0; loadAndRender(); });
    if (filterTime) filterTime.addEventListener('change', () => { page = 0; loadAndRender(); });
  }

  async function setupClearDownload() {
    if (clearLogsBtn) {
      clearLogsBtn.addEventListener('click', async () => {
        if (!confirm('Clear all logs? This cannot be undone.')) return;
        try {
          const res = await fetch('/api/logs/clear', {method:'POST'});
          if (res.ok) { page = 0; loadAndRender(); showToast('Cleared', 'All logs cleared', 'success'); }
          else { const err = await res.json().catch(()=>({})); showToast('Error', err?.error || 'Failed', 'danger'); }
        } catch (e) { showToast('Error', 'Could not clear logs', 'danger'); }
      });
    }
    if (downloadBtn) downloadBtn.addEventListener('click', () => { window.location.href = '/api/logs/download'; });
  }

  // ---------- Chart ----------
  async function updateChartFromLogs(rawLogs) {
    try {
      let stats;
      if (!rawLogs) {
        const r = await safeFetch('/api/logs/stats'); stats = await r.json();
      } else {
        stats = {};
        rawLogs.forEach(l => { stats[l.type] = (stats[l.type] || 0) + 1; });
      }
      const labels = Object.keys(stats); const values = labels.map(k => stats[k]);
      const ctx = document.getElementById('activityChart');
      if (!ctx) return;
      if (!activityChart) {
        activityChart = new Chart(ctx, { type: 'doughnut', data: { labels, datasets: [{ data: values }] }, options: { responsive:true, plugins: { legend: { position: 'bottom' } } } });
      } else {
        activityChart.data.labels = labels;
        activityChart.data.datasets[0].data = values;
        activityChart.update();
      }
    } catch (e) { console.warn('Chart update error', e); }
  }

  // ---------- Auto-refresh ----------
  function startAutoRefresh(){ if (autoRefreshId) return; autoRefreshId = setInterval(()=>{ loadAndRender(); }, AUTO_INTERVAL); }
  function stopAutoRefresh(){ if (!autoRefreshId) return; clearInterval(autoRefreshId); autoRefreshId = null; }

  // ---------- Init ----------
  document.addEventListener('DOMContentLoaded', () => {
    ensureNavbarTogglesAndHandlers();

    if (sendBtn) sendBtn.addEventListener('click', () => sendCommand(input ? input.value : ''));
    if (input) input.addEventListener('keydown', (e) => { if (e.key === 'Enter') sendCommand(input.value); });

    setupMicAndWave();
    initDarkMode();
    setupShortcuts();
    setupFilterControls();
    setupPaginationControls();
    setupClearDownload();

    try { const ps = parseInt(localStorage.getItem('jarvis_page_size') || '12', 10); if (!isNaN(ps)) PAGE_SIZE = ps; } catch(e){}

    if (isDashboard()) {
      loadAndRender();
      startAutoRefresh();
      window.addEventListener('resize', resizeWaveCanvas);
    }

    // Set backend voice button default state (off)
    const backendBtn = document.getElementById('backendVoiceToggle');
    if (backendBtn) {
      backendBtn.dataset.on = 'false';
      backendBtn.classList.remove('btn-warning'); backendBtn.classList.add('btn-outline-warning');
      backendBtn.textContent = 'BackendVoice: Off';
    }
  });

})();
