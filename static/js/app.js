let currentInputMode = 'image';
let selectedFile = null;
let currentEvaluatedData = null;
let papersCache = [];
let groupsCache = [];
let groupCounts = { total_count: 0, ungrouped_count: 0 };
let activeGroupFilter = 'all';
let groupModalTargetId = null;
let groupModalAfterSaveTarget = null;
let selectedCompareIds = new Set();
let workspacePlanState = null;

// Discover state
let discoverState = {
  query: '',
  page: 1,
  perPage: 20,
  totalRemote: 0,
  results: [],
  summary: null,
  searchSeq: 0,
  abortController: null,
};

// Venue explorer state
let venueState = {
  offset: 0,
  limit: 40,
  total: 0,
  loadedOnce: false,
};

let authMode = 'login';
let authState = {
  token: null,
  user: null,
};
let pendingAuthCallback = null;
let pendingAuthInFlight = false;

let syncState = {
  status: 'unauthenticated', // 'unauthenticated' | 'unsaved' | 'syncing' | 'synced' | 'failed' | 'offline'
  lastSyncedAt: null,
  lastError: '',
};

let tesseractLoadPromise = null;

function formatPercentile(value, { short = false } = {}) {
  if (value === null || value === undefined || value === '' || typeof value === 'boolean') return '';
  const num = Number(value);
  if (!Number.isFinite(num) || num < 0 || num > 100) return '';
  const rounded = Math.round(num * 100) / 100;
  const unit = short ? 'pct' : 'percentile';
  if (Number.isInteger(rounded)) {
    const mod100 = rounded % 100;
    const suffix = (mod100 >= 11 && mod100 <= 13)
      ? 'th'
      : ({ 1: 'st', 2: 'nd', 3: 'rd' }[rounded % 10] || 'th');
    return `${rounded}${suffix} ${unit}`;
  }
  const formatted = String(rounded);
  return `${formatted} ${unit}`;
}

function setSyncStatus(status, { timestamp = undefined, error = '' } = {}) {
  syncState.status = status;
  if (timestamp !== undefined) {
    syncState.lastSyncedAt = timestamp;
  }
  syncState.lastError = error || '';
  renderSyncStatus();
}

function renderSyncStatus() {
  const pill = document.getElementById('review-sync-pill');
  const lastSync = document.getElementById('last-sync-time');
  const timeStr = syncState.lastSyncedAt
    ? syncState.lastSyncedAt.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : '';

  const statusMap = {
    unauthenticated: { cls: 'neutral-pill', html: 'Not signed in', foot: 'Sign in to sync · CSV · XLSX · Markdown' },
    unsaved: {
      cls: 'px-2.5 h-6 inline-flex items-center rounded-full text-[11.5px] font-medium bg-[#fef9ec] text-[#854d0e] border border-[#ead7a3]',
      html: 'Unsaved changes',
      foot: timeStr ? `Unsaved changes · Last synced ${timeStr}` : 'Local changes awaiting sync',
    },
    syncing: {
      cls: 'status-pill',
      html: '<span class="dot"></span><span>Syncing...</span>',
      foot: timeStr ? `Syncing... · Last synced ${timeStr}` : 'Syncing with server...',
    },
    synced: {
      cls: 'status-pill',
      html: '<span class="dot"></span><span>Synced</span>',
      foot: timeStr ? `Synced ${timeStr} · CSV · XLSX · Markdown` : 'CSV · XLSX · Markdown',
    },
    failed: {
      cls: 'px-2.5 h-6 inline-flex items-center rounded-full text-[11.5px] font-medium bg-[#fef2f2] text-[#991b1b] border border-[#f3c8c8]',
      html: 'Sync failed',
      foot: `${syncState.lastError ? `Sync failed (${syncState.lastError})` : 'Sync failed'}${timeStr ? ` · Last synced ${timeStr}` : ''}`,
    },
    offline: {
      cls: 'px-2.5 h-6 inline-flex items-center rounded-full text-[11.5px] font-medium bg-[#fef9ec] text-[#854d0e] border border-[#ead7a3]',
      html: 'Offline',
      foot: `Offline — cannot sync${timeStr ? ` · Last synced ${timeStr}` : ''}`,
    },
  };

  const cfg = statusMap[syncState.status] || statusMap.unauthenticated;
  if (pill) {
    pill.className = cfg.cls;
    pill.innerHTML = cfg.html;
  }
  if (lastSync) {
    lastSync.textContent = cfg.foot;
  }
}

function ensureTesseractLoaded() {
  if (typeof window !== 'undefined' && window.Tesseract) return Promise.resolve(window.Tesseract);
  if (tesseractLoadPromise) return tesseractLoadPromise;
  tesseractLoadPromise = new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = 'https://cdn.jsdelivr.net/npm/tesseract.js@5/dist/tesseract.min.js';
    script.async = true;
    script.onload = () => (window.Tesseract ? resolve(window.Tesseract) : reject(new Error('OCR library unavailable')));
    script.onerror = () => {
      tesseractLoadPromise = null;
      reject(new Error('Failed to load OCR engine'));
    };
    document.head.appendChild(script);
  });
  return tesseractLoadPromise;
}

function loadStoredAuth() {
  try {
    authState.token = localStorage.getItem('reflow_jwt') || null;
    const rawUser = localStorage.getItem('reflow_user');
    authState.user = rawUser ? JSON.parse(rawUser) : null;
  } catch (_) {
    authState.token = null;
    authState.user = null;
  }
}

function setAuthSession(token, user) {
  authState.token = token;
  authState.user = user;
  try {
    localStorage.setItem('reflow_jwt', token);
    localStorage.setItem('reflow_user', JSON.stringify(user));
  } catch (_) {}
  renderAuthControls();
}

function clearAuthSession() {
  authState.token = null;
  authState.user = null;
  papersCache = [];
  groupsCache = [];
  groupCounts = { total_count: 0, ungrouped_count: 0 };
  activeGroupFilter = 'all';
  selectedCompareIds.clear();
  workspacePlanState = null;
  try {
    localStorage.removeItem('reflow_jwt');
    localStorage.removeItem('reflow_user');
  } catch (_) {}
  setSyncStatus('unauthenticated', { timestamp: null, error: '' });
  renderAuthControls();
  renderGroupsBar();
  renderWorkspacePlan();
  toggleProjectCards(false);
  updateCompareButton();
  populateEvaluatorGroupSelect('');
}

function renderAuthControls() {
  const signedIn = Boolean(authState.token);
  const container = document.getElementById('auth-header-controls');
  if (container) {
    if (signedIn && authState.user) {
      container.innerHTML = `
        <span class="neutral-pill !h-8 !px-3 max-w-[130px] truncate hidden sm:inline-flex" title="${escapeAttr(authState.user.email || '')}">${escapeHtml(authState.user.name || authState.user.email)}</span>
        <button type="button" onclick="logoutUser()" class="btn-pill-secondary !h-9 !px-3.5 !text-[12.5px]">Sign out</button>
      `;
    } else {
      container.innerHTML = `
        <button id="header-signin-btn" type="button" onclick="openAuthModal('login')" class="btn-pill-secondary !h-9 !px-4 !text-[12.5px]">Sign in</button>
      `;
    }
  }

  const evaluatorNotice = document.getElementById('evaluator-auth-notice');
  const evaluatorWrap = document.getElementById('evaluator-panel-wrap');
  if (evaluatorNotice && evaluatorWrap) {
    evaluatorNotice.classList.toggle('hidden', signedIn);
    evaluatorWrap.classList.toggle('hidden', !signedIn);
  }

  const settingsNotice = document.getElementById('settings-auth-notice');
  const settingsWrap = document.getElementById('settings-panel-wrap');
  if (settingsNotice && settingsWrap) {
    settingsNotice.classList.toggle('hidden', signedIn);
    settingsWrap.classList.toggle('hidden', !signedIn);
  }
}

function openAuthModal(mode = 'login', noticeText = '') {
  setAuthMode(mode);
  const sub = document.getElementById('auth-modal-subtitle');
  if (sub) {
    sub.textContent = noticeText || 'Sign in to access your Literature Review, paper evaluations, and settings.';
  }
  const errEl = document.getElementById('auth-error-msg');
  if (errEl) {
    errEl.classList.add('hidden');
    errEl.textContent = '';
  }
  document.getElementById('auth-modal').classList.remove('hidden');
  setTimeout(() => {
    const focusEl = document.getElementById(mode === 'register' ? 'auth-name-input' : 'auth-email-input');
    if (focusEl) focusEl.focus();
  }, 50);
}

function closeAuthModal() {
  document.getElementById('auth-modal').classList.add('hidden');
  pendingAuthCallback = null;
}

function setAuthMode(mode) {
  authMode = mode === 'register' ? 'register' : 'login';
  const isReg = authMode === 'register';
  document.getElementById('auth-tab-login').classList.toggle('active', !isReg);
  document.getElementById('auth-tab-register').classList.toggle('active', isReg);
  document.getElementById('auth-name-group').classList.toggle('hidden', !isReg);
  document.getElementById('auth-name-input').required = isReg;
  document.getElementById('auth-modal-title').textContent = isReg ? 'Create your ReFlow account' : 'Sign in to ReFlow';
  document.getElementById('auth-submit-btn').textContent = isReg ? 'Create account' : 'Sign in';
  document.getElementById('auth-password-input').setAttribute('autocomplete', isReg ? 'new-password' : 'current-password');
  const errEl = document.getElementById('auth-error-msg');
  if (errEl) errEl.classList.add('hidden');
}

async function submitAuthForm(e) {
  e.preventDefault();
  const email = document.getElementById('auth-email-input').value.trim();
  const password = document.getElementById('auth-password-input').value;
  const name = document.getElementById('auth-name-input').value.trim();
  const errEl = document.getElementById('auth-error-msg');
  const submitBtn = document.getElementById('auth-submit-btn');

  errEl.classList.add('hidden');
  submitBtn.disabled = true;

  const endpoint = authMode === 'register' ? '/api/auth/register' : '/api/auth/login';
  const body = authMode === 'register' ? { email, name, password } : { email, password };

  try {
    const resp = await fetch(endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success || !data.token) {
      throw new Error(data.detail || 'Authentication failed');
    }
    setAuthSession(data.token, data.user);
    document.getElementById('auth-password-input').value = '';
    const cb = pendingAuthCallback;
    pendingAuthCallback = null;
    document.getElementById('auth-modal').classList.add('hidden');
    await Promise.all([loadGroups(), loadPapers(), loadWorkspacePlan()]);
    if (typeof cb === 'function' && !pendingAuthInFlight) {
      pendingAuthInFlight = true;
      try {
        await cb();
      } finally {
        pendingAuthInFlight = false;
      }
    }
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove('hidden');
  } finally {
    submitBtn.disabled = false;
  }
}

function logoutUser() {
  pendingAuthCallback = null;
  clearAuthSession();
  renderLiteratureTable([]);
  document.getElementById('gemini-status-label').textContent = 'Sign in required';
  document.getElementById('elsevier-status-label').textContent = 'Sign in required';
  document.getElementById('openalex-status-label').textContent = 'Sign in required';
}

async function authFetch(url, options = {}) {
  const headers = new Headers(options.headers || {});
  if (authState.token) {
    headers.set('Authorization', `Bearer ${authState.token}`);
  }
  const resp = await fetch(url, { ...options, headers });
  if (resp.status === 401) {
    clearAuthSession();
    renderLiteratureTable([]);
  }
  return resp;
}

function setupEvaluationDraftTracking() {
  const draftIds = [
    'field-title', 'field-author', 'field-journal', 'field-year', 'field-doi',
    'field-group-id', 'field-relevance', 'field-methodology', 'field-result', 'field-limitations',
  ];
  draftIds.forEach((id) => {
    const el = document.getElementById(id);
    if (!el) return;
    const evt = el.tagName === 'SELECT' ? 'change' : 'input';
    el.addEventListener(evt, () => {
      if (authState.token && currentEvaluatedData) {
        setSyncStatus('unsaved');
      }
    });
  });
}

document.addEventListener('DOMContentLoaded', async () => {
  syncThemeUI();
  updateFilterBadge();
  loadStoredAuth();
  renderAuthControls();
  renderGroupsBar();
  renderSyncStatus();
  setupDropZone();
  setupEvaluationDraftTracking();

  // Load overview, top venues, and session state in parallel for faster initial load
  const overviewPromise = loadRankingsOverview();
  const topVenuesPromise = loadHomeTopVenues();

  if (authState.token) {
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      setSyncStatus('offline');
    } else {
      setSyncStatus('syncing');
    }
    try {
      const meResp = await authFetch('/api/auth/me');
      if (meResp.ok) {
        const meData = await meResp.json();
        if (meData.user) setAuthSession(authState.token, meData.user);
        await Promise.all([loadGroups(), loadPapers(), loadWorkspacePlan()]);
      } else if (meResp.status !== 401) {
        setSyncStatus('failed', { error: `HTTP ${meResp.status}` });
        renderLiteratureTable([]);
      } else {
        renderLiteratureTable([]);
      }
    } catch (err) {
      setSyncStatus(
        typeof navigator !== 'undefined' && navigator.onLine === false ? 'offline' : 'failed',
        { error: 'Connection unavailable' }
      );
      renderLiteratureTable([]);
    }
  } else {
    setSyncStatus('unauthenticated', { timestamp: null, error: '' });
    renderLiteratureTable([]);
  }

  await Promise.allSettled([overviewPromise, topVenuesPromise]);
  handleInitialUrlParams();

  window.addEventListener('offline', () => {
    if (authState.token) setSyncStatus('offline');
  });
  window.addEventListener('online', () => {
    if (authState.token) {
      Promise.all([loadGroups(), loadPapers(document.getElementById('table-search-input')?.value.trim() || '')]);
    }
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      closeModal();
      closeAuthModal();
      closeGroupModal();
    }
  });
});

function isDarkMode() {
  return document.documentElement.classList.contains('dark');
}

function syncThemeUI() {
  const dark = isDarkMode();
  const btn = document.getElementById('theme-toggle-btn');
  const icon = document.getElementById('theme-toggle-icon');
  if (btn) {
    btn.setAttribute('title', dark ? 'Switch to light mode' : 'Switch to dark mode');
    btn.setAttribute('aria-pressed', String(dark));
  }
  if (icon) {
    icon.innerHTML = dark
      ? '<circle cx="12" cy="12" r="4"></circle><path d="M12 2v2"></path><path d="M12 20v2"></path><path d="m4.93 4.93 1.41 1.41"></path><path d="m17.66 17.66 1.41 1.41"></path><path d="M2 12h2"></path><path d="M20 12h2"></path><path d="m6.34 17.66-1.41 1.41"></path><path d="m19.07 4.93-1.41 1.41"></path>'
      : '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"></path>';
  }
  if (window.ReFlowNative && typeof window.ReFlowNative.setSystemBarTheme === 'function') {
    try { window.ReFlowNative.setSystemBarTheme(dark); } catch (_) {}
  }
}

function toggleTheme() {
  const nextDark = !isDarkMode();
  document.documentElement.classList.toggle('dark', nextDark);
  try {
    localStorage.setItem('reflow_theme', nextDark ? 'dark' : 'light');
  } catch (_) {}
  syncThemeUI();
}

function switchTab(tabId) {
  const targetTab = tabId === 'projects' ? 'table' : tabId;
  const tabs = ['dashboard', 'discover', 'venues', 'evaluator', 'table', 'settings'];
  tabs.forEach((t) => {
    const tabEl = document.getElementById(`tab-${t}`);
    if (tabEl) tabEl.classList.add('hidden');
    const btn = document.getElementById(`tab-${t}-btn`);
    if (!btn) return;
    if (t === 'settings') {
      btn.classList.remove('active');
    } else {
      btn.className = 'nav-tab';
    }
  });

  const activeTabEl = document.getElementById(`tab-${targetTab}`);
  if (activeTabEl) activeTabEl.classList.remove('hidden');
  const activeBtn = document.getElementById(`tab-${targetTab}-btn`);
  if (activeBtn) {
    if (targetTab === 'settings') {
      activeBtn.classList.add('active');
    } else {
      activeBtn.className = 'nav-tab-active';
      if (typeof activeBtn.scrollIntoView === 'function' && typeof window !== 'undefined' && window.innerWidth <= 1120) {
        activeBtn.scrollIntoView({ inline: 'center', block: 'nearest' });
      }
    }
  }

  if (targetTab === 'dashboard') {
    loadDashboard();
  } else if (targetTab === 'table') {
    Promise.all([loadGroups(), loadPapers(document.getElementById('table-search-input')?.value.trim() || '')]).then(() => {
      if (tabId === 'projects') toggleProjectCards(true);
      const drawer = document.getElementById('project-cards-drawer');
      if (drawer && !drawer.classList.contains('hidden')) {
        loadProjectsView();
      }
    });
  } else if (targetTab === 'evaluator') {
    renderAuthControls();
    if (authState.token && !groupsCache.length) loadGroups();
  } else if (targetTab === 'settings') {
    renderAuthControls();
    if (authState.token) {
      loadSettings();
      loadWorkspacePlan();
    }
  } else if (targetTab === 'venues' && !venueState.loadedOnce) {
    loadVenues(0);
  }
  if (typeof lucide !== 'undefined' && lucide.createIcons) lucide.createIcons();
}

async function loadRankingsOverview() {
  const pill = document.getElementById('rankings-meta-pill');
  if (pill) {
    pill.innerHTML = `<span class="dot"></span><span>Loading index...</span>`;
  }
  try {
    const resp = await fetch('/api/rankings/overview');
    const data = await resp.json();
    if (data.available && data.meta) {
      const m = data.meta;
      const q = data.active_quartiles || {};
      if (pill) {
        pill.innerHTML = `<span class="dot"></span><span>SCImago ${escapeHtml(m.latest_sjr_year)} · ${Number(m.total_ranked_latest || 0).toLocaleString()} active</span>`;
      }
      const kActive = document.getElementById('kpi-active-venues');
      const kQ1 = document.getElementById('kpi-q1-venues');
      const kCore = document.getElementById('kpi-core-confs');
      if (kActive) kActive.textContent = Number(m.total_ranked_latest || 0).toLocaleString();
      if (kQ1) kQ1.textContent = Number(q.Q1 || 0).toLocaleString();
      if (kCore) kCore.textContent = Number(m.total_core_conferences || 0).toLocaleString();
    } else if (pill) {
      pill.innerHTML = `<span class="dot"></span><span>Rankings DB not built</span>`;
    }
  } catch (err) {
    if (pill) pill.innerHTML = `<span class="dot"></span><span>Index offline</span>`;
    console.error('Rankings overview load error:', err);
  }
}

