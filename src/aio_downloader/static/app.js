/* AIO Downloader — Frontend Application Logic */
(() => {
  'use strict';

  const DIRECT_EXTS = [
    '.zip', '.tar', '.gz', '.bz2', '.xz', '.7z', '.rar',
    '.pdf', '.epub', '.doc', '.docx', '.xls', '.xlsx', '.csv', '.txt', '.json', '.xml',
    '.mp4', '.mkv', '.webm', '.mov', '.avi',
    '.mp3', '.m4a', '.flac', '.wav', '.ogg', '.opus',
    '.jpg', '.jpeg', '.png', '.gif', '.webp', '.svg', '.avif',
    '.iso', '.dmg', '.exe', '.msi', '.deb', '.rpm', '.appimage', '.apk', '.whl', '.bin',
  ];

  const GALLERY_HINTS = [
    'imgur.com', 'flickr.com', 'pinterest.com', 'pin.it',
    'deviantart.com', 'artstation.com', 'pixiv.net', 'behance.net',
    'tumblr.com', 'unsplash.com', 'pexels.com', 'wikimedia.org',
    '500px.com', 'wallhaven.cc',
  ];

  const YTDLP_HINTS = [
    'youtube.com', 'youtu.be', 'music.youtube.com',
    'vimeo.com', 'dailymotion.com', 'twitch.tv',
    'twitter.com', 'x.com', 'tiktok.com', 'instagram.com', 'facebook.com', 'fb.watch',
    'reddit.com', 'v.redd.it', 'soundcloud.com', 'bandcamp.com', 'mixcloud.com',
    'bilibili.com', 'rumble.com', 'odysee.com', 'archive.org', 'ted.com', 'kick.com', 'streamable.com',
  ];

  const state = {
    jobs: [],
    engines: [],
    filter: 'all',
    search: '',
    pollTimer: null,
  };

  // DOM helpers
  const $ = (id) => document.getElementById(id);

  function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, (ch) => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
    ));
  }

  function formatBytes(bytes) {
    if (!bytes || bytes <= 0) return '0 B';
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    let val = Number(bytes);
    while (val >= 1024 && i < units.length - 1) {
      val /= 1024;
      i += 1;
    }
    return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
  }

  function formatDuration(seconds) {
    if (!seconds || seconds <= 0) return '';
    const total = Math.round(seconds);
    const h = Math.floor(total / 3600);
    const m = Math.floor((total % 3600) / 60);
    const s = total % 60;
    if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
    return `${m}:${String(s).padStart(2, '0')}`;
  }

  function formatEta(seconds) {
    if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return '';
    if (seconds < 1) return 'soon';
    if (seconds < 60) return `${Math.round(seconds)}s left`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s left`;
    return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m left`;
  }

  function detectEngineLabel(urlString) {
    if (!urlString) return null;
    try {
      const parsed = new URL(urlString.trim());
      if (!['http:', 'https:'].includes(parsed.protocol)) return null;
      const path = parsed.pathname.toLowerCase();
      if (DIRECT_EXTS.some((ext) => path.endsWith(ext))) return 'Direct HTTP';
      const host = parsed.hostname.toLowerCase();
      if (GALLERY_HINTS.some((h) => host.includes(h))) return 'gallery-dl';
      if (YTDLP_HINTS.some((h) => host.includes(h))) return 'yt-dlp';
      return 'yt-dlp (auto)';
    } catch {
      return null;
    }
  }

  function showToast(message, type = 'info') {
    const container = $('toastContainer');
    const el = document.createElement('div');
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = '0';
      el.style.transform = 'translateY(6px)';
      el.style.transition = 'opacity 180ms ease, transform 180ms ease';
      setTimeout(() => el.remove(), 200);
    }, 3000);
  }

  function showError(msg) {
    const banner = $('errorBanner');
    if (!msg) {
      banner.classList.add('hidden');
      banner.textContent = '';
      return;
    }
    banner.textContent = msg;
    banner.classList.remove('hidden');
  }

  function setConnection(online) {
    const dot = $('connectionDot');
    const label = $('connectionLabel');
    if (online) {
      dot.classList.remove('offline');
      label.textContent = 'Connected';
    } else {
      dot.classList.add('offline');
      label.textContent = 'Offline';
    }
  }

  // Theme management
  function syncThemeIcons() {
    const isDark = document.documentElement.getAttribute('data-theme') === 'dark';
    $('themeIconSun').classList.toggle('hidden', isDark);
    $('themeIconMoon').classList.toggle('hidden', !isDark);
  }

  function toggleTheme() {
    const current = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
    const next = current === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    try {
      localStorage.setItem('aio-theme', next);
    } catch {}
    syncThemeIcons();
  }

  // Tabs
  function setMode(mode) {
    const isSingle = mode === 'single';
    $('tabSingle').classList.toggle('active', isSingle);
    $('tabSingle').setAttribute('aria-selected', String(isSingle));
    $('tabBatch').classList.toggle('active', !isSingle);
    $('tabBatch').setAttribute('aria-selected', String(!isSingle));
    $('singleForm').classList.toggle('hidden', !isSingle);
    $('batchForm').classList.toggle('hidden', isSingle);
    showError('');
    if (isSingle) {
      $('urlInput').focus();
    } else {
      $('batchInput').focus();
    }
  }

  function getSharedOptions() {
    const shaRaw = $('sha256Input').value.trim();
    return {
      engine: $('engineSelect').value,
      format: $('formatSelect').value,
      quality: $('qualitySelect').value || null,
      subfolder: $('subfolderInput').value.trim() || null,
      expected_sha256: shaRaw.length === 64 ? shaRaw : null,
      playlist: $('playlistCheck').checked,
      subtitles: $('subtitlesCheck').checked,
    };
  }

  function parseBatchUrls(text) {
    return text
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter((line) => line && !line.startsWith('#'));
  }

  function updateBatchCount() {
    const urls = parseBatchUrls($('batchInput').value);
    $('batchCount').textContent = `${urls.length} URL${urls.length === 1 ? '' : 's'} ready`;
  }

  // API Calls
  async function loadHealth() {
    try {
      const res = await fetch('/api/health');
      if (!res.ok) throw new Error('offline');
      const data = await res.json();
      if (data.version) $('versionTag').textContent = `v${data.version}`;
      setConnection(true);
    } catch {
      setConnection(false);
    }
  }

  async function loadEngines() {
    try {
      const res = await fetch('/api/engines');
      if (!res.ok) throw new Error('Failed to load engines');
      state.engines = await res.json();
      renderEnginesModal();
    } catch {
      // Keep UI functional even if modal list fails initially
    }
  }

  function renderEnginesModal() {
    const container = $('enginesModalList');
    if (!state.engines.length) {
      container.innerHTML = '<p style="color:var(--text-muted);font-size:13px;">No engines reported.</p>';
      return;
    }
    container.innerHTML = state.engines.map((e) => `
      <div class="engine-row">
        <div>
          <h3>${escapeHtml(e.name)} <code style="font-size:11px;color:var(--text-muted);font-family:var(--font-mono);">${escapeHtml(e.id)}</code></h3>
          <p>${escapeHtml(e.description)}</p>
        </div>
        <span class="badge ${e.available ? 'badge-completed' : 'badge-failed'}">
          ${e.available ? 'Available' : 'Missing'}
        </span>
      </div>
    `).join('');
  }

  async function loadJobs() {
    try {
      const res = await fetch('/api/downloads');
      if (!res.ok) throw new Error('API error');
      state.jobs = await res.json();
      setConnection(true);
      renderJobs();
    } catch {
      setConnection(false);
    }
  }

  function isActiveStatus(status) {
    return status === 'queued' || status === 'probing' || status === 'downloading';
  }

  function isFailedStatus(status) {
    return status === 'failed' || status === 'cancelled';
  }

  function renderJobs() {
    const all = state.jobs;
    const activeCount = all.filter((j) => isActiveStatus(j.status)).length;
    const completedCount = all.filter((j) => j.status === 'completed').length;
    const failedCount = all.filter((j) => isFailedStatus(j.status)).length;
    const totalDownloaded = all
      .filter((j) => j.status === 'completed')
      .reduce((acc, j) => acc + (Number(j.total_bytes) || 0), 0);

    $('statActive').textContent = String(activeCount);
    $('statCompleted').textContent = String(completedCount);
    $('statBytes').textContent = formatBytes(totalDownloaded);

    $('countAll').textContent = String(all.length);
    $('countActive').textContent = String(activeCount);
    $('countCompleted').textContent = String(completedCount);
    $('countFailed').textContent = String(failedCount);

    $('clearCompletedBtn').disabled = completedCount === 0;

    const query = state.search.trim().toLowerCase();
    const filtered = all.filter((j) => {
      if (state.filter === 'active' && !isActiveStatus(j.status)) return false;
      if (state.filter === 'completed' && j.status !== 'completed') return false;
      if (state.filter === 'failed' && !isFailedStatus(j.status)) return false;
      if (query) {
        const hay = `${j.title || ''} ${j.filename || ''} ${j.url || ''} ${j.resolved_engine || ''}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });

    const list = $('jobList');
    if (!filtered.length) {
      const msg = all.length === 0
        ? { title: 'Your queue is empty', sub: 'Paste a URL above or drop a link onto the box to start downloading.' }
        : { title: 'No matching downloads', sub: 'Try clearing your search or switching status filters.' };
      list.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon" aria-hidden="true">
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <polyline points="7 10 12 15 17 10" />
              <line x1="12" y1="15" x2="12" y2="3" />
            </svg>
          </div>
          <h3>${msg.title}</h3>
          <p>${msg.sub}</p>
        </div>`;
      return;
    }

    list.innerHTML = filtered.map((j) => {
      const pct = Math.max(0, Math.min(100, Number(j.progress || 0)));
      const sizeText = j.total_bytes
        ? `${formatBytes(j.downloaded_bytes)} / ${formatBytes(j.total_bytes)}`
        : formatBytes(j.downloaded_bytes);
      const speedText = j.speed_bps ? `${formatBytes(j.speed_bps)}/s` : '';
      const etaText = isActiveStatus(j.status) ? formatEta(j.eta_seconds) : '';
      const engineLabel = j.resolved_engine || j.engine;
      const canCancel = isActiveStatus(j.status);
      const canRetry = isFailedStatus(j.status);
      const canFetch = j.status === 'completed' && Boolean(j.filepath);
      const barClass = j.status === 'completed' ? 'completed' : isFailedStatus(j.status) ? 'failed' : '';

      return `
        <article class="job-row" data-id="${escapeHtml(j.id)}">
          <div class="job-head">
            <div class="job-info">
              <div class="job-title">
                <span>${escapeHtml(j.title || j.filename || j.url)}</span>
                <span class="badge badge-neutral">${escapeHtml(engineLabel)}</span>
              </div>
              <div class="job-url" title="${escapeHtml(j.url)}">${escapeHtml(j.url)}</div>
            </div>
            <span class="badge badge-${escapeHtml(j.status)}">${escapeHtml(j.status)}</span>
          </div>

          <div class="progress-track" role="progressbar" aria-valuenow="${Math.round(pct)}" aria-valuemin="0" aria-valuemax="100">
            <div class="progress-bar ${barClass}" style="width: ${pct.toFixed(1)}%"></div>
          </div>

          <div class="job-foot">
            <div class="job-metrics">
              <span>${pct.toFixed(1)}%</span>
              <span>${escapeHtml(sizeText)}</span>
              ${speedText ? `<span>${escapeHtml(speedText)}</span>` : ''}
              ${etaText ? `<span>${escapeHtml(etaText)}</span>` : ''}
              ${j.sha256 ? `<span title="SHA-256: ${escapeHtml(j.sha256)}">SHA-256 verified</span>` : ''}
              ${j.error ? `<span class="job-error-text">${escapeHtml(j.error)}</span>` : ''}
            </div>
            <div class="job-actions">
              ${canFetch ? `<a href="/api/downloads/${encodeURIComponent(j.id)}/file" class="btn btn-primary btn-sm">Save File</a>` : ''}
              ${canRetry ? `<button type="button" class="btn btn-secondary btn-sm" data-action="retry" data-id="${escapeHtml(j.id)}">Retry</button>` : ''}
              ${canCancel ? `<button type="button" class="btn btn-secondary btn-sm" data-action="cancel" data-id="${escapeHtml(j.id)}">Cancel</button>` : ''}
              <button type="button" class="btn btn-ghost btn-sm" data-action="copy" data-url="${escapeHtml(j.url)}" title="Copy URL">Copy</button>
              <button type="button" class="btn btn-danger-ghost btn-sm" data-action="delete" data-id="${escapeHtml(j.id)}">Remove</button>
            </div>
          </div>
        </article>`;
    }).join('');
  }

  function renderProbeCard(data) {
    const card = $('probeCard');
    const metaParts = [];
    if (data.engine) metaParts.push(`Engine: <strong>${escapeHtml(data.engine)}</strong>`);
    if (data.uploader) metaParts.push(escapeHtml(data.uploader));
    if (data.duration) metaParts.push(escapeHtml(formatDuration(data.duration)));
    if (data.filesize) metaParts.push(escapeHtml(formatBytes(data.filesize)));
    if (data.is_playlist) metaParts.push('Playlist / Album');

    const thumbHtml = data.thumbnail
      ? `<img class="probe-thumb" src="${escapeHtml(data.thumbnail)}" alt="" loading="lazy" />`
      : '';

    const statusBadge = data.is_drm
      ? '<span class="badge badge-failed">DRM-protected (cannot download)</span>'
      : '<span class="badge badge-completed">Ready to download</span>';

    const formats = Array.isArray(data.formats)
      ? [...new Set(data.formats.map((f) => f.resolution || f.ext).filter(Boolean))].slice(0, 6)
      : [];

    const formatsHtml = formats.length
      ? `<div class="probe-formats">${formats.map((f) => `<span class="badge badge-neutral">${escapeHtml(f)}</span>`).join('')}</div>`
      : '';

    card.innerHTML = `
      ${thumbHtml}
      <div class="probe-body">
        <h3 class="probe-title">${escapeHtml(data.title || data.url)}</h3>
        <div class="probe-meta">${metaParts.join(' · ')} ${statusBadge}</div>
        ${formatsHtml}
      </div>
    `;
    card.classList.remove('hidden');
  }

  // Event handlers
  async function handleProbe() {
    showError('');
    const url = $('urlInput').value.trim();
    if (!url) {
      showError('Please enter a URL to inspect.');
      $('urlInput').focus();
      return;
    }

    const btn = $('probeBtn');
    const card = $('probeCard');
    btn.disabled = true;
    btn.textContent = 'Inspecting...';
    card.classList.add('hidden');

    try {
      const engine = $('engineSelect').value;
      const res = await fetch(`/api/probe?url=${encodeURIComponent(url)}&engine=${encodeURIComponent(engine)}`);
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Could not inspect URL.');
      renderProbeCard(data);
    } catch (err) {
      showError(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = 'Inspect';
    }
  }

  async function handleSingleSubmit(e) {
    e.preventDefault();
    showError('');
    const url = $('urlInput').value.trim();
    if (!url) {
      showError('Please enter a URL to download.');
      $('urlInput').focus();
      return;
    }

    const shaVal = $('sha256Input').value.trim();
    if (shaVal && shaVal.length !== 64) {
      showError('SHA-256 checksum must be exactly 64 hex characters (or leave it empty).');
      return;
    }

    const btn = $('downloadBtn');
    btn.disabled = true;
    try {
      const payload = { url, ...getSharedOptions() };
      const res = await fetch('/api/downloads', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Failed to queue download.');

      $('urlInput').value = '';
      $('probeCard').classList.add('hidden');
      $('detectedEngine').innerHTML = '<span>Supports <strong>yt-dlp</strong>, <strong>gallery-dl</strong>, and <strong>Direct HTTP</strong></span>';
      showToast('Download added to queue', 'success');
      loadJobs();
    } catch (err) {
      showError(err.message);
    } finally {
      btn.disabled = false;
    }
  }

  async function handleBatchSubmit(e) {
    e.preventDefault();
    showError('');
    const urls = parseBatchUrls($('batchInput').value);
    if (!urls.length) {
      showError('Paste at least one URL into the batch list.');
      return;
    }

    const btn = $('batchSubmitBtn');
    btn.disabled = true;
    try {
      const opts = getSharedOptions();
      const payload = {
        urls,
        engine: opts.engine,
        format: opts.format,
        quality: opts.quality,
        subfolder: opts.subfolder,
        playlist: opts.playlist,
        subtitles: opts.subtitles,
      };
      const res = await fetch('/api/downloads/batch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Batch queue failed.');

      const okCount = data.queued?.length || 0;
      const errCount = data.errors?.length || 0;
      if (okCount > 0) {
        $('batchInput').value = '';
        updateBatchCount();
        showToast(`Queued ${okCount} download${okCount === 1 ? '' : 's'}`, 'success');
      }
      if (errCount > 0) {
        showError(`${errCount} URL${errCount === 1 ? '' : 's'} skipped: ${data.errors[0].error}`);
      }
      loadJobs();
    } catch (err) {
      showError(err.message);
    } finally {
      btn.disabled = false;
    }
  }

  async function handleJobAction(e) {
    const btn = e.target.closest('button[data-action]');
    if (!btn) return;
    const action = btn.dataset.action;
    const id = btn.dataset.id;

    try {
      if (action === 'copy') {
        await navigator.clipboard.writeText(btn.dataset.url || '');
        showToast('URL copied to clipboard');
      } else if (action === 'cancel') {
        await fetch(`/api/downloads/${encodeURIComponent(id)}/cancel`, { method: 'POST' });
        showToast('Download cancelled');
        loadJobs();
      } else if (action === 'retry') {
        const res = await fetch(`/api/downloads/${encodeURIComponent(id)}/retry`, { method: 'POST' });
        if (!res.ok) throw new Error('Retry failed.');
        showToast('Re-queued download', 'success');
        loadJobs();
      } else if (action === 'delete') {
        await fetch(`/api/downloads/${encodeURIComponent(id)}`, { method: 'DELETE' });
        loadJobs();
      }
    } catch (err) {
      showToast(err.message || 'Action failed', 'error');
    }
  }

  async function clearCompleted() {
    try {
      const res = await fetch('/api/downloads?status=completed', { method: 'DELETE' });
      const data = await res.json();
      if (data.deleted > 0) {
        showToast(`Cleared ${data.deleted} completed item${data.deleted === 1 ? '' : 's'}`);
      }
      loadJobs();
    } catch {
      showToast('Could not clear completed items', 'error');
    }
  }

  function openModal() {
    $('enginesModal').classList.remove('hidden');
    loadEngines();
  }

  function closeModal() {
    $('enginesModal').classList.add('hidden');
  }

  // Bind events
  function init() {
    syncThemeIcons();
    $('themeToggle').addEventListener('click', toggleTheme);
    $('tabSingle').addEventListener('click', () => setMode('single'));
    $('tabBatch').addEventListener('click', () => setMode('batch'));
    $('singleForm').addEventListener('submit', handleSingleSubmit);
    $('batchForm').addEventListener('submit', handleBatchSubmit);
    $('probeBtn').addEventListener('click', handleProbe);
    $('jobList').addEventListener('click', handleJobAction);
    $('clearCompletedBtn').addEventListener('click', clearCompleted);
    $('batchInput').addEventListener('input', updateBatchCount);

    $('urlInput').addEventListener('input', (e) => {
      const detected = detectEngineLabel(e.target.value);
      const pill = $('detectedEngine');
      if (detected) {
        pill.innerHTML = `Auto-route: <strong>${escapeHtml(detected)}</strong>`;
      } else {
        pill.innerHTML = '<span>Supports <strong>yt-dlp</strong>, <strong>gallery-dl</strong>, and <strong>Direct HTTP</strong></span>';
      }
    });

    $('pasteBtn').addEventListener('click', async () => {
      try {
        const text = await navigator.clipboard.readText();
        if (text) {
          $('urlInput').value = text.trim();
          $('urlInput').dispatchEvent(new Event('input'));
          showToast('Pasted from clipboard');
        }
      } catch {
        $('urlInput').focus();
        showToast('Press Ctrl+V to paste', 'info');
      }
    });

    $('toggleAdvancedBtn').addEventListener('click', () => {
      const drawer = $('advancedDrawer');
      const isHidden = drawer.classList.toggle('hidden');
      $('toggleAdvancedBtn').setAttribute('aria-expanded', String(!isHidden));
      $('advancedChevron').style.transform = isHidden ? '' : 'rotate(180deg)';
    });

    $('batchFileInput').addEventListener('change', async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const text = await file.text();
      $('batchInput').value = text;
      updateBatchCount();
      showToast(`Loaded ${file.name}`);
      e.target.value = '';
    });

    // Drag & drop URLs or .txt files onto composer
    const composer = $('composerCard');
    ['dragenter', 'dragover'].forEach((evt) => {
      composer.addEventListener(evt, (e) => {
        e.preventDefault();
        composer.classList.add('drag-over');
      });
    });
    ['dragleave', 'drop'].forEach((evt) => {
      composer.addEventListener(evt, () => composer.classList.remove('drag-over'));
    });
    composer.addEventListener('drop', async (e) => {
      e.preventDefault();
      const file = e.dataTransfer?.files?.[0];
      if (file && file.type.startsWith('text/')) {
        setMode('batch');
        $('batchInput').value = await file.text();
        updateBatchCount();
        showToast(`Imported ${file.name}`);
        return;
      }
      const dropped = e.dataTransfer?.getData('text/uri-list') || e.dataTransfer?.getData('text/plain');
      if (dropped) {
        setMode('single');
        $('urlInput').value = dropped.split(/\r?\n/)[0].trim();
        $('urlInput').dispatchEvent(new Event('input'));
      }
    });

    // Filter pills & search
    document.querySelectorAll('.pill-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        document.querySelectorAll('.pill-btn').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        state.filter = btn.dataset.filter;
        renderJobs();
      });
    });
    $('searchInput').addEventListener('input', (e) => {
      state.search = e.target.value;
      renderJobs();
    });

    // Engines modal
    $('enginesBtn').addEventListener('click', openModal);
    $('closeEnginesModal').addEventListener('click', closeModal);
    $('enginesModal').addEventListener('click', (e) => {
      if (e.target === $('enginesModal')) closeModal();
    });

    // Keyboard shortcuts
    document.addEventListener('keydown', (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setMode('single');
        $('urlInput').select();
      } else if (e.key === 'Escape') {
        closeModal();
      }
    });

    // Initial load + visibility-aware polling
    loadHealth();
    loadEngines();
    loadJobs();

    const startPolling = () => {
      if (state.pollTimer) return;
      state.pollTimer = setInterval(() => {
        if (document.visibilityState === 'visible') {
          loadJobs();
        }
      }, 1500);
    };
    startPolling();
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible') loadJobs();
    });
  }

  init();
})();
