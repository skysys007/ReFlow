// ReFlow Landing Page interactions (zero dependencies)
(function () {
  const themeBtn = document.getElementById('landing-theme-toggle');
  const mobileThemeBtn = document.getElementById('landing-mobile-theme-toggle');
  const themeIcon = document.getElementById('landing-theme-icon');
  const sunSvg = '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>';
  const moonSvg = '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>';
  const syncLandingTheme = () => {
    const dark = document.documentElement.classList.contains('dark');
    if (themeIcon) themeIcon.innerHTML = dark ? sunSvg : moonSvg;
    if (themeBtn) {
      themeBtn.setAttribute('aria-pressed', String(dark));
      themeBtn.setAttribute('title', dark ? 'Switch to light mode' : 'Switch to dark mode');
    }
    if (mobileThemeBtn) {
      mobileThemeBtn.textContent = dark ? 'Switch to light mode' : 'Switch to dark mode';
    }
  };
  const toggleLandingTheme = () => {
    const nextDark = !document.documentElement.classList.contains('dark');
    document.documentElement.classList.toggle('dark', nextDark);
    try { localStorage.setItem('reflow_theme', nextDark ? 'dark' : 'light'); } catch (_) {}
    syncLandingTheme();
  };
  syncLandingTheme();
  if (themeBtn) themeBtn.addEventListener('click', toggleLandingTheme);
  if (mobileThemeBtn) mobileThemeBtn.addEventListener('click', toggleLandingTheme);

  const header = document.querySelector('.site-header');
  const navLinks = document.querySelectorAll('.header-nav a');
  const syncActiveNavHash = () => {
    const hash = window.location.hash;
    navLinks.forEach((link) => {
      const href = link.getAttribute('href') || '';
      link.classList.toggle('active', Boolean(hash && href === hash));
    });
  };
  navLinks.forEach((link) => {
    link.addEventListener('click', () => {
      navLinks.forEach((l) => l.classList.remove('active'));
      link.classList.add('active');
    });
  });
  window.addEventListener('hashchange', syncActiveNavHash);
  syncActiveNavHash();

  const onScroll = () => {
    if (!header) return;
    header.classList.toggle('scrolled', window.scrollY > 8);
  };
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  // Mobile navigation drawer
  const menuBtn = document.getElementById('menu-toggle');
  const drawer = document.getElementById('mobile-drawer');
  const setDrawer = (open) => {
    if (!menuBtn || !drawer) return;
    drawer.classList.toggle('open', open);
    menuBtn.setAttribute('aria-expanded', String(open));
  };

  if (menuBtn && drawer) {
    menuBtn.addEventListener('click', () => {
      setDrawer(!drawer.classList.contains('open'));
    });

    drawer.querySelectorAll('a').forEach((link) => {
      link.addEventListener('click', () => setDrawer(false));
    });

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && drawer.classList.contains('open')) {
        setDrawer(false);
        menuBtn.focus();
      }
    });

    document.addEventListener('click', (e) => {
      if (drawer.classList.contains('open') && !drawer.contains(e.target) && !menuBtn.contains(e.target)) {
        setDrawer(false);
      }
    });

    window.addEventListener('resize', () => {
      if (window.innerWidth > 980 && drawer.classList.contains('open')) {
        setDrawer(false);
      }
    });
  }

  // Interactive Hero Browser Mockup tabs
  const heroTabs = document.querySelectorAll('[data-mockup-tab]');
  const heroPanes = document.querySelectorAll('[data-mockup-pane]');
  heroTabs.forEach((tab) => {
    tab.addEventListener('click', () => {
      const target = tab.getAttribute('data-mockup-tab');
      heroTabs.forEach((t) => {
        const active = t === tab;
        t.classList.toggle('active', active);
        t.setAttribute('aria-selected', String(active));
      });
      heroPanes.forEach((pane) => {
        pane.hidden = pane.getAttribute('data-mockup-pane') !== target;
      });
    });
  });

  // Interactive Hero Search Bar: submit straight into the workspace Discover workflow
  const paperForm = document.getElementById('hero-paper-search-form');
  const paperInput = document.getElementById('hero-paper-query');
  if (paperForm && paperInput) {
    paperForm.addEventListener('submit', (e) => {
      const query = paperInput.value.trim();
      if (!query) {
        e.preventDefault();
        paperInput.focus();
        return;
      }
      e.preventDefault();
      window.location.href = `/?tab=discover&q=${encodeURIComponent(query)}`;
    });
  }

  // Interactive Multimodal Ingestion mode switcher (Feature 2)
  const ingestData = {
    screenshot: [
      ['Title', 'Sparse attention for long-horizon forecasting'],
      ['Venue', 'NeurIPS 2025 · CORE A*'],
      ['Method', 'Segmented causal masking across 6 benchmarks'],
      ['Status', 'Matched locally · No retraction flags', true],
    ],
    pdf: [
      ['Title', 'Adaptive triage under radiology distribution shift'],
      ['Venue', 'The Lancet Digital Health · Q1'],
      ['Method', 'Retrospective 4-hospital validation cohort'],
      ['Status', 'DOI verified · Active Scopus coverage', true],
    ],
    doi: [
      ['DOI', '10.1038/s41586-020-2649-2'],
      ['Venue', 'Nature · Q1 · Global rank #18'],
      ['Citations', 'FWCI 9.4 · Top 1% field percentile'],
      ['Status', 'Metadata resolved via OpenAlex', true],
    ],
    abstract: [
      ['Title', 'Benchmarking citation normalization metrics'],
      ['Venue', 'Scientometrics · Q1 · SJR 1.42'],
      ['Method', 'Field-weighted cross-discipline regression'],
      ['Status', 'Sections extracted · Ready to approve', true],
    ],
  };

  const modeButtons = document.querySelectorAll('[data-ingest-mode]');
  const kvContainer = document.getElementById('ingest-kv-list');
  if (modeButtons.length && kvContainer) {
    modeButtons.forEach((btn) => {
      btn.addEventListener('click', () => {
        const mode = btn.getAttribute('data-ingest-mode');
        const rows = ingestData[mode];
        if (!rows) return;
        modeButtons.forEach((b) => {
          const active = b === btn;
          b.classList.toggle('active', active);
          b.setAttribute('aria-pressed', String(active));
        });
        kvContainer.innerHTML = rows
          .map(
            ([k, v, isStatus]) =>
              `<div class="kv-row"><span class="kv-k">${k}</span><span class="kv-v${isStatus ? ' kv-v-status' : ''}">${v}</span></div>`
          )
          .join('');
      });
    });
  }
})();