async function loadHomeTopVenues() {
  const tbody = document.getElementById('home-top-venues-body');
  if (!tbody) return;
  try {
    const resp = await fetch('/api/venues/search?active_only=true&sort_by=rank&limit=7&offset=0');
    const data = await resp.json();
    const venues = data.venues || [];
    if (!venues.length) {
      tbody.innerHTML = '<tr><td colspan="5" class="py-8 px-4 text-center text-[#5c5c5c] text-xs">No local venue records found.</td></tr>';
      return;
    }
    tbody.innerHTML = venues.map((v) => {
      const q = v.best_quartile || 'Unranked';
      const qCls = getQuartileBadgeClass(q, null, false);
      return `
        <tr class="hover:bg-[#fafafb] transition cursor-pointer" onclick="inspectVenueModal('${escapeAttr(v.title)}', '${escapeAttr(v.issn)}', '${escapeAttr(v.source_id)}')">
          <td class="py-3 px-3 sm:px-4 font-medium text-[#5c5c5c] whitespace-nowrap">#${v.rank ? v.rank.toLocaleString() : '—'}</td>
          <td class="py-3 px-3 sm:px-4">
            <div class="font-medium text-[#141314] leading-snug">${escapeHtml(v.title)}</div>
            <div class="text-[11.5px] text-[#5c5c5c] mt-0.5">${escapeHtml(v.publisher || 'Unknown publisher')}${v.open_access ? ' · Open Access' : ''}</div>
          </td>
          <td class="py-3 px-3 sm:px-4 whitespace-nowrap"><span class="inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-medium whitespace-nowrap ${qCls}">${escapeHtml(q)}</span></td>
          <td class="py-3 px-3 sm:px-4 text-right font-medium text-[#141314] whitespace-nowrap">${v.sjr ?? '—'}</td>
          <td class="py-3 px-4 text-right text-[#454545] whitespace-nowrap hidden sm:table-cell">${v.h_index !== null && v.h_index !== undefined ? v.h_index.toLocaleString() : '—'}</td>
        </tr>
      `;
    }).join('');
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5" class="py-8 px-4 text-center text-[#991b1b] text-xs">Could not load top venues.</td></tr>`;
  }
}

// =========================================================================
// TAB 1: FIND, ORGANIZE & REVIEW PAPERS
// =========================================================================

function runQuickQuery(query) {
  document.getElementById('discover-query-input').value = query;
  discoverState.page = 1;
  executePaperSearch();
}

function handleSearchSubmit(e) {
  e.preventDefault();
  discoverState.page = 1;
  executePaperSearch();
}

function toggleDiscoverFilters() {
  const panel = document.getElementById('discover-filters-panel');
  const btn = document.getElementById('discover-filters-toggle-btn');
  if (!panel || !btn) return;
  const open = panel.classList.toggle('hidden') === false;
  btn.setAttribute('aria-expanded', String(open));
}

function updateFilterBadge() {
  const scopus = document.getElementById('filter-scopus-only')?.checked;
  const oa = document.getElementById('filter-oa-only')?.checked;
  const noPre = document.getElementById('filter-no-preprints')?.checked;
  const core = document.getElementById('filter-core-only')?.checked;
  const quartile = document.getElementById('filter-quartile')?.value || 'all';
  const sortEl = document.getElementById('filter-sort');
  const sortVal = sortEl?.value || 'recommended';
  const provider = document.getElementById('filter-provider')?.value || 'auto';
  const yFrom = document.getElementById('filter-year-from')?.value.trim() || '';
  const yTo = document.getElementById('filter-year-to')?.value.trim() || '';

  let count = 0;
  const labels = [];
  if (core) { count++; labels.push('CWTS Core'); }
  if (scopus) { count++; labels.push('Scopus Active'); }
  if (oa) { count++; labels.push('Open Access'); }
  if (noPre) { count++; labels.push('No Preprints'); }
  if (quartile !== 'all') { count++; labels.push(quartile); }
  if (provider !== 'auto') { count++; labels.push(provider.toUpperCase()); }
  if (yFrom || yTo) { count++; labels.push(`${yFrom || '…'}–${yTo || '…'}`); }
  if (sortVal !== 'recommended') count++;

  const sortText = sortEl?.options[sortEl.selectedIndex]?.text || 'Recommended';
  labels.push(sortText);

  const badge = document.getElementById('discover-filters-badge');
  if (badge) {
    badge.textContent = count;
    badge.classList.toggle('hidden', count === 0);
  }
  const summary = document.getElementById('discover-filters-summary');
  if (summary) summary.textContent = labels.join(' · ');

  const isCustom = scopus || oa || noPre || !core || quartile !== 'all' || sortVal !== 'recommended' || provider !== 'auto' || yFrom || yTo;
  const resetBtn = document.getElementById('discover-filters-reset-btn');
  if (resetBtn) resetBtn.classList.toggle('hidden', !isCustom);
}

function clearDiscoverResultsView({ showEmpty = false } = {}) {
  discoverState.results = [];
  discoverState.totalRemote = 0;
  discoverState.summary = null;

  const countEl = document.getElementById('discover-result-count');
  const providerEl = document.getElementById('discover-provider-pill');
  const scopeEl = document.getElementById('discover-scope-note');
  const pillsEl = document.getElementById('discover-summary-pills');
  const listEl = document.getElementById('discover-results-list');
  const pageInfoEl = document.getElementById('discover-page-info');
  const summaryBar = document.getElementById('discover-summary-bar');
  const pagEl = document.getElementById('discover-pagination');
  const emptyEl = document.getElementById('discover-empty-state');

  if (countEl) countEl.textContent = '';
  if (providerEl) providerEl.textContent = '';
  if (scopeEl) {
    scopeEl.textContent = '';
    scopeEl.removeAttribute('title');
  }
  if (pillsEl) pillsEl.innerHTML = '';
  if (listEl) listEl.innerHTML = '';
  if (pageInfoEl) pageInfoEl.textContent = '';
  if (summaryBar) summaryBar.classList.add('hidden');
  if (pagEl) pagEl.classList.add('hidden');
  if (emptyEl) emptyEl.classList.toggle('hidden', !showEmpty);
}

function resetDiscoverFilters() {
  document.getElementById('filter-scopus-only').checked = false;
  document.getElementById('filter-oa-only').checked = false;
  document.getElementById('filter-no-preprints').checked = false;
  document.getElementById('filter-core-only').checked = true;
  document.getElementById('filter-quartile').value = 'all';
  document.getElementById('filter-sort').value = 'recommended';
  document.getElementById('filter-provider').value = 'auto';
  document.getElementById('filter-year-from').value = '';
  document.getElementById('filter-year-to').value = '';
  updateFilterBadge();
  discoverState.page = 1;
  const q = document.getElementById('discover-query-input').value.trim();
  if (q) {
    executePaperSearch();
  } else {
    if (discoverState.abortController) {
      discoverState.abortController.abort();
      discoverState.abortController = null;
    }
    discoverState.searchSeq += 1;
    discoverState.query = '';
    document.getElementById('discover-loading').classList.add('hidden');
    document.getElementById('discover-search-btn').disabled = false;
    clearDiscoverResultsView({ showEmpty: true });
  }
}

function applyDiscoverFilters() {
  updateFilterBadge();
  discoverState.page = 1;
  const q = document.getElementById('discover-query-input').value.trim();
  if (!q) {
    if (discoverState.abortController) {
      discoverState.abortController.abort();
      discoverState.abortController = null;
    }
    discoverState.searchSeq += 1;
    discoverState.query = '';
    clearDiscoverResultsView({ showEmpty: true });
    return;
  }
  executePaperSearch();
}

function changeDiscoverPage(delta) {
  const nextPage = discoverState.page + delta;
  if (nextPage < 1) return;
  discoverState.page = nextPage;
  executePaperSearch();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

async function executePaperSearch() {
  const query = document.getElementById('discover-query-input').value.trim();
  if (!query) {
    alert('Enter a topic, title, author, or DOI to search.');
    return;
  }
  discoverState.query = query;

  if (discoverState.abortController) {
    discoverState.abortController.abort();
  }
  const controller = new AbortController();
  discoverState.abortController = controller;
  const reqSeq = ++discoverState.searchSeq;

  const quartile = document.getElementById('filter-quartile').value;
  const sortBy = document.getElementById('filter-sort').value;
  const yearFrom = document.getElementById('filter-year-from').value.trim();
  const yearTo = document.getElementById('filter-year-to').value.trim();
  const provider = document.getElementById('filter-provider').value;
  const scopusOnly = document.getElementById('filter-scopus-only').checked;
  const oaOnly = document.getElementById('filter-oa-only').checked;
  const noPreprints = document.getElementById('filter-no-preprints').checked;
  const coreOnly = document.getElementById('filter-core-only').checked;

  const params = new URLSearchParams({
    q: query,
    provider,
    quartile,
    sort_by: sortBy,
    scopus_only: scopusOnly,
    open_access_only: oaOnly,
    exclude_preprints: noPreprints,
    core_only: coreOnly,
    page: discoverState.page,
    per_page: discoverState.perPage,
  });
  if (yearFrom) params.set('year_from', yearFrom);
  if (yearTo) params.set('year_to', yearTo);

  clearDiscoverResultsView({ showEmpty: false });
  document.getElementById('discover-loading').classList.remove('hidden');

  const btn = document.getElementById('discover-search-btn');
  btn.disabled = true;

  try {
    const resp = await fetch(`/api/papers/search?${params.toString()}`, {
      signal: controller.signal,
    });
    const data = await resp.json();
    if (reqSeq !== discoverState.searchSeq) return;
    if (!resp.ok || !data.success) {
      throw new Error(data.detail || data.error || 'Search failed');
    }
    discoverState.results = data.results || [];
    discoverState.totalRemote = data.provider_total ?? data.total_remote ?? 0;
    discoverState.summary = data.summary || null;
    renderDiscoverResults(data);
  } catch (err) {
    if (err.name === 'AbortError' || reqSeq !== discoverState.searchSeq) return;
    clearDiscoverResultsView({ showEmpty: false });
    document.getElementById('discover-results-list').innerHTML = `
      <div class="framed-panel p-6 border border-[#f3c8c8] bg-[#fef2f2] text-[#991b1b] text-sm">
        Error searching papers: ${escapeHtml(err.message)}
      </div>
    `;
  } finally {
    if (reqSeq === discoverState.searchSeq) {
      document.getElementById('discover-loading').classList.add('hidden');
      btn.disabled = false;
      discoverState.abortController = null;
    }
  }
}

function getQuartileBadgeClass(quartile, coreRank, isPreprint) {
  if (quartile === 'Q1') return 'q-badge-q1';
  if (quartile === 'Q2') return 'q-badge-q2';
  if (quartile === 'Q3') return 'q-badge-q3';
  if (quartile === 'Q4') return 'q-badge-q4';
  if (coreRank && ['A*', 'A', 'B', 'C'].includes(coreRank)) return 'q-badge-core';
  if (isPreprint) return 'q-badge-unranked';
  return 'q-badge-unranked';
}

function getScoreColorClasses(score, badgeType) {
  if (badgeType === 'danger') return { text: 'text-[#991b1b]', border: 'border-[#f3c8c8]', bg: 'bg-[#fef2f2]' };
  if (score === null || score === undefined || badgeType === 'neutral') {
    return { text: 'text-[#5c5c5c]', border: 'border-[#e8e8ea]', bg: 'bg-[#f4f3f4]' };
  }
  if (score >= 80) return { text: 'text-[#1e40af]', border: 'border-[#2563eb]/20', bg: 'bg-[#2563eb]/[0.06]' };
  if (score >= 55) return { text: 'text-[#141314]', border: 'border-[#e8e8ea]', bg: 'bg-[#f4f3f4]' };
  if (score >= 30) return { text: 'text-[#854d0e]', border: 'border-[#ead7a3]', bg: 'bg-[#fef9ec]' };
  return { text: 'text-[#454545]', border: 'border-[#e8e8ea]', bg: 'bg-[#f4f3f4]' };
}

function renderDiscoverResults(data) {
  const results = data.results || [];
  const summary = data.summary || {};
  const displayedCount = Number(data.displayed_count ?? results.length);
  const filteredCount = Number(data.filtered_candidate_count ?? displayedCount);
  const candidatePoolCount = Number(data.candidate_pool_count ?? displayedCount);
  const providerTotal = Number(data.provider_total ?? data.total_remote ?? 0);
  const providerTotalIsFiltered = Boolean(data.provider_total_is_filtered);

  const summaryBar = document.getElementById('discover-summary-bar');
  const listEl = document.getElementById('discover-results-list');
  const pagEl = document.getElementById('discover-pagination');
  const scopeEl = document.getElementById('discover-scope-note');

  summaryBar.classList.remove('hidden');
  document.getElementById('discover-result-count').textContent =
    `Showing ${displayedCount} paper${displayedCount === 1 ? '' : 's'}`;
  document.getElementById('discover-provider-pill').textContent =
    `${(data.provider || 'openalex').toUpperCase()}` + (data.fallback_from ? ' fallback' : '');

  if (scopeEl) {
    const scopeParts = [];
    if (candidatePoolCount > 0) {
      if (data.has_post_filter || filteredCount !== candidatePoolCount) {
        scopeParts.push(`${filteredCount.toLocaleString()} matched filters of ${candidatePoolCount.toLocaleString()} retrieved`);
      } else if (candidatePoolCount !== displayedCount) {
        scopeParts.push(`${candidatePoolCount.toLocaleString()} retrieved candidates`);
      }
    }
    if (!data.error) {
      if (providerTotalIsFiltered) {
        scopeParts.push(`~${providerTotal.toLocaleString()} provider matches`);
        scopeEl.removeAttribute('title');
      } else {
        scopeParts.push(`~${providerTotal.toLocaleString()} unfiltered provider matches`);
        scopeEl.setAttribute('title', 'Reported by the search provider before local quartile, Scopus, or fallback filters were applied.');
      }
    }
    scopeEl.textContent = scopeParts.join(' · ');
  }

  if (displayedCount > 0) {
    const pillsHtml = [
      `<span class="text-[#5c5c5c] text-[11.5px]">This page (${displayedCount}):</span>`,
      summary.q1 ? `<span class="status-pill"><span class="dot"></span>Q1: ${summary.q1}</span>` : '',
      summary.q2 ? `<span class="neutral-pill">Q2: ${summary.q2}</span>` : '',
      summary.q3 ? `<span class="px-2.5 h-6 inline-flex items-center rounded-full text-[11.5px] font-medium bg-[#fef9ec] text-[#854d0e] border border-[#ead7a3]">Q3: ${summary.q3}</span>` : '',
      summary.q4 ? `<span class="neutral-pill">Q4: ${summary.q4}</span>` : '',
      summary.core_ranked ? `<span class="status-pill"><span class="dot"></span>CORE: ${summary.core_ranked}</span>` : '',
      `<span class="neutral-pill">Scopus Active: ${summary.scopus_active || 0}</span>`,
      `<span class="neutral-pill">Open Access: ${summary.open_access || 0}</span>`,
    ].filter(Boolean).join('');
    document.getElementById('discover-summary-pills').innerHTML = pillsHtml;
  } else {
    document.getElementById('discover-summary-pills').innerHTML = '';
  }

  if (results.length === 0) {
    if (data.error) {
      listEl.innerHTML = `
        <div class="framed-panel p-10 text-center space-y-2 text-[#5c5c5c]">
          <i data-lucide="alert-triangle" class="w-8 h-8 mx-auto text-[#854d0e]"></i>
          <p class="text-sm font-medium text-[#141314]">Search provider temporarily unavailable</p>
          <p class="text-xs max-w-xl mx-auto break-words">${escapeHtml(data.error)}</p>
          <p class="text-xs text-[#8e8e96] pt-1">Try again shortly, switch Provider to Crossref or arXiv, or add a free OpenAlex API key in Settings.</p>
        </div>
      `;
      pagEl.classList.add('hidden');
    } else {
      const noResultsTitle = discoverState.page > 1
        ? `No matching papers on page ${discoverState.page}`
        : 'No papers matched your current filters';
      const noResultsSub = discoverState.page > 1
        ? 'Try returning to the previous page, broadening the quartile filter, or adjusting your query.'
        : 'Try broadening the quartile filter, toggling off Scopus Active, or widening the year range.';
      listEl.innerHTML = `
        <div class="framed-panel p-12 text-center space-y-2 text-[#5c5c5c]">
          <i data-lucide="search-x" class="w-8 h-8 mx-auto text-[#8e8e96]"></i>
          <p class="text-sm font-medium text-[#141314]">${noResultsTitle}</p>
          <p class="text-xs">${noResultsSub}</p>
        </div>
      `;
      const showPagination = discoverState.page > 1 || Boolean(data.has_more);
      pagEl.classList.toggle('hidden', !showPagination);
      if (showPagination) {
        document.getElementById('prev-page-btn').disabled = discoverState.page <= 1;
        document.getElementById('next-page-btn').disabled = !Boolean(data.has_more);
        document.getElementById('discover-page-info').textContent = `Page ${discoverState.page} · 0 shown`;
      }
    }
    lucide.createIcons();
    return;
  }

  listEl.innerHTML = results.map((item, idx) => renderPaperCard(item, idx)).join('');

  pagEl.classList.remove('hidden');
  document.getElementById('prev-page-btn').disabled = discoverState.page <= 1;
  document.getElementById('next-page-btn').disabled = !Boolean(data.has_more);
  document.getElementById('discover-page-info').textContent = `Page ${discoverState.page} · ${displayedCount} shown`;
  lucide.createIcons();
}

function renderPaperCard(item, idx) {
  const p = item.paper || {};
  const q = item.quality || {};
  const scopus = q.scopus || {};
  const wos = q.web_of_science || {};
  const scimago = q.scimago || {};
  const impact = q.paper_impact || {};
  const core = q.core_conference || null;

  const quartile = scimago.best_quartile || 'Unranked';
  const coreRank = core && ['A*', 'A', 'B', 'C'].includes(core.rank) ? core.rank : null;
  const qBadgeClass = getQuartileBadgeClass(quartile, coreRank, q.is_preprint);
  const scoreValue = q.quality_score;
  const isUnscored = scoreValue === null || scoreValue === undefined;
  const scoreColors = getScoreColorClasses(scoreValue, q.credibility_badge);

  let primaryBadgeLabel = quartile !== 'Unranked' ? quartile : (coreRank ? `CORE ${coreRank}` : (q.is_preprint ? 'Preprint' : 'Unranked'));
  if (quartile !== 'Unranked' && coreRank) {
    primaryBadgeLabel = `${quartile} · CORE ${coreRank}`;
  }

  let alertHtml = '';
  if (p.is_retracted) {
    alertHtml = `<div class="px-6 py-2.5 alert-danger text-xs font-medium flex items-center gap-2"><i data-lucide="alert-octagon" class="w-4 h-4 shrink-0"></i><span>Retracted article flagged in OpenAlex — do not cite as active evidence.</span></div>`;
  } else if (q.is_suspected_hijacked) {
    alertHtml = `<div class="px-6 py-2.5 alert-danger text-xs font-medium flex items-center gap-2"><i data-lucide="shield-alert" class="w-4 h-4 shrink-0"></i><span>Warning: suspected hijacked or predatory venue flagged by OpenAlex.</span></div>`;
  } else if (scopus.discontinued) {
    alertHtml = `<div class="px-6 py-2.5 alert-warn text-xs font-medium flex items-center gap-2"><i data-lucide="alert-triangle" class="w-4 h-4 shrink-0"></i><span>Discontinued in Scopus — last SCImago edition ${escapeHtml(String(scopus.latest_year || 'Unknown'))}.</span></div>`;
  }

  const scopusRankText = scopus.rank
    ? `#${scopus.rank.toLocaleString()} / ${Number(scopus.total_ranked || 32193).toLocaleString()}`
    : (scopus.is_indexed ? 'Indexed' : 'Not ranked');

  const topCategories = (scimago.categories || []).slice(0, 2).map((c) => `${c.name}${c.quartile ? ` (${c.quartile})` : ''}`).join(' · ');
  const listedLabels = (wos.listed_in || []).slice(0, 4).map((b) =>
    `<span class="neutral-pill !h-[22px] !text-[11px]">${escapeHtml(b.label)}</span>`
  ).join('');

  const citesText = Number(p.cited_by_count || 0).toLocaleString();
  const velocityText = impact.citations_per_year !== undefined ? `${impact.citations_per_year}/yr` : '';
  const fwciText = p.fwci !== null && p.fwci !== undefined ? `${p.fwci}×` : '—';
  const formattedCitPct = formatPercentile(p.citation_percentile, { short: true });
  const pctBadge = p.is_in_top_1_percent
    ? '<span class="text-[#1e40af] font-medium">Top 1%</span>'
    : p.is_in_top_10_percent
      ? '<span class="text-[#1e40af] font-medium">Top 10%</span>'
      : formattedCitPct
        ? `<span>${escapeHtml(formattedCitPct)}</span>`
        : '';

  const oaLabel = wos.is_diamond_oa ? 'Diamond OA' : p.is_oa ? `${(p.oa_status || 'Open').toUpperCase()} OA` : 'Subscription';

  return `
    <article class="paper-card overflow-hidden">
      ${alertHtml}
      <div class="p-6 space-y-5">
        <!-- Top Row: Title & Meta vs Tabular Score -->
        <div class="flex flex-col md:flex-row md:items-start justify-between gap-5">
          <div class="space-y-2 flex-1 min-w-0">
            <div class="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[12px] text-[#5c5c5c]">
              <span class="capitalize">${escapeHtml((p.work_type || 'article').replace('-', ' '))}</span>
              ${p.year ? `<span class="text-[#d4d4dc]">·</span><span class="tabular-nums">${escapeHtml(p.year)}</span>` : ''}
              ${p.topic ? `<span class="text-[#d4d4dc]">·</span><span class="truncate max-w-[260px]">${escapeHtml(p.topic)}</span>` : ''}
              ${p.doi ? `<span class="text-[#d4d4dc]">·</span><a href="https://doi.org/${encodeURIComponent(p.doi)}" target="_blank" rel="noopener noreferrer" class="hover:text-[#141314] underline decoration-[#d4d4dc] underline-offset-2 truncate max-w-[220px]">${escapeHtml(p.doi)}</a>` : ''}
            </div>

            <h3 onclick="openPaperQualityModal(${idx})" class="font-display text-[20px] font-medium text-[#141314] hover:text-[#1e40af] transition cursor-pointer leading-snug tracking-[-0.02em]">
              ${escapeHtml(p.title || 'Untitled Paper')}
            </h3>

            <p class="text-[13.5px] text-[#454545] leading-relaxed">${escapeHtml(p.author || 'Unknown authors')}</p>

            <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] pt-0.5">
              <button type="button" onclick="inspectVenueModal('${escapeAttr(q.journal_name || p.journal)}', '${escapeAttr(p.issn || '')}', '${escapeAttr(scopus.source_id || '')}')" class="font-medium text-[#141314] underline decoration-[#d0d0d8] underline-offset-4 hover:decoration-[#141314] text-left">
                ${escapeHtml(q.journal_name || p.journal || 'Unknown venue')}
              </button>
              ${q.publisher && q.publisher !== 'Unknown Publisher' ? `<span class="text-[#5c5c5c]">· ${escapeHtml(q.publisher)}</span>` : ''}
            </div>
          </div>

          <!-- Clean Score & Status Block -->
          <div class="flex sm:flex-row md:flex-col items-start md:items-end gap-2.5 shrink-0">
            <div class="px-4 py-2.5 rounded-2xl border ${scoreColors.border} ${scoreColors.bg} flex items-baseline gap-2 tabular-nums whitespace-nowrap">
              <span class="font-display text-[28px] font-medium leading-none ${scoreColors.text}">${isUnscored ? '—' : scoreValue}</span>
              <span class="text-[12px] text-[#5c5c5c] whitespace-nowrap">${isUnscored ? 'Unscored' : '/ 100'}</span>
            </div>
            <div class="flex flex-wrap items-center md:justify-end gap-1.5">
              <span class="inline-flex items-center whitespace-nowrap px-2.5 h-6 rounded-full text-[11.5px] font-medium ${qBadgeClass}">${escapeHtml(primaryBadgeLabel)}</span>
              ${scopus.is_indexed
                ? `<span class="neutral-pill">Scopus ${escapeHtml(String(scopus.latest_year || 'Active'))}</span>`
                : `<span class="neutral-pill">${scopus.discontinued ? 'Scopus ended' : 'Non-Scopus'}</span>`
              }
            </div>
          </div>
        </div>

        <!-- Clean 4-Column Hairline Metric Strip -->
        <div class="paper-meta-strip">
          <div class="paper-meta-col">
            <div class="paper-meta-heading"><span>SCImago</span><span>${escapeHtml(quartile)}</span></div>
            <div class="paper-meta-primary">SJR ${scimago.sjr !== null && scimago.sjr !== undefined ? scimago.sjr : '—'}</div>
            <div class="paper-meta-sub">H-index ${scimago.h_index !== null && scimago.h_index !== undefined ? scimago.h_index.toLocaleString() : '—'}${topCategories ? ` · ${escapeHtml(topCategories)}` : ''}</div>
          </div>

          <div class="paper-meta-col">
            <div class="paper-meta-heading">
              <span>Scopus rank</span>
              ${scopus.source_id ? `<a href="${escapeAttr(scopus.verification_link)}" target="_blank" class="underline hover:text-[#141314]">#${escapeHtml(scopus.source_id)}</a>` : ''}
            </div>
            <div class="paper-meta-primary">${escapeHtml(scopusRankText)}</div>
            <div class="paper-meta-sub">${scopus.citescore_official ? `CiteScore ${scopus.citescore_official}` : `2-yr cit/doc ${scopus.citations_doc_2years ?? '—'}`} · ${escapeHtml(scopus.coverage || (scopus.is_indexed ? 'Active' : '—'))}</div>
          </div>

          <div class="paper-meta-col">
            <div class="paper-meta-heading"><span>Registries</span>${coreRank ? `<span class="text-[#1e40af] font-medium">CORE ${escapeHtml(coreRank)}</span>` : ''}</div>
            <div class="flex flex-wrap gap-1 pt-0.5">
              ${listedLabels || `<span class="paper-meta-sub !mt-0">${wos.is_indexed ? 'CWTS Core' : 'No selective list flags'}</span>`}
            </div>
          </div>

          <div class="paper-meta-col">
            <div class="paper-meta-heading"><span>Paper impact</span>${pctBadge}</div>
            <div class="paper-meta-primary">${citesText} citations${velocityText ? ` <span class="text-[12px] font-normal text-[#5c5c5c]">(${velocityText})</span>` : ''}</div>
            <div class="paper-meta-sub">FWCI ${fwciText} · ${escapeHtml(oaLabel)}</div>
          </div>
        </div>

        ${p.abstract ? `
          <div class="text-[13px] text-[#5c5c5c] bg-[#f8f8fa] rounded-xl px-4 py-3">
            <p id="abs-${idx}" class="line-clamp-2 leading-relaxed">${escapeHtml(p.abstract)}</p>
            <button type="button" onclick="toggleAbstract(${idx}, this)" class="text-[12px] text-[#141314] hover:underline mt-1.5 font-medium">Read full abstract</button>
          </div>
        ` : ''}

        <!-- Action Footer -->
        <div class="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div class="flex flex-wrap items-center gap-2">
            <button type="button" onclick="openPaperQualityModal(${idx})" class="btn-pill-secondary h-8 px-3.5 text-[12px] inline-flex items-center gap-1.5">
              <span>Quality breakdown</span>
            </button>
            ${p.pdf_url ? `<a href="${escapeAttr(p.pdf_url)}" target="_blank" rel="noopener noreferrer" class="btn-pill-secondary h-8 px-3.5 text-[12px] inline-flex items-center gap-1.5"><span>PDF</span><i data-lucide="arrow-up-right" class="w-3.5 h-3.5"></i></a>` : ''}
            ${(p.landing_url || p.doi) ? `<a href="${escapeAttr(p.landing_url || ('https://doi.org/' + p.doi))}" target="_blank" rel="noopener noreferrer" class="btn-pill-secondary h-8 px-3.5 text-[12px] inline-flex items-center gap-1.5"><span>Publisher</span><i data-lucide="arrow-up-right" class="w-3.5 h-3.5"></i></a>` : ''}
          </div>
          <button type="button" onclick="sendSearchPaperToReview(${idx})" class="btn-pill-primary h-8 px-4 text-[12px] inline-flex items-center gap-1.5">
            <i data-lucide="plus" class="w-3.5 h-3.5"></i>
            <span>Add to review</span>
          </button>
        </div>
      </div>
    </article>
  `;
}

function toggleAbstract(idx, btn) {
  const el = document.getElementById(`abs-${idx}`);
  if (!el) return;
  if (el.classList.contains('line-clamp-2')) {
    el.classList.remove('line-clamp-2');
    btn.textContent = 'Show less';
  } else {
    el.classList.add('line-clamp-2');
    btn.textContent = 'Read full abstract';
  }
}

function renderQuartileHistoryBars(historyObj) {
  const years = Object.keys(historyObj || {}).sort();
  if (!years.length) {
    return '<p class="text-[#5c5c5c] text-[13px] py-2">No multi-year SCImago history recorded for this venue.</p>';
  }
  const maxSjr = Math.max(...years.map((y) => Number(historyObj[y]?.sjr || 0)), 0.1);
  const latestYr = years[years.length - 1];
  return `
    <div class="framed-panel p-4">
      <div class="flex items-end gap-2.5 overflow-x-auto pb-1">
        ${years.map((yr) => {
          const entry = historyObj[yr] || {};
          const q = entry.q || '—';
          const sjr = entry.sjr !== null && entry.sjr !== undefined ? entry.sjr : null;
          const heightPx = sjr ? Math.max(12, Math.round((sjr / maxSjr) * 64)) : 10;
          const barBg = yr === latestYr ? 'var(--text)' : (q === 'Q1' ? 'var(--status)' : 'var(--hairline)');
          const qStyle = q === 'Q1' ? 'color:var(--status-text);font-weight:500;' : 'color:var(--text-muted);';
          return `
            <div class="flex flex-col items-center flex-1 min-w-[44px] gap-1" title="${yr}: ${q}, SJR ${sjr ?? 'N/A'}, Rank #${entry.rank ?? 'N/A'}">
              <span class="text-[11px] tabular-nums" style="${qStyle}">${escapeHtml(q)}</span>
              <div class="w-full h-[68px] flex items-end justify-center">
                <div style="width:14px;height:${heightPx}px;background:${barBg};border-radius:4px 4px 2px 2px;"></div>
              </div>
              <span class="text-[11px] font-medium text-[#141314] tabular-nums">${sjr !== null ? sjr : '—'}</span>
              <span class="text-[11px] text-[#5c5c5c] tabular-nums">${yr}</span>
            </div>
          `;
        }).join('')}
      </div>
    </div>
  `;
}

function renderPaperCitationTrajectory(countsByYear) {
  if (!countsByYear || !countsByYear.length) return '';
  const sorted = [...countsByYear].sort((a, b) => a.year - b.year).slice(-8);
  const maxC = Math.max(...sorted.map((c) => c.cited_by_count || 0), 1);
  const latestYr = sorted[sorted.length - 1]?.year;
  return `
    <div class="space-y-2.5">
      <h4 class="font-display text-[14px] font-medium text-[#141314]">Citation trajectory</h4>
      <div class="framed-panel p-4">
        <div class="flex items-end gap-2.5 overflow-x-auto pb-1">
          ${sorted.map((c) => {
            const h = Math.max(8, Math.round(((c.cited_by_count || 0) / maxC) * 56));
            const isNow = c.year === latestYr;
            return `
              <div class="flex flex-col items-center flex-1 min-w-[48px] gap-1">
                <span class="text-[11px] font-medium text-[#141314] tabular-nums">${(c.cited_by_count || 0).toLocaleString()}</span>
                <div class="w-full h-[60px] flex items-end justify-center">
                  <div style="width:14px;height:${h}px;background:${isNow ? 'var(--text)' : 'var(--hairline)'};border-radius:4px 4px 2px 2px;"></div>
                </div>
                <span class="text-[11px] text-[#5c5c5c] tabular-nums">${c.year}</span>
              </div>
            `;
          }).join('')}
        </div>
      </div>
    </div>
  `;
}

function openPaperQualityModal(idx) {
  const item = discoverState.results[idx];
  if (!item) return;
  const p = item.paper || {};
  const q = item.quality || {};
  const scopus = q.scopus || {};
  const wos = q.web_of_science || {};
  const scimago = q.scimago || {};
  const impact = q.paper_impact || {};

  document.getElementById('modal-title').textContent = p.title || 'Paper Quality Details';

  const isUnscored = q.quality_score === null || q.quality_score === undefined;
  const venuePts = q.venue_points_60 ?? 0;
  const impactPts = impact.paper_points_40 ?? 0;
  const venuePct = Math.round((venuePts / 60) * 100);
  const impactPct = Math.round((impactPts / 40) * 100);
  const scorePillHtml = isUnscored
    ? '<span class="neutral-pill">Unscored</span>'
    : q.credibility_badge === 'danger'
      ? `<span class="inline-flex items-center h-6 px-2.5 rounded-full text-[11.5px] font-medium bg-[#fef2f2] border border-[#f3c8c8] text-[#991b1b]">${q.quality_score} / 100</span>`
      : `<span class="status-pill"><span class="dot"></span>${q.quality_score} / 100</span>`;

  const catHtml = (scimago.categories || []).length
    ? scimago.categories.map((c) => {
        const cls = getQuartileBadgeClass(c.quartile, null, false);
        return `<span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[12px] ${cls}">${escapeHtml(c.name)}${c.quartile ? ` <strong class="font-medium">${escapeHtml(c.quartile)}</strong>` : ''}</span>`;
      }).join('')
    : '<span class="text-[12.5px] text-[#5c5c5c]">No subject category quartiles available.</span>';

  const listHtml = (wos.listed_in || []).length
    ? wos.listed_in.map((b) => `<span class="neutral-pill !h-[26px] !text-[12px]">${escapeHtml(b.label)}</span>`).join('')
    : '<span class="text-[12.5px] text-[#5c5c5c]">No selective registries listed.</span>';

  document.getElementById('modal-content').innerHTML = `
    <div class="space-y-6 text-[13px]">
      <!-- Inset Metadata Grid -->
      <div class="bg-[#f4f3f4] rounded-2xl p-4 sm:p-5 grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2.5">
        <div><span class="text-[#5c5c5c]">Authors</span><div class="text-[#141314] font-medium mt-0.5">${escapeHtml(p.author || 'Unknown')}</div></div>
        <div><span class="text-[#5c5c5c]">Venue</span><div class="text-[#141314] font-medium mt-0.5">${escapeHtml(q.journal_name || p.journal || 'Unknown')}</div></div>
        <div><span class="text-[#5c5c5c]">Year &amp; type</span><div class="text-[#141314] mt-0.5 tabular-nums">${escapeHtml(p.year || '—')} · <span class="capitalize">${escapeHtml((p.work_type || 'article').replace('-', ' '))}</span></div></div>
        <div><span class="text-[#5c5c5c]">ISSN &amp; publisher</span><div class="text-[#141314] mt-0.5 tabular-nums">${escapeHtml(q.issn || 'N/A')} · ${escapeHtml(q.publisher || 'N/A')}</div></div>
        <div><span class="text-[#5c5c5c]">DOI</span><div class="mt-0.5 tabular-nums">${p.doi ? `<a href="https://doi.org/${encodeURIComponent(p.doi)}" target="_blank" rel="noopener noreferrer" class="text-[#1e40af] hover:underline">${escapeHtml(p.doi)}</a>` : '<span class="text-[#5c5c5c]">N/A</span>'}</div></div>
        <div><span class="text-[#5c5c5c]">Topic</span><div class="text-[#141314] mt-0.5">${escapeHtml([p.domain, p.field, p.topic].filter(Boolean).join(' · ') || 'General')}</div></div>
      </div>

      <!-- Composite Quality Score (exact Feature 1 design) -->
      <div class="framed-panel">
        <div class="framed-head">
          <span>${escapeHtml(q.credibility_score || 'Composite quality score')}</span>
          ${scorePillHtml}
        </div>
        <div class="p-5 space-y-3.5 tabular-nums">
          <div class="space-y-1.5">
            <div class="flex justify-between text-[12.5px] text-[#454545]">
              <span>Venue Prestige</span>
              <span class="font-medium text-[#141314]">${venuePts} / 60</span>
            </div>
            <div class="h-2 bg-[#f4f3f4] rounded-full overflow-hidden">
              <div style="width:${venuePct}%;height:100%;background:var(--text);border-radius:9999px;"></div>
            </div>
          </div>

          <div class="space-y-1.5">
            <div class="flex justify-between text-[12.5px] text-[#454545]">
              <span>Paper Impact (FWCI &amp; percentiles)</span>
              <span class="font-medium text-[#141314]">${impactPts} / 40</span>
            </div>
            <div class="h-2 bg-[#f4f3f4] rounded-full overflow-hidden">
              <div style="width:${impactPct}%;height:100%;background:#71717a;border-radius:9999px;"></div>
            </div>
          </div>

          ${q.recommendation ? `<p class="text-[12.5px] text-[#5c5c5c] pt-1 leading-relaxed">${escapeHtml(q.recommendation)}</p>` : ''}
        </div>
      </div>

      <!-- 3-Index Framed Cards -->
      <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5">
        <div class="framed-panel p-4 space-y-2.5 flex flex-col">
          <div class="flex items-center justify-between gap-2">
            <span class="font-display font-medium text-[14px] text-[#141314]">Scopus Index</span>
            ${scopus.is_indexed ? '<span class="status-pill !h-[20px] !text-[10.5px]"><span class="dot"></span>Active</span>' : '<span class="neutral-pill !h-[20px] !text-[10.5px]">Unlisted</span>'}
          </div>
          <div class="space-y-1.5 text-[12.5px] text-[#454545] tabular-nums flex-1">
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">Rank</span><span class="font-medium text-[#141314]">${scopus.rank ? `#${scopus.rank.toLocaleString()}${formatPercentile(scopus.percentile, { short: true }) ? ` (${escapeHtml(formatPercentile(scopus.percentile, { short: true }))})` : ''}` : 'N/A'}</span></div>
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">2-yr cit/doc</span><span class="text-[#141314]">${scopus.citations_doc_2years ?? 'N/A'}</span></div>
            ${scopus.citescore_official ? `<div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">CiteScore</span><span class="font-medium text-[#141314]">${scopus.citescore_official}</span></div>` : `<div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">3-yr density</span><span class="text-[#141314]">${scopus.three_year_citation_density ?? 'N/A'}</span></div>`}
          </div>
          <a href="${escapeAttr(scopus.verification_link || 'https://www.scopus.com/sources.uri')}" target="_blank" rel="noopener noreferrer" class="text-[12px] font-medium text-[#141314] hover:underline underline-offset-4">Verify on Scopus →</a>
        </div>

        <div class="framed-panel p-4 space-y-2.5 flex flex-col">
          <div class="flex items-center justify-between gap-2">
            <span class="font-display font-medium text-[14px] text-[#141314]">SCImago (SJR)</span>
            <span class="inline-flex items-center h-5 px-2 rounded-full text-[10.5px] font-medium ${getQuartileBadgeClass(scimago.best_quartile || 'Unranked', null, false)}">${escapeHtml(scimago.best_quartile || 'Unranked')}</span>
          </div>
          <div class="space-y-1.5 text-[12.5px] text-[#454545] tabular-nums flex-1">
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">SJR score</span><span class="font-medium text-[#141314]">${scimago.sjr ?? 'N/A'}</span></div>
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">H-index</span><span class="text-[#141314]">${scimago.h_index ?? 'N/A'}</span></div>
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">Policy cites</span><span class="text-[#141314]">${scimago.overton_policy_citations ?? 0}</span></div>
          </div>
          <a href="${escapeAttr(scimago.verification_link || 'https://www.scimagojr.com/')}" target="_blank" rel="noopener noreferrer" class="text-[12px] font-medium text-[#141314] hover:underline underline-offset-4">Verify on SCImagoJR →</a>
        </div>

        <div class="framed-panel p-4 space-y-2.5 flex flex-col">
          <div class="flex items-center justify-between gap-2">
            <span class="font-display font-medium text-[14px] text-[#141314]">Paper Impact</span>
            <span class="neutral-pill !h-[20px] !text-[10.5px]">${p.is_oa ? 'Open Access' : 'Closed'}</span>
          </div>
          <div class="space-y-1.5 text-[12.5px] text-[#454545] tabular-nums flex-1">
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">Citations</span><span class="font-medium text-[#141314]">${Number(p.cited_by_count || 0).toLocaleString()}</span></div>
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">Velocity</span><span class="text-[#141314]">${Number(impact.citations_per_year ?? 0).toLocaleString()}/yr</span></div>
            <div class="flex justify-between gap-2"><span class="text-[#5c5c5c]">FWCI / pct</span><span class="text-[#141314]">${p.fwci ?? 'N/A'} · ${escapeHtml(formatPercentile(p.citation_percentile, { short: true }) || 'N/A')}</span></div>
          </div>
          <a href="${escapeAttr(wos.verification_link || 'https://mjl.clarivate.com/')}" target="_blank" rel="noopener noreferrer" class="text-[12px] font-medium text-[#141314] hover:underline underline-offset-4">Check Clarivate MJL →</a>
        </div>
      </div>

      <!-- Subject Categories -->
      <div class="space-y-2.5">
        <h4 class="font-display text-[14px] font-medium text-[#141314]">Subject categories &amp; quartiles</h4>
        <div class="flex flex-wrap gap-2">${catHtml}</div>
      </div>

      <!-- Registries -->
      <div class="space-y-2.5">
        <h4 class="font-display text-[14px] font-medium text-[#141314]">International registries</h4>
        <div class="flex flex-wrap gap-2">${listHtml}</div>
      </div>

      <!-- Historical Quartiles & SJR -->
      <div class="space-y-2.5">
        <h4 class="font-display text-[14px] font-medium text-[#141314]">Venue SJR &amp; quartile history</h4>
        ${renderQuartileHistoryBars(scimago.history)}
      </div>

      ${renderPaperCitationTrajectory(p.counts_by_year)}

      ${p.abstract ? `
        <div class="bg-[#f4f3f4] rounded-2xl p-5 space-y-2">
          <h4 class="font-display text-[14px] font-medium text-[#141314]">Abstract</h4>
          <p class="text-[13.5px] text-[#454545] leading-relaxed">${escapeHtml(p.abstract)}</p>
        </div>
      ` : ''}
    </div>
  `;

  document.getElementById('details-modal').classList.remove('hidden');
  lucide.createIcons();
}

async function inspectVenueModal(title, issn, sourceId) {
  document.getElementById('modal-title').textContent = title || 'Venue Profile';
  document.getElementById('modal-content').innerHTML = `
    <div class="py-12 text-center text-[#5c5c5c] text-[13px]">Loading Scopus &amp; SCImago venue metrics...</div>
  `;
  document.getElementById('details-modal').classList.remove('hidden');

  try {
    const params = new URLSearchParams();
    if (title) params.set('title', title);
    if (issn) params.set('issn', issn);
    if (sourceId) params.set('source_id', sourceId);
    const resp = await fetch(`/api/venues/lookup?${params.toString()}`);
    const data = await resp.json();
    const q = data.evaluation || {};
    const scopus = q.scopus || {};
    const wos = q.web_of_science || {};
    const scimago = q.scimago || {};

    const catHtml = (scimago.categories || []).length
      ? scimago.categories.map((c) => {
          const cls = getQuartileBadgeClass(c.quartile, null, false);
          return `<span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[12px] ${cls}">${escapeHtml(c.name)}${c.quartile ? ` <strong class="font-medium">${escapeHtml(c.quartile)}</strong>` : ''}</span>`;
        }).join('')
      : '<span class="text-[12.5px] text-[#5c5c5c]">N/A</span>';

    document.getElementById('modal-content').innerHTML = `
      <div class="space-y-6 text-[13px]">
        <div class="bg-[#f4f3f4] rounded-2xl p-4 sm:p-5 grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2.5">
          <div><span class="text-[#5c5c5c]">Venue</span><div class="text-[#141314] font-medium mt-0.5">${escapeHtml(q.journal_name)}</div></div>
          <div><span class="text-[#5c5c5c]">Publisher</span><div class="text-[#141314] mt-0.5">${escapeHtml(q.publisher)}</div></div>
          <div><span class="text-[#5c5c5c]">ISSN(s)</span><div class="text-[#141314] mt-0.5 tabular-nums">${escapeHtml(q.issn)}</div></div>
          <div><span class="text-[#5c5c5c]">Country / Region</span><div class="text-[#141314] mt-0.5">${escapeHtml([q.country, q.region].filter(Boolean).join(' · ') || 'N/A')}</div></div>
          <div><span class="text-[#5c5c5c]">Coverage</span><div class="text-[#141314] mt-0.5 tabular-nums">${escapeHtml(scopus.coverage || 'N/A')}</div></div>
          <div><span class="text-[#5c5c5c]">Standing</span><div class="mt-0.5"><span class="status-pill"><span class="dot"></span>${escapeHtml(q.credibility_score || '')} (${q.credibility_points ?? 0}/100)</span></div></div>
        </div>

        <div class="grid grid-cols-2 sm:grid-cols-4 gap-3.5 tabular-nums">
          <div class="framed-panel p-4">
            <div class="text-[12px] text-[#5c5c5c]">Best quartile</div>
            <div class="font-display text-[24px] font-medium text-[#1e40af] mt-1">${escapeHtml(scimago.best_quartile || '—')}</div>
          </div>
          <div class="framed-panel p-4">
            <div class="text-[12px] text-[#5c5c5c]">Global SJR rank</div>
            <div class="font-display text-[24px] font-medium text-[#141314] mt-1">${scopus.rank ? `#${scopus.rank.toLocaleString()}` : '—'}</div>
            <div class="text-[11px] text-[#5c5c5c] mt-0.5">${escapeHtml(formatPercentile(scopus.percentile))}</div>
          </div>
          <div class="framed-panel p-4">
            <div class="text-[12px] text-[#5c5c5c]">SJR / H-index</div>
            <div class="font-display text-[20px] font-medium text-[#141314] mt-1.5">${scimago.sjr ?? '—'} <span class="text-[#8e8e96] font-normal">/</span> ${scimago.h_index ?? '—'}</div>
          </div>
          <div class="framed-panel p-4">
            <div class="text-[12px] text-[#5c5c5c]">2-yr cit/doc</div>
            <div class="font-display text-[24px] font-medium text-[#141314] mt-1">${scopus.citations_doc_2years ?? '—'}</div>
          </div>
        </div>

        <div class="space-y-2.5">
          <h4 class="font-display text-[14px] font-medium text-[#141314]">Subject categories &amp; quartiles</h4>
          <div class="flex flex-wrap gap-2">${catHtml}</div>
        </div>

        <div class="space-y-2.5">
          <h4 class="font-display text-[14px] font-medium text-[#141314]">Quartile &amp; SJR history</h4>
          ${renderQuartileHistoryBars(scimago.history)}
        </div>

        <div class="flex flex-wrap gap-2 pt-2 border-t border-[#e8e8ea]">
          <a href="${escapeAttr(scopus.verification_link || 'https://www.scopus.com/sources.uri')}" target="_blank" rel="noopener noreferrer" class="btn-pill-secondary !h-9 !px-4 !text-xs">Verify in Scopus →</a>
          <a href="${escapeAttr(scimago.verification_link || 'https://www.scimagojr.com/')}" target="_blank" rel="noopener noreferrer" class="btn-pill-secondary !h-9 !px-4 !text-xs">Verify in SCImagoJR →</a>
          <a href="${escapeAttr(wos.verification_link || 'https://mjl.clarivate.com/')}" target="_blank" rel="noopener noreferrer" class="btn-pill-secondary !h-9 !px-4 !text-xs">Check Clarivate MJL →</a>
        </div>
      </div>
    `;
    lucide.createIcons();
  } catch (err) {
    document.getElementById('modal-content').innerHTML = `<div class="text-[#991b1b] text-[13px]">Failed to load venue: ${escapeHtml(err.message)}</div>`;
  }
}

async function sendSearchPaperToReview(idx) {
  const item = discoverState.results[idx];
  if (!item) return;
  const p = item.paper || {};
  const q = item.quality || {};

  let sections = {
    methodology: 'Methodology detailed in paper abstract/text.',
    result: 'Results presented in publication.',
    limitations: 'Review full text for study scope and limitations.',
    relevance: p.topic ? `Relevant to ${p.topic}.` : 'Relevant to literature review.',
  };

  try {
    const resp = await fetch('/api/papers/extract-from-search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: p.title || '',
        abstract: p.abstract || '',
        topic: p.topic || '',
        field: p.field || '',
      }),
    });
    if (resp.ok) {
      const data = await resp.json();
      if (data.sections) sections = data.sections;
    }
  } catch (err) {
    console.warn('Section extraction fallback:', err);
  }

  currentEvaluatedData = {
    paper: {
      title: p.title || '',
      author: p.author || '',
      journal: q.journal_name || p.journal || '',
      year: p.year || '',
      doi: p.doi || '',
      methodology: sections.methodology || '',
      result: sections.result || '',
      limitations: sections.limitations || '',
      relevance: sections.relevance || '',
      extraction_details: sections.extraction_details || null,
    },
    evaluation: q,
  };

  renderEvaluationReport(currentEvaluatedData);
  switchTab('evaluator');
  setTimeout(() => {
    document.getElementById('permission-gate-box').scrollIntoView({ behavior: 'smooth' });
  }, 150);
}

// =========================================================================
// TAB 2: JOURNAL & SCOPUS RANKINGS EXPLORER
// =========================================================================

function handleVenueSearch(e) {
  e.preventDefault();
  loadVenues(0);
}

function changeVenuePage(delta) {
  const nextOffset = Math.max(0, venueState.offset + delta * venueState.limit);
  loadVenues(nextOffset);
}

async function loadVenues(offset = 0) {
  venueState.offset = offset;
  venueState.loadedOnce = true;

  const params = new URLSearchParams({
    q: document.getElementById('venue-query-input').value.trim(),
    quartile: document.getElementById('venue-quartile-select').value,
    area: document.getElementById('venue-area-select').value,
    venue_type: document.getElementById('venue-type-select').value,
    open_access_only: document.getElementById('venue-oa-check').checked,
    active_only: document.getElementById('venue-active-check').checked,
    sort_by: document.getElementById('venue-sort-select').value,
    limit: venueState.limit,
    offset,
  });

  const tbody = document.getElementById('venues-table-body');
  tbody.innerHTML = '<tr><td colspan="9" class="p-8 text-center text-[#5c5c5c]">Querying local SCImago / Scopus catalog...</td></tr>';

  try {
    const resp = await fetch(`/api/venues/search?${params.toString()}`);
    const data = await resp.json();
    const venues = data.venues || [];
    venueState.total = data.total || 0;

    document.getElementById('venue-total-label').textContent = `${venueState.total.toLocaleString()} matching venues`;
    document.getElementById('venue-prev-btn').disabled = offset <= 0;
    document.getElementById('venue-next-btn').disabled = offset + venueState.limit >= venueState.total;
    const startIdx = venueState.total ? offset + 1 : 0;
    const endIdx = Math.min(offset + venues.length, venueState.total);
    document.getElementById('venue-page-label').textContent = `Showing ${startIdx.toLocaleString()}–${endIdx.toLocaleString()} of ${venueState.total.toLocaleString()}`;

    if (!venues.length) {
      tbody.innerHTML = '<tr><td colspan="9" class="p-8 text-center text-[#5c5c5c]">No venues matched those filters.</td></tr>';
      return;
    }

    tbody.innerHTML = venues.map((v) => {
      const q = v.best_quartile || 'Unranked';
      const qCls = getQuartileBadgeClass(q, null, false);
      const cats = (v.categories || []).slice(0, 2).map((c) => `${c.name}${c.quartile ? ` (${c.quartile})` : ''}`).join('; ');
      return `
        <tr class="hover:bg-[#fafafb] transition cursor-pointer" onclick="inspectVenueModal('${escapeAttr(v.title)}', '${escapeAttr(v.issn)}', '${escapeAttr(v.source_id)}')">
          <td class="py-3 px-3 whitespace-nowrap">
            <div class="font-medium text-[#141314]">${v.rank ? `#${v.rank.toLocaleString()}` : '—'}</div>
            ${formatPercentile(v.percentile, { short: true }) ? `<div class="text-[11px] text-[#5c5c5c]">${escapeHtml(formatPercentile(v.percentile, { short: true }))}</div>` : ''}
          </td>
          <td class="py-3 px-3">
            <div class="font-medium text-[#141314] leading-snug">${escapeHtml(v.title)}</div>
            <div class="text-[11.5px] text-[#5c5c5c] mt-0.5">${escapeHtml(v.publisher || 'Unknown')}${v.country ? ` · ${escapeHtml(v.country)}` : ''}${v.open_access ? ' · Open Access' : ''}</div>
          </td>
          <td class="py-3 px-3 whitespace-nowrap"><span class="inline-flex items-center whitespace-nowrap px-2.5 py-0.5 rounded-full text-[11px] font-medium ${qCls}">${escapeHtml(q)}</span></td>
          <td class="py-3 px-3 text-right font-medium text-[#141314] whitespace-nowrap">${v.sjr ?? '—'}</td>
          <td class="py-3 px-3 text-right text-[#454545] whitespace-nowrap hidden sm:table-cell">${v.h_index !== null ? v.h_index.toLocaleString() : '—'}</td>
          <td class="py-3 px-3 text-right text-[#454545] whitespace-nowrap hidden lg:table-cell">${v.citations_doc_2years ?? '—'}</td>
          <td class="py-3 px-3 text-[#5c5c5c] whitespace-nowrap hidden md:table-cell">${escapeHtml(v.coverage || String(v.latest_year || ''))}</td>
          <td class="py-3 px-3 text-[#5c5c5c] max-w-[200px] truncate hidden xl:table-cell" title="${escapeHtml(cats)}">${escapeHtml(cats || '—')}</td>
          <td class="py-3 px-3 text-right whitespace-nowrap">
            <button type="button" class="btn-pill-secondary !h-7 !px-3 !text-[11.5px]">View</button>
          </td>
        </tr>
      `;
    }).join('');
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="9" class="p-8 text-center text-[#991b1b]">Error: ${escapeHtml(err.message)}</td></tr>`;
  }
}

// =========================================================================
// TAB 3: MULTIMODAL INPUT EVALUATOR
// =========================================================================

function setInputMode(mode) {
  currentInputMode = mode;
  ['image', 'text', 'doi', 'pdf'].forEach((m) => {
    document.getElementById(`input-container-${m}`).classList.add('hidden');
    document.getElementById(`mode-${m}-btn`).className = 'mode-btn';
  });
  document.getElementById(`input-container-${mode}`).classList.remove('hidden');
  document.getElementById(`mode-${mode}-btn`).className = 'mode-btn active';
  lucide.createIcons();
}

function setupDropZone() {
  const dropZone = document.getElementById('drop-zone');
  const fileInput = document.getElementById('file-input');
  const pdfInput = document.getElementById('pdf-file-input');
  if (!dropZone) return;

  fileInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) handleSelectedFile(e.target.files[0]);
  });
  pdfInput.addEventListener('change', (e) => {
    if (e.target.files && e.target.files[0]) {
      selectedFile = e.target.files[0];
      document.getElementById('pdf-filename').textContent = `Selected: ${selectedFile.name} (${(selectedFile.size / 1024 / 1024).toFixed(2)} MB)`;
    }
  });

  ['dragenter', 'dragover'].forEach((eventName) => {
    dropZone.addEventListener(eventName, (e) => {
      e.preventDefault();
      dropZone.classList.add('border-blue-500', 'bg-blue-500/10');
    }, false);
  });
  ['dragleave', 'drop'].forEach((eventName) => {
    dropZone.addEventListener(eventName, (e) => {
      e.preventDefault();
      dropZone.classList.remove('border-blue-500', 'bg-blue-500/10');
    }, false);
  });
  dropZone.addEventListener('drop', (e) => {
    if (e.dataTransfer.files && e.dataTransfer.files[0]) handleSelectedFile(e.dataTransfer.files[0]);
  });
}

