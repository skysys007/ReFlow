import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.evaluator as eval_mod
import app.server as server_mod


class QARegressionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server_mod.app)

    def test_backend_percentile_formatting_edge_cases(self):
        fn = eval_mod.format_percentile
        self.assertEqual(fn(75.53), "75.53 percentile")
        self.assertEqual(fn(90.2), "90.2 percentile")
        self.assertEqual(fn(75.53, short=True), "75.53 pct")
        self.assertEqual(fn(90.2, short=True), "90.2 pct")

        # Integer ordinal rules including 11th, 12th, 13th
        self.assertEqual(fn(0), "0th percentile")
        self.assertEqual(fn(1), "1st percentile")
        self.assertEqual(fn(2), "2nd percentile")
        self.assertEqual(fn(3), "3rd percentile")
        self.assertEqual(fn(11), "11th percentile")
        self.assertEqual(fn(12), "12th percentile")
        self.assertEqual(fn(13), "13th percentile")
        self.assertEqual(fn(21), "21st percentile")
        self.assertEqual(fn(22), "22nd percentile")
        self.assertEqual(fn(23), "23rd percentile")
        self.assertEqual(fn(90.0), "90th percentile")
        self.assertEqual(fn(100), "100th percentile")

        # Invalid / out-of-range
        for bad in (None, "", "abc", float("nan"), float("inf"), -0.1, 100.1, True, False):
            self.assertEqual(fn(bad), "")

    def test_evaluate_journal_uses_formatted_percentile_without_fractional_ordinals(self):
        sjr_stub = {
            "found": True,
            "source_id": "12345",
            "title": "Test Journal",
            "issn": "1234-5678",
            "publisher": "Pub",
            "country": "US",
            "region": "Northern America",
            "open_access": True,
            "open_access_diamond": False,
            "latest_year": 2025,
            "is_active_in_scopus": True,
            "rank": 500,
            "year_total_ranked": 32193,
            "percentile": 75.53,
            "sjr": 1.8,
            "best_quartile": "Q1",
            "h_index": 50,
            "citations_doc_2years": 4.2,
            "three_year_citation_density": 4.5,
            "overton": 2,
            "coverage": "2010-2025",
            "categories": [],
            "areas": [],
            "history": {},
        }
        with patch.object(eval_mod, "lookup_sjr_venue", return_value=sjr_stub), \
             patch.object(eval_mod, "lookup_core_conference", return_value={"found": False}):
            report = eval_mod.evaluate_journal("Test Journal", use_external_source_lookup=False)

        self.assertIn("75.53 percentile", report["scopus"]["details"])
        self.assertNotIn("75.53th", report["scopus"]["details"])
        self.assertIn("75.53 pct", report["comparative_analysis"])
        self.assertNotIn("75.53th", report["comparative_analysis"])

    def test_health_endpoint_and_lazy_heavy_imports(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json(), {"status": "ok"})

        # Verify importing app.server in a fresh Python process does not eagerly import openpyxl or pypdf
        check_code = (
            "import sys, time\n"
            "t0 = time.perf_counter()\n"
            "import app.server\n"
            "dt = time.perf_counter() - t0\n"
            "assert 'openpyxl' not in sys.modules, 'openpyxl eagerly imported!'\n"
            "assert 'pypdf' not in sys.modules, 'pypdf eagerly imported!'\n"
            "print(f'ok:{dt:.4f}')\n"
        )
        proc = subprocess.run([sys.executable, "-c", check_code], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Startup check failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")
        self.assertTrue(proc.stdout.strip().startswith("ok:"))

    def test_html_has_unique_auth_notices_and_lazy_ocr(self):
        html = Path("static/index.html").read_text(encoding="utf-8")
        # Duplicate IDs removed
        self.assertEqual(html.count('id="settings-auth-notice"'), 1)
        self.assertEqual(html.count('id="settings-panel-wrap"'), 1)
        self.assertEqual(html.count('id="evaluator-auth-notice"'), 1)
        self.assertEqual(html.count('id="evaluator-panel-wrap"'), 1)
        # Correct Evaluator auth message
        self.assertIn("Sign in to upload and evaluate research papers.", html)
        # Sync badge starts unauthenticated, not Auto-synced
        self.assertIn('id="review-sync-pill"', html)
        self.assertNotIn("Auto-synced", html)
        # Tesseract not loaded synchronously in <head>
        self.assertNotIn("tesseract.min.js", html)

    def test_frontend_percentile_auth_messages_and_sync_state_machine(self):
        js_test = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

function makeEl(id) {
  const classes = new Set();
  return {
    id,
    value: '',
    checked: false,
    disabled: false,
    required: false,
    tagName: 'DIV',
    textContent: '',
    innerHTML: '',
    selectedIndex: 0,
    options: [{ text: 'Recommended' }],
    attributes: {},
    classList: {
      add: (...c) => c.forEach(x => classes.add(x)),
      remove: (...c) => c.forEach(x => classes.delete(x)),
      toggle: (c, force) => {
        if (force === undefined) {
          if (classes.has(c)) { classes.delete(c); return false; }
          classes.add(c); return true;
        }
        if (force) classes.add(c); else classes.delete(c);
        return force;
      },
      contains: (c) => classes.has(c),
    },
    setAttribute: function(k, v) { this.attributes[k] = String(v); },
    removeAttribute: function(k) { delete this.attributes[k]; },
    addEventListener: () => {},
    focus: () => {},
  };
}

const ids = [
  'tab-discover', 'tab-venues', 'tab-evaluator', 'tab-table', 'tab-settings',
  'tab-discover-btn', 'tab-venues-btn', 'tab-evaluator-btn', 'tab-table-btn', 'tab-settings-btn',
  'auth-header-controls', 'evaluator-auth-notice', 'evaluator-panel-wrap',
  'settings-auth-notice', 'settings-panel-wrap', 'auth-modal', 'auth-modal-subtitle',
  'auth-error-msg', 'auth-tab-login', 'auth-tab-register', 'auth-name-group',
  'auth-name-input', 'auth-modal-title', 'auth-submit-btn', 'auth-password-input',
  'auth-email-input', 'review-sync-pill', 'last-sync-time', 'literature-table-body',
  'nav-count-badge', 'table-row-count', 'kpi-saved-papers', 'home-saved-papers',
  'review-groups-section', 'review-groups-bar', 'active-group-description',
  'edit-active-group-btn', 'delete-active-group-btn', 'field-group-id',
  'field-title', 'field-author', 'field-journal', 'field-year', 'field-doi',
  'field-methodology', 'field-result', 'field-limitations', 'field-relevance',
  'table-search-input', 'gemini-status-label', 'elsevier-status-label', 'openalex-status-label',
  'discover-filters-badge', 'discover-filters-summary', 'discover-filters-reset-btn',
  'filter-core-only', 'filter-quartile', 'filter-sort', 'filter-provider',
  'filter-scopus-only', 'filter-oa-only', 'filter-no-preprints',
  'filter-year-from', 'filter-year-to', 'evaluate-btn', 'evaluate-btn-text',
  'loading-indicator', 'loading-subtext', 'evaluation-report-card',
  'file-input', 'drop-zone-idle', 'drop-zone-preview', 'text-input', 'doi-input'
];
const elements = {};
for (const id of ids) elements[id] = makeEl(id);
elements['filter-core-only'].checked = true;

let fetchHandler = async () => ({ ok: true, status: 200, json: async () => ({}) });
let onlineFlag = true;
const alerts = [];

const context = {
  console,
  setTimeout: (fn) => { return 0; },
  setImmediate,
  URLSearchParams,
  Headers,
  FormData: class { append() {} },
  navigator: { get onLine() { return onlineFlag; } },
  document: {
    getElementById: (id) => elements[id] || null,
    addEventListener: () => {},
    createElement: () => makeEl('script'),
    head: { appendChild: () => {} },
    documentElement: { classList: { contains: () => false, toggle: () => {} } },
  },
  window: { scrollTo: () => {}, addEventListener: () => {} },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  lucide: { createIcons: () => {} },
  alert: (m) => alerts.push(m),
  confirm: () => true,
  fetch: (...args) => fetchHandler(...args),
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/js/app.js', 'utf8'), context);

(async () => {
  // 1. Percentile utility edge cases
  assert.strictEqual(context.formatPercentile(75.53), '75.53 percentile');
  assert.strictEqual(context.formatPercentile(90.2), '90.2 percentile');
  assert.strictEqual(context.formatPercentile(75.53, { short: true }), '75.53 pct');
  assert.strictEqual(context.formatPercentile(11), '11th percentile');
  assert.strictEqual(context.formatPercentile(12), '12th percentile');
  assert.strictEqual(context.formatPercentile(13), '13th percentile');
  assert.strictEqual(context.formatPercentile(21), '21st percentile');
  assert.strictEqual(context.formatPercentile(22), '22nd percentile');
  assert.strictEqual(context.formatPercentile(23), '23rd percentile');
  assert.strictEqual(context.formatPercentile(0), '0th percentile');
  assert.strictEqual(context.formatPercentile(100), '100th percentile');
  assert.strictEqual(context.formatPercentile(null), '');
  assert.strictEqual(context.formatPercentile(undefined), '');
  assert.strictEqual(context.formatPercentile('invalid'), '');
  assert.strictEqual(context.formatPercentile(-1), '');
  assert.strictEqual(context.formatPercentile(101), '');

  // 2. Unauthenticated state shows separated notices and "Not signed in" without sync timestamp
  context.renderAuthControls();
  context.renderSyncStatus();
  assert.strictEqual(elements['evaluator-auth-notice'].classList.contains('hidden'), false);
  assert.strictEqual(elements['evaluator-panel-wrap'].classList.contains('hidden'), true);
  assert.strictEqual(elements['settings-auth-notice'].classList.contains('hidden'), false);
  assert.strictEqual(elements['settings-panel-wrap'].classList.contains('hidden'), true);
  assert.strictEqual(elements['review-sync-pill'].innerHTML, 'Not signed in');
  assert.ok(!elements['last-sync-time'].textContent.includes('Synced'));

  // 3. Context-specific auth messages
  await context.startEvaluation();
  assert.strictEqual(elements['auth-modal-subtitle'].textContent, 'Sign in to upload and evaluate research papers.');
  context.closeAuthModal();

  await context.exportData('csv');
  assert.strictEqual(elements['auth-modal-subtitle'].textContent, 'Sign in to export your Literature Review.');
  context.closeAuthModal();

  // 4. Pending action runs once after auth without duplicating submissions
  let saveCalls = 0;
  vm.runInContext(`
    currentEvaluatedData = { paper: { title: 'Test' }, evaluation: {} };
  `, context);
  elements['field-title'].value = 'Test Paper';
  await context.approveAndAddToTable();
  assert.strictEqual(elements['auth-modal-subtitle'].textContent, 'Sign in to save this paper to your Literature Review table.');

  fetchHandler = async (url, opts) => {
    if (url === '/api/auth/login') {
      return { ok: true, status: 200, json: async () => ({ success: true, token: 'jwt-123', user: { id: 1, name: 'Dr. A', email: 'a@b.edu' } }) };
    }
    if (url === '/api/groups') {
      return { ok: true, status: 200, json: async () => ({ success: true, groups: [], total_count: 1, ungrouped_count: 1 }) };
    }
    if (url === '/api/papers' && opts && opts.method === 'POST') {
      saveCalls += 1;
      return { ok: true, status: 200, json: async () => ({ success: true, paper_id: 42 }) };
    }
    if (url.startsWith('/api/papers')) {
      return { ok: true, status: 200, json: async () => ({ papers: [{ id: 42, title: 'Test Paper', author: '', journal: '', year: '2025' }] }) };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  };
  elements['auth-email-input'].value = 'a@b.edu';
  elements['auth-password-input'].value = 'secret123';
  await context.submitAuthForm({ preventDefault: () => {} });
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));
  assert.strictEqual(saveCalls, 1);
  assert.ok(elements['review-sync-pill'].innerHTML.includes('Synced'));
  assert.ok(elements['last-sync-time'].textContent.startsWith('Synced '));

  // 5. Unsaved local changes state
  context.setSyncStatus('unsaved');
  assert.strictEqual(elements['review-sync-pill'].innerHTML, 'Unsaved changes');

  // 6. Sync failure preserves error state and does not show fake success
  fetchHandler = async () => ({ ok: false, status: 500, json: async () => ({ detail: 'DB error' }) });
  await context.loadPapers();
  assert.strictEqual(elements['review-sync-pill'].innerHTML, 'Sync failed');
  assert.ok(elements['last-sync-time'].textContent.includes('Sync failed'));

  // 7. Offline state
  onlineFlag = false;
  await context.loadPapers();
  assert.strictEqual(elements['review-sync-pill'].innerHTML, 'Offline');

  // 8. Sign out resets sync status and hides timestamp
  onlineFlag = true;
  context.logoutUser();
  assert.strictEqual(elements['review-sync-pill'].innerHTML, 'Not signed in');
  assert.ok(!elements['last-sync-time'].textContent.includes('Synced'));
})();
"""
        proc = subprocess.run(["node", "-e", js_test], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Frontend QA harness failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