function handleSelectedFile(file) {
  selectedFile = file;
  if (file.type.startsWith('image/')) {
    const reader = new FileReader();
    reader.onload = (e) => {
      document.getElementById('preview-img').src = e.target.result;
      document.getElementById('preview-filename').textContent = `${file.name} (${(file.size / 1024).toFixed(1)} KB)`;
      document.getElementById('drop-zone-idle').classList.add('hidden');
      document.getElementById('drop-zone-preview').classList.remove('hidden');
    };
    reader.readAsDataURL(file);
  } else if (file.name.toLowerCase().endsWith('.pdf')) {
    setInputMode('pdf');
    document.getElementById('pdf-filename').textContent = `Selected: ${file.name} (${(file.size / 1024 / 1024).toFixed(2)} MB)`;
  }
}

function clearSelectedFile(e) {
  if (e) e.stopPropagation();
  selectedFile = null;
  const fileEl = document.getElementById('file-input');
  if (fileEl) fileEl.value = '';
  document.getElementById('drop-zone-idle').classList.remove('hidden');
  document.getElementById('drop-zone-preview').classList.add('hidden');
}

async function startEvaluation() {
  if (!authState.token) {
    pendingAuthCallback = () => startEvaluation();
    openAuthModal('login', 'Sign in to upload and evaluate research papers.');
    return;
  }

  const evalBtn = document.getElementById('evaluate-btn');
  const evalBtnText = document.getElementById('evaluate-btn-text');
  const loadingIndicator = document.getElementById('loading-indicator');
  const loadingSubtext = document.getElementById('loading-subtext');
  const reportCard = document.getElementById('evaluation-report-card');

  let textContent = null;
  let doiVal = null;
  let fileToUpload = null;

  if (currentInputMode === 'image') {
    if (!selectedFile) return alert('Please upload or drag & drop an image screenshot.');
    fileToUpload = selectedFile;
  } else if (currentInputMode === 'text') {
    textContent = document.getElementById('text-input').value.trim();
    if (!textContent) return alert('Please paste the paper text, title, or abstract.');
  } else if (currentInputMode === 'doi') {
    doiVal = document.getElementById('doi-input').value.trim();
    if (!doiVal) return alert('Please enter a DOI or URL.');
  } else if (currentInputMode === 'pdf') {
    if (!selectedFile) return alert('Please select a PDF file.');
    fileToUpload = selectedFile;
  }

  evalBtn.disabled = true;
  evalBtnText.textContent = 'Evaluating...';
  loadingIndicator.classList.remove('hidden');
  reportCard.classList.add('hidden');
  loadingSubtext.textContent = 'Querying OpenAlex, Crossref, Scopus 2025, CORE 2026 & SCImago...';

  if (fileToUpload && fileToUpload.type.startsWith('image/')) {
    try {
      loadingSubtext.textContent = 'Loading OCR engine...';
      const TesseractLib = await ensureTesseractLoaded();
      loadingSubtext.textContent = 'Scanning screenshot via Optical Character Recognition...';
      const ocrResult = await TesseractLib.recognize(fileToUpload, 'eng', {
        logger: (m) => {
          if (m.status === 'recognizing text') {
            loadingSubtext.textContent = `OCR in progress: ${Math.round(m.progress * 100)}%`;
          }
        },
      });
      textContent = ocrResult.data.text;
    } catch (ocrErr) {
      console.warn('Local OCR note:', ocrErr);
    }
  }

  const formData = new FormData();
  formData.append('input_type', currentInputMode);
  if (textContent) formData.append('text_content', textContent);
  if (doiVal) formData.append('doi', doiVal);
  if (fileToUpload) formData.append('file', fileToUpload);

  try {
    const resp = await fetch('/api/evaluate', { method: 'POST', body: formData });
    const data = await resp.json();
    if (!data.success) throw new Error(data.detail || 'Evaluation failed');
    currentEvaluatedData = data;
    renderEvaluationReport(data);
  } catch (err) {
    alert(`Error evaluating paper: ${err.message}`);
  } finally {
    evalBtn.disabled = false;
    evalBtnText.textContent = 'Generate report';
    loadingIndicator.classList.add('hidden');
  }
}

function renderEvaluationReport(data) {
  const reportCard = document.getElementById('evaluation-report-card');
  const paper = data.paper || {};
  const evalData = data.evaluation || {};
  const scopus = evalData.scopus || {};
  const wos = evalData.web_of_science || {};
  const scimago = evalData.scimago || {};

  document.getElementById('eval-paper-title').textContent = paper.title || 'Untitled Paper';
  document.getElementById('eval-paper-authors').textContent = paper.author || 'Authors not identified';
  document.getElementById('eval-paper-venue').textContent = evalData.journal_name || paper.journal || 'Venue unknown';
  document.getElementById('eval-paper-year').textContent = paper.year ? `(${paper.year})` : '';
  document.getElementById('eval-paper-doi').textContent = paper.doi ? `DOI: ${paper.doi}` : '';

  const credScoreEl = document.getElementById('eval-credibility-score');
  credScoreEl.textContent = evalData.credibility_score || 'Evaluation Complete';
  const badgeBox = document.getElementById('credibility-badge-box');
  const badgeTone = getScoreColorClasses(evalData.credibility_points, evalData.credibility_badge);
  badgeBox.className = `score-inset border min-w-[220px] ${badgeTone.bg} ${badgeTone.border}`;
  credScoreEl.className = `text-base font-medium mt-0.5 ${badgeTone.text}`;
  const coreLabel = evalData.core_conference ? ` • CORE ${evalData.core_conference.rank}` : '';
  document.getElementById('eval-quartile-badge').textContent =
    `SCImago: ${scimago.best_quartile || 'Unranked'}${coreLabel} • Score: ${evalData.credibility_points || 0}/100`;

  // 1. Scopus
  document.getElementById('scopus-status-pill').textContent = scopus.is_indexed ? 'INDEXED' : (scopus.discontinued ? 'ENDED' : 'NOT LISTED');
  document.getElementById('scopus-status-pill').className = scopus.is_indexed ? 'status-pill' : 'neutral-pill';
  document.getElementById('scopus-status-text').textContent = scopus.status || 'N/A';
  const evalPctShort = formatPercentile(scopus.percentile, { short: true });
  document.getElementById('scopus-rank-text').textContent = scopus.rank
    ? `#${scopus.rank.toLocaleString()} / ${Number(scopus.total_ranked || 32193).toLocaleString()}${evalPctShort ? ` (${evalPctShort})` : ''}`
    : 'N/A';
  document.getElementById('scopus-citescore-text').textContent = scopus.citescore_official ?? scopus.citations_doc_2years ?? 'N/A';
  document.getElementById('scopus-id-text').textContent = scopus.source_id ? `#${scopus.source_id}` : 'Search by venue';
  document.getElementById('scopus-details-text').textContent = scopus.details || '';
  document.getElementById('scopus-link-btn').href = scopus.verification_link || 'https://www.scopus.com/sources.uri';

  // 2. WoS / CWTS
  document.getElementById('wos-status-pill').textContent = wos.is_indexed ? 'CWTS CORE' : 'OTHER / CHECK';
  document.getElementById('wos-status-pill').className = wos.is_indexed ? 'status-pill' : 'neutral-pill';
  document.getElementById('wos-status-text').textContent = wos.status || 'N/A';
  document.getElementById('wos-if-text').textContent = wos.impact_factor_proxy ?? 'N/A';
  document.getElementById('wos-oa-text').textContent = wos.in_doaj ? 'Yes (DOAJ Verified)' : (wos.is_open_access ? 'Open Access' : 'Subscription / Hybrid');
  document.getElementById('wos-details-text').textContent = wos.details || '';
  document.getElementById('wos-link-btn').href = wos.verification_link || 'https://mjl.clarivate.com/';

  // 3. SCImago
  document.getElementById('scimago-status-pill').textContent = scimago.best_quartile || 'UNRANKED';
  document.getElementById('scimago-status-pill').className = `inline-flex items-center px-2.5 h-6 rounded-full text-[11px] font-medium ${getQuartileBadgeClass(scimago.best_quartile || 'Unranked', null, false)}`;
  document.getElementById('scimago-quartile-text').textContent = scimago.best_quartile || 'Unranked';
  document.getElementById('scimago-hindex-text').textContent = scimago.h_index ?? 'N/A';
  document.getElementById('scimago-sjr-text').textContent = scimago.sjr ?? 'N/A';
  document.getElementById('scimago-details-text').textContent = scimago.details || '';
  document.getElementById('scimago-link-btn').href = scimago.verification_link || 'https://www.scimagojr.com/';

  const compEl = document.getElementById('eval-comparative-text');
  compEl.innerHTML = (evalData.comparative_analysis || '')
    .split('\n\n')
    .map((p) => `<p>${escapeHtml(p).replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')}</p>`)
    .join('');

  document.getElementById('field-title').value = paper.title || '';
  document.getElementById('field-author').value = paper.author || '';
  document.getElementById('field-journal').value = evalData.journal_name || paper.journal || '';
  document.getElementById('field-year').value = paper.year || '';
  document.getElementById('field-doi').value = paper.doi || '';
  document.getElementById('field-relevance').value = paper.relevance || '';
  const tagsEl = document.getElementById('field-tags');
  if (tagsEl) tagsEl.value = paper.tags || '';
  const notesEl = document.getElementById('field-notes');
  if (notesEl) notesEl.value = paper.notes || '';
  document.getElementById('field-methodology').value = paper.methodology || '';
  document.getElementById('field-result').value = paper.result || '';
  document.getElementById('field-limitations').value = paper.limitations || '';
  checkDuplicateInEvaluator(paper);

  const defaultGroupId = paper.group_id !== undefined && paper.group_id !== null
    ? String(paper.group_id)
    : (activeGroupFilter !== 'all' && activeGroupFilter !== 'ungrouped' ? String(activeGroupFilter) : '');
  populateEvaluatorGroupSelect(defaultGroupId);

  renderExtractionProvenance(paper.extraction_details || null);

  reportCard.classList.remove('hidden');
  reportCard.scrollIntoView({ behavior: 'smooth' });
  lucide.createIcons();
}

function renderExtractionProvenance(details) {
  const scopePill = document.getElementById('extraction-scope-pill');
  const methodPill = document.getElementById('extraction-method-pill');
  const box = document.getElementById('extraction-provenance-box');
  const grid = document.getElementById('extraction-slots-grid');
  const limStatusBox = document.getElementById('extraction-limitations-status');
  const evDetails = document.getElementById('extraction-evidence-details');
  const evSummary = document.getElementById('extraction-evidence-summary');
  const evList = document.getElementById('extraction-evidence-list');
  if (!box || !grid) return;

  if (!details) {
    if (scopePill) scopePill.classList.add('hidden');
    if (methodPill) methodPill.classList.add('hidden');
    box.classList.add('hidden');
    grid.innerHTML = '';
    if (limStatusBox) {
      limStatusBox.classList.add('hidden');
      limStatusBox.innerHTML = '';
    }
    if (evList) evList.innerHTML = '';
    return;
  }

  const scopeLabels = {
    full_text: details.page_count ? `Based on full text (${details.page_count} pages)` : 'Based on full text',
    abstract: 'Based on abstract',
    partial_text: details.page_count ? `Based on partial text (${details.page_count} page)` : 'Based on provided excerpt',
    image_ocr: 'Based on screenshot OCR',
    metadata_only: 'Metadata only (no abstract/text)',
  };
  const methodLabels = {
    gemini: 'Gemini · Schema validated',
    heuristic: 'Structured parser · Validated',
    hybrid: 'Hybrid · Validated',
  };

  if (scopePill) {
    const labelText = scopeLabels[details.source_scope] || 'Extracted text';
    scopePill.innerHTML = `<span class="dot"></span><span>${escapeHtml(labelText)}</span>`;
    scopePill.classList.remove('hidden');
  }
  if (methodPill) {
    methodPill.textContent = methodLabels[details.extraction_method] || 'Validated';
    methodPill.classList.remove('hidden');
  }

  const slotDefs = [
    ['study_design', 'Study design'],
    ['dataset_and_source', 'Dataset & data source'],
    ['sample_size', 'Sample size'],
    ['input_features', 'Input features / variables'],
    ['preprocessing', 'Preprocessing'],
    ['algorithms_or_methods', 'Algorithms / methods'],
    ['training_and_validation', 'Training & validation'],
    ['evaluation_metrics', 'Evaluation metrics'],
  ];
  const mDetails = details.methodology_details || {};
  const populatedSlots = slotDefs.filter(([k]) => Boolean(mDetails[k]));

  if (populatedSlots.length) {
    grid.innerHTML = populatedSlots.map(([key, label]) => `
      <div class="rounded-lg bg-[#fcfcfd] border border-[#e8e8ea] px-3 py-2 space-y-0.5">
        <div class="text-[11px] font-medium text-[#5c5c5c]">${escapeHtml(label)}</div>
        <div class="text-[12px] text-[#141314] leading-snug">${escapeHtml(mDetails[key])}</div>
      </div>
    `).join('');
  } else {
    grid.innerHTML = '<div class="md:col-span-2 text-[12px] text-[#5c5c5c]">No explicit structured methodology sub-fields detected in the provided text.</div>';
  }

  const limDetails = details.limitations_details || null;
  if (limStatusBox && limDetails) {
    const statusLabels = {
      author_reported: 'Author-reported limitations verified',
      author_and_inferred: 'Author-reported limitations + AI-inferred observations',
      inferred_only: 'No author-reported limitations · AI-inferred observations only',
      none_reported: 'No explicit limitations reported in the available source',
      source_unavailable: 'Source text unavailable (metadata only)',
    };
    const badgeClass = (limDetails.status === 'author_reported' || limDetails.status === 'author_and_inferred')
      ? 'status-pill !h-[20px] !text-[10.5px]'
      : 'neutral-pill !h-[20px] !text-[10.5px]';
    const blocks = [
      `<div class="flex flex-wrap items-center justify-between gap-2">
        <span class="text-[11px] font-medium text-[#5c5c5c]">Limitations provenance</span>
        <span class="${badgeClass}">${escapeHtml(statusLabels[limDetails.status] || 'Checked')}</span>
      </div>`,
    ];
    if (limDetails.author_reported) {
      blocks.push(`<div class="text-[12px] text-[#141314] leading-snug"><strong class="font-medium">Author-reported:</strong> ${escapeHtml(limDetails.author_reported)}</div>`);
    }
    if (limDetails.inferred_observations) {
      blocks.push(`<div class="text-[12px] text-[#454545] leading-snug"><strong class="font-medium text-[#854d0e]">AI-inferred observations:</strong> ${escapeHtml(limDetails.inferred_observations)}</div>`);
    }
    limStatusBox.innerHTML = blocks.join('');
    limStatusBox.classList.remove('hidden');
  } else if (limStatusBox) {
    limStatusBox.classList.add('hidden');
  }

  const evidence = details.evidence || [];
  if (evDetails && evList && evSummary && evidence.length) {
    evSummary.textContent = `Supporting source passages & references (${evidence.length})`;
    evList.innerHTML = evidence.map((ev) => {
      const refParts = [];
      if (ev.section) refParts.push(ev.section);
      if (ev.page) refParts.push(`p. ${ev.page}`);
      const refText = refParts.join(' · ');
      const sourceTag = ev.source_type === 'inferred'
        ? '<span class="px-2 h-[18px] inline-flex items-center rounded-full text-[10px] font-medium bg-[#fef9ec] text-[#854d0e] border border-[#ead7a3]">AI-inferred</span>'
        : ev.source_type === 'author_reported'
          ? '<span class="status-pill !h-[18px] !px-2 !text-[10px]">Author-reported</span>'
          : '';
      return `
        <div class="rounded-lg bg-[#fcfcfd] border border-[#e8e8ea] px-3 py-2 space-y-1">
          <div class="flex items-center justify-between gap-2 text-[11px]">
            <div class="flex items-center gap-1.5">
              <span class="neutral-pill !h-[18px] !px-2 !text-[10.5px] capitalize">${escapeHtml(ev.field)}</span>
              ${sourceTag}
            </div>
            ${refText ? `<span class="text-[#5c5c5c] tabular-nums">${escapeHtml(refText)}</span>` : ''}
          </div>
          <p class="text-[11.5px] text-[#454545] leading-relaxed">“${escapeHtml(ev.quote)}”</p>
        </div>
      `;
    }).join('');
    evDetails.classList.remove('hidden');
  } else if (evDetails) {
    evDetails.classList.add('hidden');
  }

  box.classList.remove('hidden');
}

function discardPaper() {
  if (confirm('Discard this evaluated paper without saving to the literature review table?')) {
    document.getElementById('evaluation-report-card').classList.add('hidden');
    clearSelectedFile();
    document.getElementById('text-input').value = '';
    document.getElementById('doi-input').value = '';
    currentEvaluatedData = null;
  }
}

async function approveAndAddToTable() {
  if (!currentEvaluatedData) return;

  const evalData = currentEvaluatedData.evaluation || {};
  const scopus = evalData.scopus || {};
  const wos = evalData.web_of_science || {};
  const scimago = evalData.scimago || {};
  const rawGroupId = document.getElementById('field-group-id')?.value || '';

  const evalReportPayload = (currentEvaluatedData.paper && currentEvaluatedData.paper.extraction_details)
    ? { ...evalData, extraction_details: currentEvaluatedData.paper.extraction_details }
    : evalData;

  const payload = {
    title: document.getElementById('field-title').value.trim(),
    author: document.getElementById('field-author').value.trim(),
    journal: document.getElementById('field-journal').value.trim(),
    year: document.getElementById('field-year').value.trim(),
    doi: document.getElementById('field-doi').value.trim(),
    group_id: rawGroupId ? Number(rawGroupId) : null,
    tags: document.getElementById('field-tags')?.value.trim() || '',
    notes: document.getElementById('field-notes')?.value.trim() || '',
    methodology: document.getElementById('field-methodology').value.trim(),
    result: document.getElementById('field-result').value.trim(),
    limitations: document.getElementById('field-limitations').value.trim(),
    relevance: document.getElementById('field-relevance').value.trim(),
    scopus_status: scopus.status || 'Unknown',
    scopus_citescore: scopus.citescore_approx || null,
    wos_status: wos.status || 'Unknown',
    wos_impact_factor: wos.impact_factor_proxy || null,
    scimago_quartile: scimago.best_quartile || 'Unknown',
    scimago_h_index: scimago.h_index || null,
    credibility_score: evalData.credibility_score || 'Unverified',
    evaluation_report: evalReportPayload,
  };

  if (!authState.token) {
    pendingAuthCallback = () => approveAndAddToTable();
    openAuthModal('login', 'Sign in to save this paper to your Literature Review table.');
    return;
  }

  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    setSyncStatus('offline');
    alert('You appear to be offline. Reconnect before saving to your Literature Review table.');
    return;
  }

  setSyncStatus('syncing');
  try {
    const resp = await authFetch('/api/papers', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const res = await resp.json();
    if (resp.status === 401) {
      pendingAuthCallback = () => approveAndAddToTable();
      openAuthModal('login', res.detail || 'Session expired. Sign in to save this paper.');
      return;
    }
    if (!resp.ok || !res.success) {
      throw new Error(res.detail || 'Failed to save paper');
    }
    if (res.success) {
      setSyncStatus('synced', { timestamp: new Date() });
      alert('Paper successfully approved and added to your literature review table!');
      document.getElementById('evaluation-report-card').classList.add('hidden');
      clearSelectedFile();
      document.getElementById('text-input').value = '';
      document.getElementById('doi-input').value = '';
      currentEvaluatedData = null;
      if (rawGroupId && activeGroupFilter !== 'all' && String(activeGroupFilter) !== String(rawGroupId)) {
        activeGroupFilter = String(rawGroupId);
      }
      await Promise.all([loadGroups(), loadWorkspacePlan()]);
    const drawer = document.getElementById('project-cards-drawer');
    if (drawer && !drawer.classList.contains('hidden')) loadProjectsView();
    const dash = document.getElementById('tab-dashboard');
    if (dash && !dash.classList.contains('hidden')) loadDashboard();
      switchTab('table');
    }
  } catch (err) {
    setSyncStatus('failed', { error: err.message });
    alert(`Failed to add paper: ${err.message}`);
  }
}

// =========================================================================
// TAB 4: LITERATURE REVIEW TABLE & RESEARCH TOPIC GROUPS
// =========================================================================

function buildGroupOptionsHtml(selectedGroupId) {
  const selectedStr = selectedGroupId !== null && selectedGroupId !== undefined && selectedGroupId !== '' ? String(selectedGroupId) : '';
  const opts = [`<option value=""${selectedStr === '' ? ' selected' : ''}>Ungrouped</option>`];
  groupsCache.forEach((g) => {
    const gid = String(g.id);
    opts.push(`<option value="${gid}"${selectedStr === gid ? ' selected' : ''}>${escapeHtml(g.name)}</option>`);
  });
  return opts.join('');
}

function populateEvaluatorGroupSelect(selectedGroupId = '') {
  const sel = document.getElementById('field-group-id');
  if (!sel) return;
  const targetVal = selectedGroupId !== undefined && selectedGroupId !== null ? String(selectedGroupId) : sel.value;
  sel.innerHTML = buildGroupOptionsHtml(targetVal);
}

async function loadGroups() {
  if (!authState.token) {
    groupsCache = [];
    groupCounts = { total_count: 0, ungrouped_count: 0 };
    renderGroupsBar();
    populateEvaluatorGroupSelect('');
    return;
  }
  try {
    const resp = await authFetch('/api/groups');
    if (!resp.ok) return;
    const data = await resp.json();
    groupsCache = data.groups || [];
    groupCounts = {
      total_count: Number(data.total_count ?? 0),
      ungrouped_count: Number(data.ungrouped_count ?? 0),
    };
    if (
      activeGroupFilter !== 'all' &&
      activeGroupFilter !== 'ungrouped' &&
      !groupsCache.some((g) => String(g.id) === String(activeGroupFilter))
    ) {
      activeGroupFilter = 'all';
    }
    renderGroupsBar();
    populateEvaluatorGroupSelect();
  } catch (err) {
    console.error('Error loading groups:', err);
  }
}

function renderGroupsBar() {
  const section = document.getElementById('review-groups-section');
  const bar = document.getElementById('review-groups-bar');
  const descEl = document.getElementById('active-group-description');
  const editBtn = document.getElementById('edit-active-group-btn');
  const archiveBtn = document.getElementById('archive-active-group-btn');
  const delBtn = document.getElementById('delete-active-group-btn');
  if (!section || !bar) return;

  const signedIn = Boolean(authState.token);
  section.classList.toggle('hidden', !signedIn);
  if (!signedIn) return;

  const activeGroup = groupsCache.find((g) => String(g.id) === String(activeGroupFilter));
  const actionsRow = document.getElementById('active-group-actions-row');
  if (descEl) {
    descEl.textContent = activeGroup
      ? (activeGroup.description ? `${activeGroup.name} · ${activeGroup.description}` : `Active project: ${activeGroup.name}`)
      : (activeGroupFilter === 'ungrouped' ? 'Viewing papers not yet assigned to a topic project' : '');
  }
  if (actionsRow) {
    actionsRow.classList.toggle('hidden', !activeGroup && activeGroupFilter !== 'ungrouped');
  }
  if (editBtn) editBtn.classList.toggle('hidden', !activeGroup);
  if (archiveBtn) archiveBtn.classList.toggle('hidden', !activeGroup);
  if (delBtn) delBtn.classList.toggle('hidden', !activeGroup);

  const pills = [
    `<button type="button" onclick="selectGroupFilter('all')" class="group-pill ${activeGroupFilter === 'all' ? 'active' : ''}">
      <span>All papers</span>
      <span class="group-pill-count">${groupCounts.total_count.toLocaleString()}</span>
    </button>`,
  ];

  groupsCache.forEach((g) => {
    const isActive = String(activeGroupFilter) === String(g.id);
    pills.push(
      `<button type="button" onclick="selectGroupFilter('${g.id}')" class="group-pill ${isActive ? 'active' : ''}" title="${escapeAttr(g.description || g.name)}">
        <span>${escapeHtml(g.name)}</span>
        <span class="group-pill-count">${Number(g.paper_count || 0).toLocaleString()}</span>
      </button>`
    );
  });

  if (groupCounts.ungrouped_count > 0 || activeGroupFilter === 'ungrouped') {
    pills.push(
      `<button type="button" onclick="selectGroupFilter('ungrouped')" class="group-pill ${activeGroupFilter === 'ungrouped' ? 'active' : ''}">
        <span>Ungrouped</span>
        <span class="group-pill-count">${groupCounts.ungrouped_count.toLocaleString()}</span>
      </button>`
    );
  }

  bar.innerHTML = pills.join('');
}

function selectGroupFilter(filterVal) {
  activeGroupFilter = String(filterVal || 'all');
  renderGroupsBar();
  const searchVal = document.getElementById('table-search-input')?.value.trim() || '';
  loadPapers(searchVal);
}

function openGroupModal(groupId = null, afterSaveTarget = null) {
  if (!authState.token) {
    pendingAuthCallback = () => openGroupModal(groupId, afterSaveTarget);
    openAuthModal('login', 'Sign in to create and organize research topic groups.');
    return;
  }
  groupModalTargetId = groupId ? Number(groupId) : null;
  groupModalAfterSaveTarget = afterSaveTarget;
  const existing = groupModalTargetId ? groupsCache.find((g) => g.id === groupModalTargetId) : null;

  document.getElementById('group-modal-title').textContent = existing ? 'Rename research topic group' : 'New research topic group';
  document.getElementById('group-submit-btn').textContent = existing ? 'Save changes' : 'Create group';
  document.getElementById('group-name-input').value = existing ? existing.name : '';
  document.getElementById('group-desc-input').value = existing ? (existing.description || '') : '';
  const errEl = document.getElementById('group-error-msg');
  if (errEl) {
    errEl.classList.add('hidden');
    errEl.textContent = '';
  }
  document.getElementById('group-modal').classList.remove('hidden');
  setTimeout(() => {
    document.getElementById('group-name-input')?.focus();
  }, 40);
  lucide.createIcons();
}

function closeGroupModal() {
  const modal = document.getElementById('group-modal');
  if (modal) modal.classList.add('hidden');
  groupModalTargetId = null;
  groupModalAfterSaveTarget = null;
}

async function submitGroupForm(e) {
  e.preventDefault();
  if (!authState.token) {
    openAuthModal('login', 'Sign in to save research topic groups.');
    return;
  }
  const name = document.getElementById('group-name-input').value.trim();
  const description = document.getElementById('group-desc-input').value.trim();
  const errEl = document.getElementById('group-error-msg');
  const submitBtn = document.getElementById('group-submit-btn');

  errEl.classList.add('hidden');
  submitBtn.disabled = true;

  const isEdit = Boolean(groupModalTargetId);
  const url = isEdit ? `/api/groups/${groupModalTargetId}` : '/api/groups';
  const method = isEdit ? 'PUT' : 'POST';

  try {
    const resp = await authFetch(url, {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name, description }),
    });
    const data = await resp.json();
    if (resp.status === 401) {
      closeGroupModal();
      openAuthModal('login', data.detail || 'Session expired. Sign in to continue.');
      return;
    }
    if (!resp.ok || !data.success) {
      throw new Error(data.detail || 'Could not save group');
    }
    const savedGroup = data.group;
    const afterTarget = groupModalAfterSaveTarget;
    closeGroupModal();
    await Promise.all([loadGroups(), loadWorkspacePlan()]);
    const drawer = document.getElementById('project-cards-drawer');
    if (drawer && !drawer.classList.contains('hidden')) loadProjectsView();
    const dash = document.getElementById('tab-dashboard');
    if (dash && !dash.classList.contains('hidden')) loadDashboard();
    if (afterTarget === 'evaluator' && savedGroup) {
      populateEvaluatorGroupSelect(String(savedGroup.id));
    } else if (!isEdit && savedGroup && !document.getElementById('tab-table').classList.contains('hidden')) {
      activeGroupFilter = String(savedGroup.id);
      renderGroupsBar();
      loadPapers(document.getElementById('table-search-input')?.value.trim() || '');
    } else {
      loadPapers(document.getElementById('table-search-input')?.value.trim() || '');
    }
  } catch (err) {
    errEl.textContent = err.message;
    errEl.classList.remove('hidden');
  } finally {
    submitBtn.disabled = false;
  }
}

function editActiveGroup() {
  if (activeGroupFilter === 'all' || activeGroupFilter === 'ungrouped') return;
  openGroupModal(Number(activeGroupFilter));
}

async function deleteActiveGroup() {
  const activeGroup = groupsCache.find((g) => String(g.id) === String(activeGroupFilter));
  if (!activeGroup) return;
  if (!confirm(`Delete the "${activeGroup.name}" group? Any papers inside it will remain in your review table under Ungrouped.`)) {
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    setSyncStatus('offline');
    alert('You appear to be offline. Reconnect before deleting this group.');
    return;
  }
  setSyncStatus('syncing');
  try {
    const resp = await authFetch(`/api/groups/${activeGroup.id}`, { method: 'DELETE' });
    const data = await resp.json();
    if (resp.status === 401) {
      openAuthModal('login', data.detail || 'Session expired. Please sign in.');
      return;
    }
    if (!resp.ok || !data.success) {
      throw new Error(data.detail || 'Failed to delete group');
    }
    setSyncStatus('synced', { timestamp: new Date() });
    activeGroupFilter = 'all';
    await loadGroups();
    await loadPapers(document.getElementById('table-search-input')?.value.trim() || '');
  } catch (err) {
    setSyncStatus('failed', { error: err.message });
    alert(`Failed to delete group: ${err.message}`);
  }
}

async function assignPaperGroup(paperId, rawGroupId) {
  if (!authState.token) {
    openAuthModal('login', 'Sign in to organize papers into groups.');
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    setSyncStatus('offline');
    alert('You appear to be offline. Reconnect before moving papers.');
    loadPapers(document.getElementById('table-search-input')?.value.trim() || '');
    return;
  }
  const groupId = rawGroupId ? Number(rawGroupId) : null;
  setSyncStatus('syncing');
  try {
    const resp = await authFetch(`/api/papers/${paperId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group_id: groupId }),
    });
    const data = await resp.json();
    if (resp.status === 401) {
      openAuthModal('login', data.detail || 'Session expired. Please sign in.');
      return;
    }
    if (!resp.ok || !data.success) {
      throw new Error(data.detail || 'Failed to update paper group');
    }
    setSyncStatus('synced', { timestamp: new Date() });
    await loadGroups();
    await loadPapers(document.getElementById('table-search-input')?.value.trim() || '');
  } catch (err) {
    setSyncStatus('failed', { error: err.message });
    alert(`Could not move paper: ${err.message}`);
    renderLiteratureTable(papersCache);
  }
}

async function loadPapers(search = '') {
  if (!authState.token) {
    papersCache = [];
    setSyncStatus('unauthenticated', { timestamp: null, error: '' });
    renderLiteratureTable([]);
    return;
  }
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    setSyncStatus('offline');
    renderLiteratureTable(papersCache);
    return;
  }
  setSyncStatus('syncing');
  try {
    const params = new URLSearchParams();
    if (search) params.set('search', search);
    if (activeGroupFilter === 'ungrouped') {
      params.set('ungrouped', 'true');
    } else if (activeGroupFilter !== 'all') {
      params.set('group_id', activeGroupFilter);
    }
    const qs = params.toString();
    const url = qs ? `/api/papers?${qs}` : '/api/papers';
    const resp = await authFetch(url);
    if (resp.status === 401) {
      papersCache = [];
      renderLiteratureTable([]);
      return;
    }
    if (!resp.ok) {
      setSyncStatus('failed', { error: `HTTP ${resp.status}` });
      renderLiteratureTable(papersCache);
      return;
    }
    const data = await resp.json();
    papersCache = data.papers || [];
    const availableIds = new Set(papersCache.map((p) => Number(p.id)));
    Array.from(selectedCompareIds).forEach((id) => {
      if (!availableIds.has(Number(id))) selectedCompareIds.delete(id);
    });
    updateCompareButton();
    setSyncStatus('synced', { timestamp: new Date() });
    renderLiteratureTable(papersCache);
  } catch (e) {
    setSyncStatus(
      typeof navigator !== 'undefined' && navigator.onLine === false ? 'offline' : 'failed',
      { error: e.message || 'Network error' }
    );
    renderLiteratureTable(papersCache);
    console.error('Error loading papers:', e);
  }
}

function renderLiteratureTable(papers) {
  const tbody = document.getElementById('literature-table-body');
  const countBadge = document.getElementById('nav-count-badge');
  const rowCount = document.getElementById('table-row-count');
  const kSaved = document.getElementById('kpi-saved-papers');
  const homeSaved = document.getElementById('home-saved-papers');

  const totalCount = authState.token ? Math.max(groupCounts.total_count || 0, activeGroupFilter === 'all' ? papers.length : 0) : 0;
  countBadge.textContent = totalCount;
  if (kSaved) kSaved.textContent = totalCount.toLocaleString();

  const activeGroup = groupsCache.find((g) => String(g.id) === String(activeGroupFilter));
  if (activeGroup) {
    rowCount.textContent = `${papers.length} paper${papers.length === 1 ? '' : 's'} in "${activeGroup.name}"`;
  } else if (activeGroupFilter === 'ungrouped') {
    rowCount.textContent = `${papers.length} ungrouped paper${papers.length === 1 ? '' : 's'}`;
  } else {
    rowCount.textContent = `${papers.length} paper${papers.length === 1 ? '' : 's'}`;
  }
  renderSyncStatus();

  if (homeSaved && (activeGroupFilter === 'all' || !authState.token)) {
    if (!authState.token) {
      homeSaved.innerHTML = `
        <div class="framed-panel flex-1 flex flex-col items-center justify-center text-center py-10 px-5 space-y-2.5">
          <p class="text-[13.5px] font-medium text-[#141314]">Sign in to sync your review matrix</p>
          <p class="text-[12.5px] text-[#5c5c5c]">Your saved papers and exports are kept private to your account.</p>
          <button type="button" onclick="openAuthModal('login')" class="btn-pill-primary h-8 px-4 text-xs mt-1">Sign in / Create account</button>
        </div>
      `;
    } else if (!papers.length) {
      homeSaved.innerHTML = `
        <div class="framed-panel flex-1 flex flex-col items-center justify-center text-center py-10 px-5 space-y-2.5">
          <p class="text-[13.5px] font-medium text-[#141314]">No saved papers yet</p>
          <p class="text-[12.5px] text-[#5c5c5c]">Search above or evaluate a PDF, screenshot, or DOI to start building your review matrix.</p>
          <button type="button" onclick="switchTab('evaluator')" class="btn-pill-secondary h-8 px-4 text-xs mt-1">Evaluate input</button>
        </div>
      `;
    } else {
      homeSaved.innerHTML = `
        <div class="framed-panel divide-y divide-[#ececef] flex-1">
          ${papers.slice(0, 5).map((p) => {
            const q = p.scimago_quartile || '—';
            const qCls = getQuartileBadgeClass(q, null, false);
            return `
              <div onclick="viewPaperDetails(${p.id})" class="hover:bg-[#fafafb] p-3.5 cursor-pointer transition space-y-1.5">
                <div class="text-[13px] font-medium text-[#141314] leading-snug line-clamp-2">${escapeHtml(p.title)}</div>
                <div class="flex items-center justify-between gap-2 text-[11.5px] text-[#5c5c5c]">
                  <span class="truncate">${escapeHtml(p.journal || 'Unknown venue')}${p.year ? ` · ${escapeHtml(p.year)}` : ''}</span>
                  <div class="flex items-center gap-1.5 shrink-0">
                    ${p.group_name ? `<span class="neutral-pill !h-[20px] !px-2 !text-[10.5px] max-w-[110px] truncate">${escapeHtml(p.group_name)}</span>` : ''}
                    <span class="inline-flex items-center whitespace-nowrap px-2 py-0.5 rounded-full text-[10.5px] font-medium ${qCls}">${escapeHtml(q)}</span>
                  </div>
                </div>
              </div>
            `;
          }).join('')}
        </div>
      `;
    }
  }

  if (!authState.token) {
    updateCompareButton();
    tbody.innerHTML = `
      <tr>
        <td colspan="13" class="text-center py-14 text-[#5c5c5c] text-sm space-y-3">
          <p class="font-medium text-[#141314]">Sign in to view and manage your Literature Review table</p>
          <div>
            <button type="button" onclick="openAuthModal('login')" class="btn-pill-primary !h-9 !px-5 !text-xs">Sign in / Create account</button>
          </div>
        </td>
      </tr>
    `;
    lucide.createIcons();
    return;
  }

  if (papers.length === 0) {
    updateCompareButton();
    const emptyTitle = activeGroup
      ? `No papers in "${escapeHtml(activeGroup.name)}" yet`
      : activeGroupFilter === 'ungrouped'
        ? 'No ungrouped papers'
        : 'No papers in the literature review table yet';
    tbody.innerHTML = `
      <tr>
        <td colspan="13" class="text-center py-14 text-[#5c5c5c] text-sm">
          <p class="font-medium text-[#141314]">${emptyTitle}</p>
          <button type="button" onclick="switchTab('discover')" class="text-xs text-[#1e40af] hover:underline mt-2">Search and add research papers →</button>
        </td>
      </tr>
    `;
    lucide.createIcons();
    return;
  }

  const selectAllEl = document.getElementById('compare-select-all');
  if (selectAllEl) {
    selectAllEl.checked = papers.length > 0 && papers.every((p) => selectedCompareIds.has(Number(p.id)));
  }

  tbody.innerHTML = papers.map((p, index) => {
    const quartile = p.scimago_quartile || '—';
    const qColor = getQuartileBadgeClass(quartile, null, false);
    const isChecked = selectedCompareIds.has(Number(p.id));
    return `
      <tr class="hover:bg-[#fafafb] transition align-top">
        <td class="py-3.5 px-2.5 text-center">
          <input type="checkbox" ${isChecked ? 'checked' : ''} onchange="toggleCompareSelection(${p.id}, this.checked)" aria-label="Select ${escapeAttr(p.title)} to compare">
        </td>
        <td class="py-3.5 px-3 text-center text-[#5c5c5c]">${index + 1}</td>
        <td class="py-3.5 px-3 max-w-[230px]">
          <div class="font-medium text-[#141314] line-clamp-2 leading-snug" title="${escapeHtml(p.title)}">${escapeHtml(p.title)}</div>
          <div class="flex items-center gap-1.5 mt-1.5">
            <span class="inline-flex items-center whitespace-nowrap px-2 py-0.5 rounded-full text-[10.5px] font-medium ${qColor}">${escapeHtml(quartile)}</span>
            <span class="text-[11px] text-[#5c5c5c] truncate max-w-[130px]">${escapeHtml(p.credibility_score || '')}</span>
          </div>
        </td>
        <td class="py-3.5 px-3">
          <select class="group-inline-select" onchange="assignPaperGroup(${p.id}, this.value)" aria-label="Topic group for ${escapeAttr(p.title)}">
            ${buildGroupOptionsHtml(p.group_id)}
          </select>
        </td>
        <td class="py-3.5 px-3 text-[#454545] max-w-[140px]"><div class="line-clamp-2" title="${escapeHtml(p.author)}">${escapeHtml(p.author)}</div></td>
        <td class="py-3.5 px-3 max-w-[155px]"><div class="line-clamp-2 font-medium text-[#141314]" title="${escapeHtml(p.journal)}">${escapeHtml(p.journal)}</div></td>
        <td class="py-3.5 px-3 text-center text-[#454545] whitespace-nowrap">${escapeHtml(p.year || '')}</td>
        <td class="py-3.5 px-3 text-[11.5px] text-[#1e40af] max-w-[130px] truncate">
          ${p.doi ? `<a href="https://doi.org/${encodeURIComponent(p.doi)}" target="_blank" class="hover:underline truncate block" title="${escapeHtml(p.doi)}">${escapeHtml(p.doi)}</a>` : '<span class="text-[#8e8e96]">—</span>'}
        </td>
        <td class="py-3.5 px-3 text-[#454545] max-w-[200px]"><div class="line-clamp-3 text-[12px] leading-relaxed">${escapeHtml(p.methodology || '—')}</div></td>
        <td class="py-3.5 px-3 text-[#454545] max-w-[200px]"><div class="line-clamp-3 text-[12px] leading-relaxed">${escapeHtml(p.result || '—')}</div></td>
        <td class="py-3.5 px-3 text-[#454545] max-w-[180px]"><div class="line-clamp-3 text-[12px] leading-relaxed">${escapeHtml(p.limitations || '—')}</div></td>
        <td class="py-3.5 px-3 text-[#454545] max-w-[175px]"><div class="line-clamp-3 text-[12px] leading-relaxed">${escapeHtml(p.relevance || '—')}</div></td>
        <td class="py-3.5 px-3 text-right whitespace-nowrap matrix-sticky-col">
          <div class="inline-flex items-center gap-1">
            <button onclick="viewPaperDetails(${p.id})" title="View Full Report" class="w-7 h-7 rounded-full border border-[#e0e0e4] bg-[#fcfcfd] hover:bg-[#f4f3f4] inline-flex items-center justify-center text-[#454545] hover:text-[#141314] transition"><i data-lucide="eye" class="w-3.5 h-3.5"></i></button>
            <button onclick="deletePaperRow(${p.id})" title="Delete Row" class="w-7 h-7 rounded-full border border-[#e0e0e4] bg-[#fcfcfd] hover:bg-[#fef2f2] hover:border-[#f3c8c8] inline-flex items-center justify-center text-[#5c5c5c] hover:text-[#991b1b] transition"><i data-lucide="trash-2" class="w-3.5 h-3.5"></i></button>
          </div>
        </td>
      </tr>
    `;
  }).join('');

  lucide.createIcons();
}

function filterTable() {
  const query = (document.getElementById('table-search-input')?.value || '').toLowerCase().trim();
  const qFilter = document.getElementById('table-quartile-filter')?.value || 'all';
  const sortMode = document.getElementById('table-sort-select')?.value || 'newest';
  const qTokens = query ? query.split(/\s+/).filter(Boolean) : [];

  let list = papersCache.filter((p) => {
    if (qFilter && qFilter !== 'all' && (p.scimago_quartile || '') !== qFilter) {
      return false;
    }
    if (!qTokens.length) return true;
    const hay = [
      p.title,
      p.author,
      p.journal,
      p.group_name,
      p.tags,
      p.notes,
      p.methodology,
      p.result,
      p.relevance,
    ].map((v) => (v || '').toLowerCase()).join(' ');
    return qTokens.every((tok) => hay.includes(tok));
  });

  if (sortMode === 'year_desc') {
    list = [...list].sort((a, b) => Number(String(b.year || '0').slice(0, 4)) - Number(String(a.year || '0').slice(0, 4)));
  } else if (sortMode === 'title') {
    list = [...list].sort((a, b) => (a.title || '').localeCompare(b.title || ''));
  }
  renderLiteratureTable(list);
}

function viewPaperDetails(paperId) {
  const paper = papersCache.find((p) => p.id === paperId);
  if (!paper) return;

  document.getElementById('modal-title').textContent = paper.title || 'Paper Details';
  document.getElementById('modal-content').innerHTML = `
    <div class="space-y-5 text-[13px]">
      <div class="bg-[#f4f3f4] rounded-2xl p-4 sm:p-5 grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-2.5">
        <div><span class="text-[#5c5c5c]">Authors</span><div class="text-[#141314] font-medium mt-0.5">${escapeHtml(paper.author || 'Unknown')}</div></div>
        <div><span class="text-[#5c5c5c]">Journal</span><div class="text-[#141314] font-medium mt-0.5">${escapeHtml(paper.journal || 'Unknown')}</div></div>
        <div><span class="text-[#5c5c5c]">Year</span><div class="text-[#141314] mt-0.5 tabular-nums">${escapeHtml(paper.year || '—')}</div></div>
        <div><span class="text-[#5c5c5c]">DOI</span><div class="mt-0.5 tabular-nums">${paper.doi ? `<a href="https://doi.org/${encodeURIComponent(paper.doi)}" target="_blank" rel="noopener noreferrer" class="text-[#1e40af] hover:underline">${escapeHtml(paper.doi)}</a>` : '<span class="text-[#5c5c5c]">N/A</span>'}</div></div>
        <div class="sm:col-span-2 flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-[#e8e8ea]">
          <span class="text-[#5c5c5c]">Research topic group</span>
          <select class="group-inline-select" onchange="assignPaperGroup(${paper.id}, this.value)" aria-label="Change research topic group">
            ${buildGroupOptionsHtml(paper.group_id)}
          </select>
        </div>
      </div>

      <div class="grid grid-cols-1 md:grid-cols-3 gap-3.5 tabular-nums">
        <div class="framed-panel p-4 space-y-1">
          <div class="font-display text-[13.5px] font-medium text-[#141314]">Scopus Indexing</div>
          <div class="text-[12.5px] text-[#454545]">${escapeHtml(paper.scopus_status || 'Unknown')}</div>
          <div class="text-[12px] text-[#5c5c5c]">CiteScore / Density: ${paper.scopus_citescore ?? '—'}</div>
        </div>
        <div class="framed-panel p-4 space-y-1">
          <div class="font-display text-[13.5px] font-medium text-[#141314]">WoS / CWTS</div>
          <div class="text-[12.5px] text-[#454545]">${escapeHtml(paper.wos_status || 'Unknown')}</div>
          <div class="text-[12px] text-[#5c5c5c]">2-Yr Cit/Doc: ${paper.wos_impact_factor ?? '—'}</div>
        </div>
        <div class="framed-panel p-4 space-y-1">
          <div class="font-display text-[13.5px] font-medium text-[#141314]">SCImago (SJR)</div>
          <div class="text-[12.5px] text-[#454545]">Quartile: <span class="font-medium text-[#1e40af]">${escapeHtml(paper.scimago_quartile || '—')}</span></div>
          <div class="text-[12px] text-[#5c5c5c]">H-Index: ${paper.scimago_h_index ?? '—'}</div>
        </div>
      </div>

      <div class="framed-panel divide-y divide-[#ececef]">
        <div class="p-4 space-y-1">
          <div class="text-[12px] font-medium text-[#5c5c5c]">Methodology</div>
          <p class="text-[13.5px] text-[#141314] leading-relaxed">${escapeHtml(paper.methodology || '—')}</p>
        </div>
        <div class="p-4 space-y-1">
          <div class="text-[12px] font-medium text-[#5c5c5c]">Result</div>
          <p class="text-[13.5px] text-[#141314] leading-relaxed">${escapeHtml(paper.result || '—')}</p>
        </div>
        <div class="p-4 space-y-1">
          <div class="text-[12px] font-medium text-[#5c5c5c]">Limitations</div>
          <p class="text-[13.5px] text-[#141314] leading-relaxed">${escapeHtml(paper.limitations || '—')}</p>
        </div>
        <div class="p-4 space-y-1">
          <div class="text-[12px] font-medium text-[#5c5c5c]">Relevance</div>
          <p class="text-[13.5px] text-[#141314] leading-relaxed">${escapeHtml(paper.relevance || '—')}</p>
        </div>
        <div class="p-4 space-y-2.5 bg-[#fafafb]">
          <div class="text-[12px] font-medium text-[#5c5c5c]">Tags &amp; Private Research Notes</div>
          <div class="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
            <input type="text" id="modal-paper-tags" value="${escapeAttr(paper.tags || '')}" placeholder="Tags (comma-separated)" class="rounded-lg px-3 py-2 text-xs">
            <input type="text" id="modal-paper-notes" value="${escapeAttr(paper.notes || '')}" placeholder="Personal annotations..." class="rounded-lg px-3 py-2 text-xs">
          </div>
          <div class="flex justify-end">
            <button type="button" onclick="savePaperAnnotations(${paper.id})" class="btn-pill-secondary !h-7 !px-3 !text-[11.5px]">Save notes &amp; tags</button>
          </div>
        </div>
      </div>
    </div>
  `;
  document.getElementById('details-modal').classList.remove('hidden');
  lucide.createIcons();
}

function closeModal() {
  document.getElementById('details-modal').classList.add('hidden');
}

async function deletePaperRow(paperId) {
  if (!authState.token) {
    openAuthModal('login', 'Sign in to view and manage your Literature Review.');
    return;
  }
  if (!confirm('Are you sure you want to remove this paper from the literature review table?')) return;
  if (typeof navigator !== 'undefined' && navigator.onLine === false) {
    setSyncStatus('offline');
    alert('You appear to be offline. Reconnect before removing papers.');
    return;
  }
  setSyncStatus('syncing');
  try {
    const resp = await authFetch(`/api/papers/${paperId}`, { method: 'DELETE' });
    const res = await resp.json();
    if (resp.status === 401) {
      openAuthModal('login', res.detail || 'Session expired. Please sign in.');
      return;
    }
    if (!resp.ok || !res.success) {
      throw new Error(res.detail || 'Failed to delete paper');
    }
    selectedCompareIds.delete(Number(paperId));
    updateCompareButton();
    setSyncStatus('synced', { timestamp: new Date() });
    await Promise.all([
      loadGroups(),
      loadPapers(document.getElementById('table-search-input')?.value.trim() || ''),
      loadWorkspacePlan(),
    ]);
  } catch (err) {
    setSyncStatus('failed', { error: err.message });
    alert(`Failed to delete: ${err.message}`);
  }
}

async function exportData(fmt) {
  if (!authState.token) {
    pendingAuthCallback = () => exportData(fmt);
    openAuthModal('login', 'Sign in to export your Literature Review.');
    return;
  }
  const exportParams = new URLSearchParams();
  if (activeGroupFilter === 'ungrouped') {
    exportParams.set('ungrouped', 'true');
  } else if (activeGroupFilter !== 'all') {
    exportParams.set('group_id', activeGroupFilter);
  }
  if (fmt === 'markdown') {
    try {
      const qs = exportParams.toString();
      const r = await authFetch(qs ? `/api/export/markdown?${qs}` : '/api/export/markdown');
      if (r.status === 401) {
        openAuthModal('login', 'Session expired. Please sign in.');
        return;
      }
      const text = await r.text();
      await navigator.clipboard.writeText(text);
      alert('Literature Review table copied to clipboard in Markdown format!');
    } catch (err) {
      alert('Failed to export markdown: ' + err);
    }
    return;
  }
  try {
    const resp = await authFetch('/api/auth/download-token', { method: 'POST' });
    const data = await resp.json();
    if (resp.status === 401 || !data.download_token) {
      openAuthModal('login', data.detail || 'Session expired. Please sign in.');
      return;
    }
    exportParams.set('dt', data.download_token);
    window.location.href = `/api/export/${fmt}?${exportParams.toString()}`;
  } catch (err) {
    alert('Failed to export file: ' + err.message);
  }
}

async function loadSettings() {
  if (!authState.token) return;
  try {
    const resp = await authFetch('/api/settings');
    if (!resp.ok) return;
    const data = await resp.json();
    document.getElementById('gemini-status-label').textContent = data.gemini_api_key_status;
    document.getElementById('elsevier-status-label').textContent = data.elsevier_api_key_status;
    document.getElementById('openalex-status-label').textContent = data.openalex_api_key_status;
  } catch (err) {
    console.error('Settings load error:', err);
  }
}

async function saveSettings() {
  if (!authState.token) {
    pendingAuthCallback = () => saveSettings();
    openAuthModal('login', 'Sign in to manage your API keys and export settings.');
    return;
  }
  const geminiKey = document.getElementById('settings-gemini-key').value;
  const elsevierKey = document.getElementById('settings-elsevier-key').value;
  const openalexKey = document.getElementById('settings-openalex-key').value;

  const payload = {};
  if (geminiKey) payload.gemini_api_key = geminiKey;
  if (elsevierKey) payload.elsevier_api_key = elsevierKey;
  if (openalexKey) payload.openalex_api_key = openalexKey;

  try {
    const resp = await authFetch('/api/settings', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const res = await resp.json();
    if (resp.status === 401) {
      openAuthModal('login', res.detail || 'Session expired. Please sign in.');
      return;
    }
    if (res.success) {
      alert('Settings saved successfully!');
      loadSettings();
      document.getElementById('settings-gemini-key').value = '';
      document.getElementById('settings-elsevier-key').value = '';
      document.getElementById('settings-openalex-key').value = '';
    }
  } catch (err) {
    alert(`Failed to save settings: ${err.message}`);
  }
}

function openManualAddModal() {
  currentEvaluatedData = {
    paper: {
      title: 'New Research Paper',
      author: '',
      journal: '',
      year: new Date().getFullYear().toString(),
      doi: '',
      methodology: '',
      result: '',
      limitations: '',
      relevance: '',
      extraction_details: null,
    },
    evaluation: {
      scopus: { status: 'Manually Added', is_indexed: false, citescore_approx: null },
      web_of_science: { status: 'Manually Added', is_indexed: false, impact_factor_proxy: null },
      scimago: { status: 'Manual Entry', best_quartile: 'Custom', h_index: null },
      credibility_score: 'Manual Entry',
      credibility_badge: 'primary',
      comparative_analysis: 'Manually inputted paper entry without automated API evaluation.',
    },
  };
  renderEvaluationReport(currentEvaluatedData);
  switchTab('evaluator');
}

// =========================================================================
// WORKSPACE PLAN, SUBSCRIPTIONS, PROJECTS, GAP ANALYSIS & DIRECTORY DEEP LINKS
// =========================================================================

async function checkDuplicateInEvaluator(paper) {
  const banner = document.getElementById('eval-duplicate-banner');
  if (!banner) return;
  if (!authState.token || !paper || (!paper.doi && !paper.title)) {
    banner.classList.add('hidden');
    return;
  }
  try {
    const resp = await authFetch('/api/papers/check-duplicate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ doi: paper.doi || '', title: paper.title || '', year: paper.year || '' }),
    });
    if (!resp.ok) {
      banner.classList.add('hidden');
      return;
    }
    const data = await resp.json();
    if (data.is_duplicate && data.duplicates && data.duplicates.length) {
      const existing = data.duplicates[0];
      banner.innerHTML = `<strong>Duplicate notice:</strong> Already saved in <em>${escapeHtml(existing.group_name || 'Ungrouped')}</em> as “${escapeHtml(existing.title)}”.`;
      banner.classList.remove('hidden');
    } else {
      banner.classList.add('hidden');
    }
  } catch (_) {
    banner.classList.add('hidden');
  }
}

async function savePaperAnnotations(paperId) {
  if (!authState.token) return;
  const tags = document.getElementById('modal-paper-tags')?.value.trim() || '';
  const notes = document.getElementById('modal-paper-notes')?.value.trim() || '';
  try {
    const resp = await authFetch(`/api/papers/${paperId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tags, notes }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) throw new Error(data.detail || 'Could not update notes');
    await loadPapers(document.getElementById('table-search-input')?.value.trim() || '');
    alert('Notes & tags saved.');
  } catch (err) {
    alert(`Failed to save notes: ${err.message}`);
  }
}

async function loadWorkspacePlan() {
  if (!authState.token) {
    workspacePlanState = null;
    renderWorkspacePlan();
    return;
  }
  try {
    const resp = await authFetch('/api/subscription');
    if (!resp.ok) return;
    const data = await resp.json();
    if (data && data.success) {
      workspacePlanState = data;
      renderWorkspacePlan();
      renderSubscriptionSettings();
    }
  } catch (_) {
    // Non-blocking status indicator
  }
}

function renderWorkspacePlan() {
  const badgeEl = document.getElementById('workspace-plan-badge');
  const upgradeBtn = document.getElementById('workspace-upgrade-btn');
  if (!badgeEl || !upgradeBtn) return;

  if (!authState.token || !workspacePlanState || !workspacePlanState.plan) {
    badgeEl.classList.add('hidden');
    upgradeBtn.classList.add('hidden');
    return;
  }

  const plan = workspacePlanState.plan;
  const usage = workspacePlanState.usage || {};
  const limits = plan.limits || {};
  const maxPapersLabel = limits.max_papers ? `/${limits.max_papers}` : '';
  const maxProjectsLabel = limits.max_projects ? `/${limits.max_projects}` : '';

  badgeEl.textContent = `${plan.name} · ${usage.papers_used ?? 0}${maxPapersLabel} papers · ${usage.projects_used ?? 0}${maxProjectsLabel} projects`;
  badgeEl.classList.remove('hidden');

  upgradeBtn.textContent = plan.id === 'researcher' ? 'Manage Plan' : 'Upgrade Plan';
  upgradeBtn.classList.remove('hidden');
}

function renderSubscriptionSettings() {
  const pillEl = document.getElementById('settings-plan-pill');
  const bodyEl = document.getElementById('settings-subscription-body');
  if (!pillEl || !bodyEl) return;

  if (!authState.token || !workspacePlanState || !workspacePlanState.plan) {
    pillEl.innerHTML = '<span class="dot"></span>Free · ₹0/month';
    bodyEl.innerHTML = '<p class="text-[#5c5c5c]">Sign in to view plan usage and billing details.</p>';
    return;
  }

  const plan = workspacePlanState.plan;
  const sub = workspacePlanState.subscription || {};
  const usage = workspacePlanState.usage || {};
  const limits = plan.limits || {};
  const plans = workspacePlanState.available_plans || [];
  const renewal = sub.current_period_end ? new Date(sub.current_period_end).toLocaleDateString() : '—';

  pillEl.innerHTML = `<span class="dot"></span>${escapeHtml(plan.name)} · ${escapeHtml(plan.price_display || '₹0/month')}${sub.cancel_at_period_end ? ' (Cancels at period end)' : ''}`;

  const fmtCap = (used, cap) => `${used ?? 0}${cap === null || cap === undefined ? ' / ∞' : ` / ${cap}`}`;
  bodyEl.innerHTML = `
    <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 tabular-nums">
      <div class="bg-[#f4f3f4] rounded-xl p-3">
        <div class="text-[11px] text-[#5c5c5c]">Projects</div>
        <div class="font-medium text-[#141314] mt-0.5">${fmtCap(usage.projects_used, limits.max_projects)}</div>
      </div>
      <div class="bg-[#f4f3f4] rounded-xl p-3">
        <div class="text-[11px] text-[#5c5c5c]">Saved Papers</div>
        <div class="font-medium text-[#141314] mt-0.5">${fmtCap(usage.papers_used, limits.max_papers)}</div>
      </div>
      <div class="bg-[#f4f3f4] rounded-xl p-3">
        <div class="text-[11px] text-[#5c5c5c]">Extractions / mo</div>
        <div class="font-medium text-[#141314] mt-0.5">${fmtCap(usage.extractions_used, limits.max_extractions_per_month)}</div>
      </div>
      <div class="bg-[#f4f3f4] rounded-xl p-3">
        <div class="text-[11px] text-[#5c5c5c]">Deep Analyses / mo</div>
        <div class="font-medium text-[#141314] mt-0.5">${fmtCap(usage.analyses_used, limits.max_analyses_per_month)}</div>
      </div>
    </div>
    <div class="text-xs text-[#5c5c5c] flex flex-wrap justify-between gap-2">
      <span>Status: <strong class="text-[#141314]">${escapeHtml(sub.status || 'active')}</strong> · Period: ${escapeHtml(usage.period_key || '')}</span>
      <span>Renewal / Reset: <strong class="text-[#141314]">${escapeHtml(renewal)}</strong> (Test Mode)</span>
    </div>
    <div class="grid grid-cols-1 sm:grid-cols-3 gap-3 pt-2">
      ${plans.map((p) => {
        const isCurrent = p.id === plan.id;
        return `
          <div class="framed-panel p-3.5 flex flex-col justify-between gap-3 ${isCurrent ? 'border-[#141314]' : ''}">
            <div class="space-y-1">
              <div class="flex items-center justify-between gap-2">
                <span class="font-display font-medium text-[#141314]">${escapeHtml(p.name)}</span>
                <span class="text-xs font-medium text-[#141314]">${escapeHtml(p.price_display)}</span>
              </div>
              <p class="text-[11.5px] text-[#5c5c5c]">${escapeHtml((p.features || []).slice(0, 2).join(' · '))}</p>
            </div>
            <button type="button" ${isCurrent ? 'disabled' : `onclick="checkoutPlan('${escapeAttr(p.id)}')"`} class="${isCurrent ? 'btn-pill-secondary opacity-50' : 'btn-pill-primary'} !h-8 !text-xs w-full">
              ${isCurrent ? 'Current Plan' : `Switch to ${escapeHtml(p.name)}`}
            </button>
          </div>
        `;
      }).join('')}
    </div>
    ${plan.id !== 'free' ? `<div class="flex justify-end"><button type="button" onclick="cancelCurrentSubscription()" class="text-xs text-[#991b1b] hover:underline">Cancel subscription (keeps all saved data)</button></div>` : ''}
  `;
}

async function checkoutPlan(planId) {
  if (!authState.token) {
    openAuthModal('login', 'Sign in to manage your subscription plan.');
    return;
  }
  const idemKey = `ui_${planId}_${Date.now()}`;
  try {
    const resp = await authFetch('/api/billing/checkout', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Idempotency-Key': idemKey },
      body: JSON.stringify({ plan: planId, idempotency_key: idemKey, auto_confirm: true }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) throw new Error(data.detail || 'Could not update plan');
    if (data.user) setAuthSession(authState.token, data.user);
    workspacePlanState = data;
    renderWorkspacePlan();
    renderSubscriptionSettings();
    loadDashboard();
    alert(`Plan updated to ${data.plan.name} (${data.plan.price_display}) in test mode.`);
  } catch (err) {
    alert(`Subscription update failed: ${err.message}`);
  }
}

async function cancelCurrentSubscription() {
  if (!confirm('Cancel subscription? Your saved papers and research projects will remain intact.')) return;
  try {
    const resp = await authFetch('/api/billing/subscription/cancel', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ immediate: true }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) throw new Error(data.detail || 'Failed to cancel subscription');
    if (data.user) setAuthSession(authState.token, data.user);
    workspacePlanState = data;
    renderWorkspacePlan();
    renderSubscriptionSettings();
    loadDashboard();
  } catch (err) {
    alert(`Cancellation failed: ${err.message}`);
  }
}

async function toggleWorkspacePlan() {
  switchTab('settings');
}

function _quotaBarRow(label, used, cap, actionText = '', actionJs = '') {
  const safeUsed = Number(used || 0);
  const isUnlimited = cap === null || cap === undefined;
  const pct = isUnlimited ? (safeUsed > 0 ? 18 : 0) : Math.min(100, cap > 0 ? Math.round((safeUsed / cap) * 100) : 100);
  const fillClass = isUnlimited ? 'quota-fill quota-fill-status' : (pct >= 85 ? 'quota-fill quota-fill-warn' : 'quota-fill');
  const capText = isUnlimited ? `${safeUsed} / ∞` : `${safeUsed} / ${cap}`;
  const subLink = actionText && actionJs
    ? `<button type="button" onclick="${actionJs}" class="text-[11px] font-medium text-[#1e40af] hover:underline">${escapeHtml(actionText)}</button>`
    : '';
  return `
    <div class="space-y-1.5">
      <div class="flex items-center justify-between gap-2 text-[12.5px]">
        <span class="text-[#454545]">${escapeHtml(label)}</span>
        <div class="flex items-center gap-2 tabular-nums">
          <span class="font-medium text-[#141314]">${escapeHtml(capText)}</span>
          ${subLink}
        </div>
      </div>
      <div class="quota-track"><div class="${fillClass}" style="width:${pct}%"></div></div>
    </div>
  `;
}

async function loadDashboard() {
  const el = document.getElementById('dashboard-content');
  if (!el) return;
  if (!authState.token) {
    el.innerHTML = `
      <div class="inset-stage text-center py-12 space-y-3">
        <p class="font-display text-lg font-medium text-[#141314]">Sign in to access your research dashboard</p>
        <p class="text-[13.5px] text-[#5c5c5c] max-w-md mx-auto">Track saved papers, project limits, automated extraction allowances, and synthesis outputs in your private account.</p>
        <button type="button" onclick="openAuthModal('login', 'Sign in to view your workspace dashboard.')" class="btn-pill-primary !h-9 !px-5 !text-[13px]">Sign in / Create account</button>
      </div>
    `;
    return;
  }

  await Promise.all([loadWorkspacePlan(), loadGroups(), loadPapers()]);
  const plan = workspacePlanState?.plan || { id: 'free', name: 'Free', price_display: '₹0/month', limits: {} };
  const sub = workspacePlanState?.subscription || {};
  const usage = workspacePlanState?.usage || {};
  const limits = plan.limits || {};
  const totalPapers = papersCache.length;
  const ungroupedCount = Number(groupCounts.ungrouped_count || 0);
  const renewalLabel = sub.current_period_end ? new Date(sub.current_period_end).toLocaleDateString() : '—';

  // Compute corpus health & quartile telemetry live from saved papers
  const qCounts = { Q1: 0, Q2: 0, Q3: 0, Q4: 0, Unranked: 0 };
  let withDoi = 0;
  let withExplicitLimitations = 0;
  let withAnnotations = 0;
  papersCache.forEach((p) => {
    const q = p.scimago_quartile || '';
    if (qCounts[q] !== undefined) qCounts[q] += 1;
    else qCounts.Unranked += 1;
    if ((p.doi || '').trim()) withDoi += 1;
    const lim = (p.limitations || '').trim().toLowerCase();
    if (lim && !lim.includes('not explicitly reported in the available source') && !lim.includes('source text unavailable')) {
      withExplicitLimitations += 1;
    }
    if ((p.tags || '').trim() || (p.notes || '').trim()) {
      withAnnotations += 1;
    }
  });

  const stageCards = [
    {
      step: 'Stage 1',
      title: 'Gather & Vet Candidates',
      meta: '32,193 venues indexed · OpenAlex / Crossref',
      cta: 'Find papers',
      action: "switchTab('discover')",
    },
    {
      step: 'Stage 2',
      title: 'Extract Study Evidence',
      meta: `${usage.extractions_used ?? 0}${limits.max_extractions_per_month ? `/${limits.max_extractions_per_month}` : ''} extractions used this mo`,
      cta: 'Evaluate input',
      action: "switchTab('evaluator')",
    },
    {
      step: 'Stage 3',
      title: 'Compare & Spot Gaps',
      meta: limits.allow_gap_identification
        ? 'Comparison & gap analysis unlocked'
        : (limits.allow_comparison ? 'Comparison unlocked · Gaps on Researcher' : 'Upgrade to Student for comparison'),
      cta: limits.allow_gap_identification ? 'Analyze gaps' : 'View matrix',
      action: limits.allow_gap_identification ? 'runGapAnalysis()' : "switchTab('table')",
    },
    {
      step: 'Stage 4',
      title: 'Organize & Export Matrix',
      meta: `${totalPapers} paper${totalPapers === 1 ? '' : 's'} · ${groupsCache.length} active project${groupsCache.length === 1 ? '' : 's'}`,
      cta: 'Export CSV / XLSX',
      action: "switchTab('table')",
    },
  ];

  el.innerHTML = `
    <!-- Section 1: 4-Stage Research Workflow Strip -->
    <section class="inset-stage !p-5 space-y-3">
      <div class="flex flex-wrap items-center justify-between gap-2 px-1">
        <span class="text-xs font-medium text-[#5c5c5c] uppercase tracking-wider">Research Workflow Pipeline</span>
        <span class="text-xs text-[#5c5c5c]">Signed in as <strong class="text-[#141314]">${escapeHtml(authState.user?.name || authState.user?.email || '')}</strong></span>
      </div>
      <div class="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        ${stageCards.map((s) => `
          <div class="framed-panel p-4 flex flex-col justify-between gap-3">
            <div class="space-y-1">
              <div class="text-[11px] font-medium text-[#5c5c5c]">${escapeHtml(s.step)}</div>
              <div class="font-display text-[15.5px] font-medium text-[#141314] leading-snug">${escapeHtml(s.title)}</div>
              <div class="text-[12px] text-[#5c5c5c]">${escapeHtml(s.meta)}</div>
            </div>
            <button type="button" onclick="${s.action}" class="btn-pill-secondary !h-8 !px-3 !text-[12px] w-full justify-between">
              <span>${escapeHtml(s.cta)}</span>
              <span aria-hidden="true">→</span>
            </button>
          </div>
        `).join('')}
      </div>
    </section>

    <!-- Section 2: Main 2-Column Command Layout -->
    <div class="grid grid-cols-1 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,0.85fr)] gap-6 items-start">

      <!-- Left Column: Projects Portfolio + Recent Papers -->
      <div class="space-y-6">
        <section class="framed-panel">
          <div class="framed-head">
            <div class="flex items-center gap-2">
              <span class="font-display text-[15px] font-medium text-[#141314]">Active Research Projects</span>
              <span class="neutral-pill tabular-nums">${groupsCache.length}</span>
            </div>
            <div class="flex items-center gap-2">
              <button type="button" onclick="openGroupModal()" class="btn-pill-secondary !h-7 !px-3 !text-[11.5px]">+ New</button>
              <button type="button" onclick="switchTab('projects')" class="text-[12px] font-medium text-[#141314] hover:underline">Manage all →</button>
            </div>
          </div>

          <div class="divide-y divide-[#ececef]">
            ${groupsCache.length
              ? groupsCache.slice(0, 6).map((g) => `
                  <div class="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-[#fafafb] transition">
                    <div class="min-w-0 space-y-0.5">
                      <button type="button" onclick="selectGroupFilter(${g.id}); switchTab('table');" class="font-medium text-[14px] text-[#141314] hover:text-[#1e40af] hover:underline text-left truncate block">${escapeHtml(g.name)}</button>
                      <p class="text-[12px] text-[#5c5c5c] truncate">${escapeHtml(g.description || 'No project notes added')}</p>
                    </div>
                    <div class="flex items-center gap-2 shrink-0">
                      <span class="neutral-pill tabular-nums">${g.paper_count} paper${g.paper_count === 1 ? '' : 's'}</span>
                      <button type="button" onclick="selectGroupFilter(${g.id}); switchTab('table');" class="btn-pill-secondary !h-7 !px-2.5 !text-[11px]">Matrix</button>
                      ${limits.allow_gap_identification ? `<button type="button" onclick="runGapAnalysis(${g.id})" class="btn-pill-secondary !h-7 !px-2.5 !text-[11px]">Gaps</button>` : ''}
                    </div>
                  </div>
                `).join('')
              : `<div class="p-6 text-center space-y-2 text-xs text-[#5c5c5c]">
                  <p class="text-[13px] font-medium text-[#141314]">No research projects yet</p>
                  <p>Group your literature review by topic, manuscript section, or research question.</p>
                  <button type="button" onclick="openGroupModal()" class="btn-pill-primary !h-8 !px-4 !text-xs mt-1">Create first project</button>
                </div>`
            }
          </div>

          ${ungroupedCount > 0
            ? `<div class="framed-foot">
                <span><strong>${ungroupedCount}</strong> ungrouped paper${ungroupedCount === 1 ? '' : 's'} waiting for project assignment</span>
                <button type="button" onclick="selectGroupFilter('ungrouped'); switchTab('table');" class="font-medium text-[#1e40af] hover:underline">Review ungrouped →</button>
              </div>`
            : `<div class="framed-foot">
                <span>All saved papers assigned cleanly to topic projects</span>
                <button type="button" onclick="openCitationsModal('bibtex')" class="font-medium text-[#141314] hover:underline">Export BibTeX →</button>
              </div>`
          }
        </section>

        <section class="framed-panel">
          <div class="framed-head">
            <div class="flex items-center gap-2">
              <span class="font-display text-[15px] font-medium text-[#141314]">Recent Matrix Entries</span>
              <span class="neutral-pill tabular-nums">${totalPapers} total</span>
            </div>
            <button type="button" onclick="selectGroupFilter('all'); switchTab('table');" class="text-[12px] font-medium text-[#141314] hover:underline">Open full 9-col matrix →</button>
          </div>
          <div class="divide-y divide-[#ececef]">
            ${papersCache.length
              ? papersCache.slice(0, 6).map((p) => {
                  const q = p.scimago_quartile || 'Unranked';
                  const qCls = getQuartileBadgeClass(q, null, false);
                  const hasLim = (p.limitations || '').trim() && !p.limitations.toLowerCase().includes('not explicitly reported');
                  return `
                    <div onclick="viewPaperDetails(${p.id})" class="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-[#fafafb] transition cursor-pointer">
                      <div class="min-w-0 space-y-1 flex-1">
                        <div class="text-[13.5px] font-medium text-[#141314] leading-snug line-clamp-1">${escapeHtml(p.title)}</div>
                        <div class="flex flex-wrap items-center gap-1.5 text-[11.5px] text-[#5c5c5c]">
                          <span>${escapeHtml(p.journal || 'Unknown venue')}${p.year ? ` · ${escapeHtml(p.year)}` : ''}</span>
                          ${p.group_name ? `<span class="neutral-pill !h-[18px] !px-2 !text-[10.5px]">${escapeHtml(p.group_name)}</span>` : ''}
                          ${(p.tags || '').trim() ? `<span class="neutral-pill !h-[18px] !px-2 !text-[10.5px]">${escapeHtml(p.tags.split(',')[0].trim())}</span>` : ''}
                        </div>
                      </div>
                      <div class="flex items-center gap-2 shrink-0">
                        <span class="text-[11px] ${hasLim ? 'text-[#5c5c5c]' : 'text-[#854d0e]'}">${hasLim ? 'Limitations cited' : 'No limitations'}</span>
                        <span class="inline-flex items-center px-2 py-0.5 rounded-full text-[10.5px] font-medium ${qCls}">${escapeHtml(q)}</span>
                      </div>
                    </div>
                  `;
                }).join('')
              : `<div class="p-6 text-center space-y-2 text-xs text-[#5c5c5c]">
                  <p class="text-[13px] font-medium text-[#141314]">Your literature matrix is empty</p>
                  <p>Search OpenAlex/Crossref or upload a PDF/DOI in Evaluate Input to populate your matrix.</p>
                </div>`
            }
          </div>
        </section>
      </div>

      <!-- Right Column: Subscription Quotas + Corpus Quality & Readiness -->
      <div class="space-y-6">
        <section class="framed-panel">
          <div class="framed-head">
            <span class="font-display text-[15px] font-medium text-[#141314]">Plan &amp; Quota Usage</span>
            <span class="status-pill !h-[22px] !text-[11px]"><span class="dot"></span>${escapeHtml(plan.name)} · ${escapeHtml(plan.price_display || '₹0/month')}</span>
          </div>
          <div class="p-5 space-y-3.5">
            ${_quotaBarRow('Research Projects', usage.projects_used, limits.max_projects)}
            ${_quotaBarRow('Saved Papers', usage.papers_used, limits.max_papers)}
            ${_quotaBarRow('Extractions This Month', usage.extractions_used, limits.max_extractions_per_month)}
            ${_quotaBarRow('Deep Analyses This Month', usage.analyses_used, limits.max_analyses_per_month)}

            <div class="pt-3 border-t border-[#ececef] space-y-1.5 text-[12px]">
              <div class="flex items-center justify-between">
                <span class="text-[#5c5c5c]">Side-by-side comparison</span>
                <span class="font-medium ${limits.allow_comparison ? 'text-[#1e40af]' : 'text-[#5c5c5c]'}">${limits.allow_comparison ? 'Included' : 'Student (₹199)+'}</span>
              </div>
              <div class="flex items-center justify-between">
                <span class="text-[#5c5c5c]">Advanced quartile &amp; tag filters</span>
                <span class="font-medium ${limits.allow_advanced_filters ? 'text-[#1e40af]' : 'text-[#5c5c5c]'}">${limits.allow_advanced_filters ? 'Included' : 'Student (₹199)+'}</span>
              </div>
              <div class="flex items-center justify-between">
                <span class="text-[#5c5c5c]">Evidence-supported gap analysis</span>
                <span class="font-medium ${limits.allow_gap_identification ? 'text-[#1e40af]' : 'text-[#5c5c5c]'}">${limits.allow_gap_identification ? 'Included' : 'Researcher (₹499)'}</span>
              </div>
            </div>
          </div>
          <div class="framed-foot">
            <span>Resets: ${escapeHtml(renewalLabel)}</span>
            <button type="button" onclick="switchTab('settings')" class="font-medium text-[#141314] hover:underline">Manage plan →</button>
          </div>
        </section>

        <section class="framed-panel">
          <div class="framed-head">
            <span class="font-display text-[15px] font-medium text-[#141314]">Library Quality &amp; Readiness</span>
            <span class="neutral-pill tabular-nums">${totalPapers} papers</span>
          </div>
          <div class="p-5 space-y-4">
            <div class="space-y-2">
              <div class="text-[11.5px] font-medium text-[#5c5c5c]">Venue Quartile Mix</div>
              <div class="flex flex-wrap gap-1.5 tabular-nums">
                ${['Q1', 'Q2', 'Q3', 'Q4', 'Unranked'].map((q) => `
                  <span class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-medium ${getQuartileBadgeClass(q, null, false)}">
                    ${escapeHtml(q)} <strong>${qCounts[q]}</strong>
                  </span>
                `).join('')}
              </div>
            </div>
            <div class="pt-3 border-t border-[#ececef] space-y-2 text-[12.5px] tabular-nums">
              <div class="flex items-center justify-between">
                <span class="text-[#5c5c5c]">DOI verified</span>
                <span class="font-medium text-[#141314]">${withDoi} / ${totalPapers}</span>
              </div>
              <div class="flex items-center justify-between">
                <span class="text-[#5c5c5c]">Assigned to a project</span>
                <span class="font-medium text-[#141314]">${Math.max(0, totalPapers - ungroupedCount)} / ${totalPapers}</span>
              </div>
              <div class="flex items-center justify-between">
                <span class="text-[#5c5c5c]">Author-reported limitations</span>
                <span class="font-medium text-[#141314]">${withExplicitLimitations} / ${totalPapers}</span>
              </div>
              <div class="flex items-center justify-between">
                <span class="text-[#5c5c5c]">Tagged or annotated</span>
                <span class="font-medium text-[#141314]">${withAnnotations} / ${totalPapers}</span>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  `;
}

async function archiveActiveGroup() {
  if (activeGroupFilter === 'all' || activeGroupFilter === 'ungrouped') return;
  const gid = Number(activeGroupFilter);
  const g = groupsCache.find((x) => x.id === gid);
  if (!confirm(`Archive project "${g ? g.name : 'Selected project'}"? Saved papers remain in your library and can be restored anytime.`)) return;
  activeGroupFilter = 'all';
  await toggleArchiveProject(gid, true);
}

function toggleProjectCards(forceOpen = null) {
  const drawer = document.getElementById('project-cards-drawer');
  const btn = document.getElementById('toggle-project-cards-btn');
  if (!drawer) return;
  const shouldOpen = forceOpen === null ? drawer.classList.contains('hidden') : Boolean(forceOpen);
  drawer.classList.toggle('hidden', !shouldOpen);
  if (btn) btn.textContent = shouldOpen ? 'Hide project details' : 'Project details';
  if (shouldOpen) loadProjectsView();
}

async function loadProjectsView() {
  const el = document.getElementById('projects-panel-content');
  if (!el) return;
  if (!authState.token) {
    el.innerHTML = '';
    return;
  }
  const includeArchived = Boolean(document.getElementById('projects-include-archived')?.checked);
  try {
    const resp = await authFetch(`/api/groups?include_archived=${includeArchived}`);
    const data = await resp.json();
    const list = data.groups || [];
    el.innerHTML = list.length
      ? `<div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3.5">
          ${list.map((g) => `
            <div class="framed-panel p-4 flex flex-col justify-between gap-3 ${g.is_archived ? 'opacity-70' : ''}">
              <div class="space-y-1">
                <div class="flex items-center justify-between gap-2">
                  <h3 class="font-display text-[15.5px] font-medium text-[#141314]">${escapeHtml(g.name)}</h3>
                  <span class="neutral-pill tabular-nums shrink-0">${g.paper_count} paper${g.paper_count === 1 ? '' : 's'}</span>
                </div>
                <p class="text-xs text-[#5c5c5c]">${escapeHtml(g.description || 'No project notes added.')}</p>
                ${g.is_archived ? '<span class="neutral-pill !text-[10px]">Archived</span>' : ''}
              </div>
              <div class="flex flex-wrap items-center gap-1.5 pt-2 border-t border-[#ececef]">
                <button type="button" onclick="selectGroupFilter(${g.id});" class="btn-pill-primary !h-7 !px-3 !text-[11px]">Filter Matrix</button>
                <button type="button" onclick="runGapAnalysis(${g.id})" class="btn-pill-secondary !h-7 !px-2.5 !text-[11px]">Gaps</button>
                <button type="button" onclick="openGroupModal(${g.id})" class="btn-pill-secondary !h-7 !px-2.5 !text-[11px]">Rename</button>
                <button type="button" onclick="toggleArchiveProject(${g.id}, ${!g.is_archived})" class="btn-pill-secondary !h-7 !px-2.5 !text-[11px]">${g.is_archived ? 'Restore' : 'Archive'}</button>
              </div>
            </div>
          `).join('')}
        </div>`
      : '<div class="p-4 text-center text-xs text-[#5c5c5c]">No research projects yet. Click "New project" above to create one.</div>';
  } catch (err) {
    el.innerHTML = `<div class="p-4 text-xs text-[#991b1b]">Failed to load projects: ${escapeHtml(err.message)}</div>`;
  }
}

async function toggleArchiveProject(groupId, archived) {
  try {
    const resp = await authFetch(`/api/groups/${groupId}/archive`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ archived }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) throw new Error(data.detail || 'Could not update project');
    await Promise.all([loadGroups(), loadPapers(document.getElementById('table-search-input')?.value.trim() || ''), loadProjectsView(), loadWorkspacePlan()]);
  } catch (err) {
    alert(err.message);
  }
}

async function runGapAnalysis(groupId = null) {
  if (!authState.token) {
    openAuthModal('login', 'Sign in to run evidence-supported research gap analysis.');
    return;
  }
  const targetGroupId = groupId !== null ? groupId : (activeGroupFilter !== 'all' && activeGroupFilter !== 'ungrouped' ? Number(activeGroupFilter) : null);
  try {
    const resp = await authFetch('/api/projects/analyze-gaps', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group_id: targetGroupId, idempotency_key: `gaps_${targetGroupId || 'all'}_${papersCache.length}` }),
    });
    const data = await resp.json();
    if (resp.status === 402) {
      alert(`${data.detail}\n\nVisit Settings to upgrade to the Researcher (₹499/month) plan.`);
      return;
    }
    if (!resp.ok || !data.success) throw new Error(data.detail || 'Gap analysis failed');

    const a = data.analysis;
    document.getElementById('modal-title').textContent = `Research Gap Analysis · ${a.topic}`;
    document.getElementById('modal-content').innerHTML = `
      <div class="space-y-4 text-[13px]">
        <div class="bg-[#f4f3f4] rounded-xl p-4 text-[#141314]">${escapeHtml(a.summary)}</div>
        <div class="framed-panel p-4 space-y-2">
          <h4 class="font-display font-medium text-[#141314]">Author-Reported Limitations Across Studies (${(a.author_reported_gaps || []).length})</h4>
          ${(a.author_reported_gaps || []).length
            ? a.author_reported_gaps.map((g) => `<div class="border-b border-[#ececef] last:border-0 pb-2"><strong>${escapeHtml(g.citation)}:</strong> <span class="text-[#454545]">${escapeHtml(g.limitation)}</span></div>`).join('')
            : '<p class="text-xs text-[#5c5c5c]">No explicit author-reported limitations recorded in the selected studies.</p>'
          }
        </div>
        <div class="framed-panel p-4 space-y-2">
          <h4 class="font-display font-medium text-[#141314]">Inferred Cross-Study Observations (${(a.inferred_cross_study_observations || []).length})</h4>
          ${(a.inferred_cross_study_observations || []).length
            ? a.inferred_cross_study_observations.map((obs) => `<div class="text-xs text-[#854d0e] bg-[#fef9ec] border border-[#ead7a3] rounded-lg p-2.5">${escapeHtml(obs.observation)}</div>`).join('')
            : '<p class="text-xs text-[#5c5c5c]">No cross-study corpus gaps flagged.</p>'
          }
        </div>
      </div>
    `;
    document.getElementById('details-modal').classList.remove('hidden');
  } catch (err) {
    alert(`Gap analysis failed: ${err.message}`);
  }
}

async function openCitationsModal(style = 'bibtex') {
  if (!authState.token) {
    openAuthModal('login', 'Sign in to export structured citations.');
    return;
  }
  const targetGroupId = activeGroupFilter !== 'all' && activeGroupFilter !== 'ungrouped' ? Number(activeGroupFilter) : null;
  try {
    const resp = await authFetch('/api/papers/citations', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ group_id: targetGroupId, style }),
    });
    const data = await resp.json();
    if (!resp.ok || !data.success) throw new Error(data.detail || 'Citation generation failed');

    document.getElementById('modal-title').textContent = `Citation Manager (${style.toUpperCase()})`;
    document.getElementById('modal-content').innerHTML = `
      <div class="space-y-3 text-[13px]">
        <div class="flex flex-wrap gap-2">
          ${['bibtex', 'apa', 'ieee', 'ris'].map((s) => `<button type="button" onclick="openCitationsModal('${s}')" class="${s === style ? 'btn-pill-primary' : 'btn-pill-secondary'} !h-8 !px-3.5 !text-xs">${s.toUpperCase()}</button>`).join('')}
        </div>
        <textarea readonly rows="12" class="w-full rounded-xl p-3 font-mono text-xs">${escapeHtml(data.citations || 'No papers in selection.')}</textarea>
      </div>
    `;
    document.getElementById('details-modal').classList.remove('hidden');
  } catch (err) {
    alert(err.message);
  }
}

async function deleteAccountData() {
  if (!authState.token) return;
  if (!confirm('Delete your ReFlow account and ALL saved papers, research projects, and exports permanently?')) return;
  try {
    const resp = await authFetch('/api/auth/account', { method: 'DELETE' });
    const data = await resp.json();
    if (!resp.ok || !data.success) throw new Error(data.detail || 'Could not delete account');
    clearAuthSession();
    alert('Your account and personal research data have been deleted.');
    switchTab('discover');
  } catch (err) {
    alert(`Account deletion failed: ${err.message}`);
  }
}

function updateCompareButton() {
  const btn = document.getElementById('compare-selected-btn');
  if (!btn) return;
  const count = selectedCompareIds.size;
  btn.textContent = `Compare (${count})`;
  btn.disabled = count < 2 || count > 4;
}

function toggleCompareSelection(paperId, checked) {
  const idNum = Number(paperId);
  if (checked) {
    if (selectedCompareIds.size >= 4) {
      alert('You can compare up to 4 papers at a time.');
      renderLiteratureTable(papersCache);
      return;
    }
    selectedCompareIds.add(idNum);
  } else {
    selectedCompareIds.delete(idNum);
  }
  const selectAllEl = document.getElementById('compare-select-all');
  if (selectAllEl) {
    selectAllEl.checked = papersCache.length > 0 && papersCache.every((p) => selectedCompareIds.has(Number(p.id)));
  }
  updateCompareButton();
}

function toggleSelectAllCompare(checked) {
  selectedCompareIds.clear();
  if (checked) {
    const slice = papersCache.slice(0, 4);
    slice.forEach((p) => selectedCompareIds.add(Number(p.id)));
    if (papersCache.length > 4) {
      alert('Selected the first 4 visible papers (up to 4 papers can be compared side by side).');
    }
  }
  renderLiteratureTable(papersCache);
  updateCompareButton();
}

async function openCompareSelectedModal() {
  if (!authState.token) {
    openAuthModal('login', 'Sign in to compare saved papers side by side.');
    return;
  }
  const ids = Array.from(selectedCompareIds);
  if (ids.length < 2 || ids.length > 4) {
    alert('Select between 2 and 4 papers to compare side by side.');
    return;
  }

  try {
    const resp = await authFetch('/api/papers/compare', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ paper_ids: ids }),
    });
    const data = await resp.json();
    if (resp.status === 401) {
      openAuthModal('login', data.detail || 'Session expired. Please sign in.');
      return;
    }
    if (resp.status === 402) {
      alert(`${data.detail}\n\nVisit Settings to upgrade to Student (₹199/month) or Researcher (₹499/month).`);
      return;
    }
    if (!resp.ok || !data.success) {
      throw new Error(data.detail || 'Failed to compare papers');
    }
    const compared = data.papers || [];
    const titleEl = document.getElementById('modal-title');
    const contentEl = document.getElementById('modal-content');
    const modalEl = document.getElementById('details-modal');
    if (!titleEl || !contentEl || !modalEl) return;

    titleEl.textContent = `Compare ${compared.length} Research Papers`;
    const rows = [
      { label: 'Venue & Quartile', key: (p) => `${p.journal || 'Unknown'}${p.year ? ` (${p.year})` : ''} · ${p.scimago_quartile || 'Unranked'}` },
      { label: 'Topic Group', key: (p) => p.group_name || 'Ungrouped' },
      { label: 'Methodology', key: (p) => p.methodology || 'Not recorded' },
      { label: 'Results', key: (p) => p.result || 'Not recorded' },
      { label: 'Limitations', key: (p) => p.limitations || 'Not explicitly reported in the available source.' },
      { label: 'Relevance', key: (p) => p.relevance || 'Not recorded' },
    ];

    const gridColsMap = { 1: 'md:grid-cols-1', 2: 'md:grid-cols-2', 3: 'md:grid-cols-3', 4: 'md:grid-cols-4' };
    const gridColsCls = gridColsMap[Math.min(Math.max(compared.length, 1), 4)] || 'md:grid-cols-2';

    contentEl.innerHTML = `
      <div class="space-y-4 text-[13px]">
        <div class="grid grid-cols-1 ${gridColsCls} gap-3">
          ${compared.map((p) => `
            <div class="bg-[#f4f3f4] rounded-2xl p-3.5 space-y-1">
              <div class="font-medium text-[#141314] leading-snug">${escapeHtml(p.title)}</div>
              <div class="text-[11.5px] text-[#5c5c5c]">${escapeHtml(p.author || 'Unknown authors')}</div>
              ${p.doi ? `<a href="https://doi.org/${encodeURIComponent(p.doi)}" target="_blank" rel="noopener noreferrer" class="text-[11px] text-[#1e40af] hover:underline block truncate">${escapeHtml(p.doi)}</a>` : ''}
            </div>
          `).join('')}
        </div>
        <div class="space-y-3">
          ${rows.map((row) => `
            <div class="framed-panel overflow-hidden">
              <div class="framed-head"><span>${escapeHtml(row.label)}</span></div>
              <div class="p-4 grid grid-cols-1 ${gridColsCls} gap-4">
                ${compared.map((p) => `
                  <div class="space-y-1">
                    <div class="text-[11px] font-medium text-[#5c5c5c] line-clamp-1">${escapeHtml(p.title)}</div>
                    <div class="text-[12.5px] text-[#454545] leading-relaxed">${escapeHtml(row.key(p))}</div>
                  </div>
                `).join('')}
              </div>
            </div>
          `).join('')}
        </div>
      </div>
    `;
    modalEl.classList.remove('hidden');
    if (typeof lucide !== 'undefined' && lucide.createIcons) lucide.createIcons();
  } catch (err) {
    alert(`Compare failed: ${err.message}`);
  }
}

function handleInitialUrlParams() {
  try {
    if (typeof window === 'undefined' || !window.location || !window.location.search) return;
    const params = new URLSearchParams(window.location.search);
    const tab = (params.get('tab') || '').trim();
    const doi = (params.get('doi') || '').trim();
    const q = (params.get('q') || '').trim();
    const action = (params.get('action') || '').trim();

    if (action === 'signin' && !authState.token) {
      openAuthModal('login', 'Sign in to access your private research workflow.');
    }

    if (tab && ['dashboard', 'projects', 'discover', 'venues', 'evaluator', 'table', 'settings'].includes(tab)) {
      switchTab(tab);
    }

    if (doi) {
      switchTab('evaluator');
      setInputMode('doi');
      const doiEl = document.getElementById('doi-input');
      if (doiEl) doiEl.value = doi;
      if (authState.token) {
        startEvaluation();
      } else {
        pendingAuthCallback = () => startEvaluation();
        openAuthModal('login', 'Sign in to upload and evaluate research papers.');
      }
      return;
    }

    if (q) {
      switchTab('discover');
      const qEl = document.getElementById('discover-query-input');
      if (qEl) {
        qEl.value = q;
        executePaperSearch();
      }
    }
  } catch (_) {
    // Ignore URL parse errors in non-browser harnesses
  }
}

function escapeHtml(text) {
  if (text === null || text === undefined) return '';
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

function escapeAttr(text) {
  return escapeHtml(text).replace(/`/g, '&#096;');
}
