import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.config as config_mod
import app.database as db_mod
import app.directory as dir_mod
import app.plans as plans_mod
import app.server as server_mod


class DirectoryAndSaasTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmpdir.name)
        self.orig_db_path = db_mod.DB_PATH
        self.orig_exports_dir = db_mod.EXPORTS_DIR
        self.orig_config_file = config_mod.CONFIG_FILE

        db_mod.DB_PATH = tmp_path / "test_reflow.db"
        db_mod.EXPORTS_DIR = tmp_path / "exports"
        config_mod.CONFIG_FILE = tmp_path / "config.json"
        db_mod.init_db()

        self.client = TestClient(server_mod.app)

    def tearDown(self):
        db_mod.DB_PATH = self.orig_db_path
        db_mod.EXPORTS_DIR = self.orig_exports_dir
        config_mod.CONFIG_FILE = self.orig_config_file
        self.tmpdir.cleanup()

    def _register(self, email: str, name: str = "Researcher", password: str = "secret123") -> tuple[dict, dict]:
        resp = self.client.post(
            "/api/auth/register",
            json={"email": email, "name": name, "password": password},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["user"]["plan"], "free")
        return {"Authorization": f"Bearer {data['token']}"}, data["user"]

    def test_public_directory_routes_seo_journals_conferences_and_cache(self):
        # 1. Core public pages and required vertical topics
        for path in [
            "/papers",
            "/papers/hypertension-ml-indonesia",
            "/topics",
            "/topics/machine-learning",
            "/topics/healthcare",
            "/topics/medicine",
            "/journals",
            "/conferences",
            "/collections",
            "/collections/clinical-ai-medical-informatics",
            "/directory",
        ]:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, 200, f"Failed on {path}")
            self.assertIn("<title>", resp.text)
            self.assertIn('<meta name="description"', resp.text)
            self.assertIn('<link rel="canonical"', resp.text)
            self.assertIn('property="og:title"', resp.text)

        # 2. Paper detail page SEO, related papers & conversion CTA
        paper_resp = self.client.get("/papers/hypertension-ml-indonesia")
        self.assertEqual(paper_resp.status_code, 200)
        self.assertIn("10.1007/s10916-025-02253-5", paper_resp.text)
        self.assertIn("ScholarlyArticle", paper_resp.text)
        self.assertIn("Related Research Papers", paper_resp.text)
        self.assertIn("/?tab=evaluator&doi=", paper_resp.text)
        self.assertIn('<meta name="robots" content="index, follow"', paper_resp.text)

        # 3. Filtered search combinations set noindex, follow to prevent thin-page bloat
        with patch.object(dir_mod, "search_papers", return_value={"provider": "openalex", "results": []}):
            filtered_resp = self.client.get("/papers?q=hypertension&quartile=Q1")
            self.assertEqual(filtered_resp.status_code, 200)
            self.assertIn('<meta name="robots" content="noindex, follow"', filtered_resp.text)

            api_papers = self.client.get("/api/directory/papers?q=hypertension&quartile=Q1")
            self.assertEqual(api_papers.status_code, 200)
            self.assertGreaterEqual(api_papers.json()["total"], 1)

        # 4. Journals directory + journal profile page + Conferences directory
        journals_api = self.client.get("/api/directory/journals?quartile=Q1")
        self.assertEqual(journals_api.status_code, 200)
        journals_list = journals_api.json()["journals"]
        self.assertGreaterEqual(len(journals_list), 1)
        first_slug = journals_list[0]["slug"]
        j_page = self.client.get(f"/journals/{first_slug}")
        self.assertEqual(j_page.status_code, 200)
        self.assertIn("Periodical", j_page.text)

        confs_api = self.client.get("/api/directory/conferences?rank=A*")
        self.assertEqual(confs_api.status_code, 200)
        self.assertGreaterEqual(confs_api.json()["total"], 1)

        # 5. Unknown slugs return 404
        self.assertEqual(self.client.get("/papers/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/topics/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/journals/999999999-missing").status_code, 404)

        # 6. Public DOI fallback populates DB cache so second lookup hits cache without remote API call
        mock_work = {
            "title": "Cached Public Metadata Paper",
            "author": "Ada Lovelace",
            "journal": "Nature",
            "year": "2024",
            "doi": "10.5555/cached-doi-test",
            "issn": "0028-0836",
            "abstract": "Testing public metadata cache behavior.",
            "cited_by_count": 20,
            "is_oa": True,
        }
        with patch.object(dir_mod, "search_openalex_work", return_value=mock_work) as mock_oa, \
             patch.object(dir_mod, "search_crossref", return_value=None):
            first = self.client.get("/directory/paper?doi=10.5555/cached-doi-test")
            second = self.client.get("/directory/paper?doi=10.5555/cached-doi-test")
            self.assertEqual(first.status_code, 200)
            self.assertEqual(second.status_code, 200)
            self.assertEqual(mock_oa.call_count, 1)

        # 7. Sitemap & robots.txt boundaries
        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        self.assertIn("/papers/hypertension-ml-indonesia", sitemap.text)
        self.assertIn("/topics/machine-learning", sitemap.text)
        self.assertIn("/journals", sitemap.text)
        self.assertIn("/conferences", sitemap.text)
        self.assertNotIn("?tab=", sitemap.text)

        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        self.assertIn("Disallow: /api/", robots.text)
        self.assertIn("Disallow: /?", robots.text)

    def test_three_tier_plans_quotas_billing_webhooks_and_downgrade_safety(self):
        headers, user = self._register("student_upgrade@example.edu", "Priya Sharma")

        # 1. Public plan catalog exposes Free (0), Student (199), Researcher (499)
        plans_resp = self.client.get("/api/plans")
        self.assertEqual(plans_resp.status_code, 200)
        plans_by_id = {p["id"]: p for p in plans_resp.json()["plans"]}
        self.assertEqual(plans_by_id["free"]["price_inr"], 0)
        self.assertEqual(plans_by_id["student"]["price_inr"], 199)
        self.assertEqual(plans_by_id["researcher"]["price_inr"], 499)

        # Dynamic config adjustment works cleanly without code edits
        updated_cfg = plans_mod.configure_plan("student", price_inr=199, limits={"max_projects": 15})
        self.assertEqual(updated_cfg["limits"]["max_projects"], 15)

        # 2. Enforce Free plan project quota (max 3 projects)
        created_ids = []
        for idx in range(3):
            r = self.client.post("/api/groups", json={"name": f"Project {idx + 1}"}, headers=headers)
            self.assertEqual(r.status_code, 200, r.text)
            created_ids.append(r.json()["group"]["id"])

        over_proj = self.client.post("/api/groups", json={"name": "Project 4"}, headers=headers)
        self.assertEqual(over_proj.status_code, 402)
        self.assertEqual(over_proj.json()["code"], "project_limit_reached")

        # 3. Free plan gates Paper Comparison (requires Student 199+) and Gap Identification (requires Researcher 499)
        p1 = self.client.post(
            "/api/papers",
            json={
                "title": "Transformer ICU Study",
                "author": "A. Rao",
                "journal": "Journal of Medical Systems",
                "year": "2024",
                "doi": "10.1000/icu-1",
                "group_id": created_ids[0],
                "tags": "clinical, transformer",
                "notes": "Single hospital EHR cohort",
                "methodology": "Retrospective study across 1,200 ICU admissions using LightGBM.",
                "result": "Achieved AUROC 0.88 on held-out temporal test split.",
                "limitations": "Evaluated in a single tertiary hospital ICU cohort.",
                "relevance": "Baseline ICU benchmark.",
                "scimago_quartile": "Q1",
            },
            headers=headers,
        )
        p2 = self.client.post(
            "/api/papers",
            json={
                "title": "Outpatient Triage Validation",
                "author": "B. Patel",
                "journal": "BMC Medical Informatics",
                "year": "2025",
                "doi": "10.1000/out-2",
                "group_id": created_ids[0],
                "tags": "triage, validation",
                "methodology": "Multi-center survey and logistic regression across 3 clinics.",
                "result": "Calibration slope 0.94 across external clinics.",
                "limitations": "Not explicitly reported in the available source.",
                "relevance": "External validation baseline.",
                "scimago_quartile": "Q2",
            },
            headers=headers,
        )
        self.assertEqual(p1.status_code, 200, p1.text)
        self.assertEqual(p2.status_code, 200, p2.text)
        p1_id = p1.json()["paper_id"]
        p2_id = p2.json()["paper_id"]

        cmp_free = self.client.post("/api/papers/compare", json={"paper_ids": [p1_id, p2_id]}, headers=headers)
        self.assertEqual(cmp_free.status_code, 402)

        # Duplicate detection catches same DOI
        dup_check = self.client.post("/api/papers/check-duplicate", json={"doi": "https://doi.org/10.1000/icu-1"}, headers=headers)
        self.assertEqual(dup_check.status_code, 200)
        self.assertTrue(dup_check.json()["is_duplicate"])

        # 4. Extraction quota & idempotency protection
        for i in range(3):
            idem_resp = self.client.post(
                "/api/papers/extract-from-search",
                json={"title": "Test", "abstract": "Methods: Cohort of 50 patients.", "idempotency_key": "retry-key-1"},
                headers=headers,
            )
            self.assertEqual(idem_resp.status_code, 200)
        sub_after_retry = self.client.get("/api/subscription", headers=headers).json()
        # Same idempotency key counted only once!
        self.assertEqual(sub_after_retry["usage"]["extractions_used"], 1)

        # 5. Test-mode checkout upgrade to Student (199) with idempotency replay check
        chk1 = self.client.post(
            "/api/billing/checkout",
            json={"plan": "student", "idempotency_key": "chk_student_001"},
            headers=headers,
        )
        self.assertEqual(chk1.status_code, 200, chk1.text)
        self.assertEqual(chk1.json()["plan"]["id"], "student")
        self.assertFalse(chk1.json()["idempotent_replay"])

        chk2 = self.client.post(
            "/api/billing/checkout",
            json={"plan": "student", "idempotency_key": "chk_student_001"},
            headers=headers,
        )
        self.assertEqual(chk2.status_code, 200)
        self.assertTrue(chk2.json()["idempotent_replay"])

        # Student now unlocks side-by-side comparison & advanced tag/quartile filtering, but not Researcher gap identification
        cmp_student = self.client.post("/api/papers/compare", json={"paper_ids": [p1_id, p2_id]}, headers=headers)
        self.assertEqual(cmp_student.status_code, 200)
        self.assertEqual(len(cmp_student.json()["papers"]), 2)

        adv_filter = self.client.get("/api/papers?quartile=Q1&tag=clinical", headers=headers)
        self.assertEqual(adv_filter.status_code, 200)
        self.assertEqual([p["id"] for p in adv_filter.json()["papers"]], [p1_id])

        gap_student = self.client.post("/api/projects/analyze-gaps", json={"group_id": created_ids[0]}, headers=headers)
        self.assertEqual(gap_student.status_code, 402)

        # 6. Signed webhook upgrades user to Researcher (499) idempotently; invalid signature rejected
        webhook_payload = json.dumps({
            "event_id": "evt_test_researcher_001",
            "event_type": "invoice.paid",
            "user_id": user["id"],
            "plan_id": "researcher",
            "provider_subscription_id": "sub_test_999",
        }).encode("utf-8")
        bad_wh = self.client.post(
            "/api/billing/webhook",
            content=webhook_payload,
            headers={"X-ReFlow-Signature": "invalid-sig", "Content-Type": "application/json"},
        )
        self.assertEqual(bad_wh.status_code, 400)

        sig = plans_mod.MockTestPaymentProvider().sign_payload(webhook_payload)
        ok_wh = self.client.post(
            "/api/billing/webhook",
            content=webhook_payload,
            headers={"X-ReFlow-Signature": sig, "Content-Type": "application/json"},
        )
        self.assertEqual(ok_wh.status_code, 200, ok_wh.text)
        self.assertFalse(ok_wh.json()["duplicate_ignored"])

        # Duplicate webhook event is safely ignored
        dup_wh = self.client.post(
            "/api/billing/webhook",
            content=webhook_payload,
            headers={"X-ReFlow-Signature": sig, "Content-Type": "application/json"},
        )
        self.assertEqual(dup_wh.status_code, 200)
        self.assertTrue(dup_wh.json()["duplicate_ignored"])

        # Researcher unlocks grounded Gap Identification & Citations
        gap_res = self.client.post(
            "/api/projects/analyze-gaps",
            json={"group_id": created_ids[0], "idempotency_key": "gap-1"},
            headers=headers,
        )
        self.assertEqual(gap_res.status_code, 200, gap_res.text)
        analysis = gap_res.json()["analysis"]
        self.assertEqual(len(analysis["author_reported_gaps"]), 1)
        self.assertIn("single tertiary hospital", analysis["author_reported_gaps"][0]["limitation"])
        self.assertGreaterEqual(len(analysis["inferred_cross_study_observations"]), 1)

        cite_res = self.client.post(
            "/api/papers/citations",
            json={"group_id": created_ids[0], "style": "bibtex"},
            headers=headers,
        )
        self.assertEqual(cite_res.status_code, 200)
        self.assertIn("@article{", cite_res.json()["citations"])

        # 7. Archive & restore research project
        arch = self.client.post(f"/api/groups/{created_ids[1]}/archive", json={"archived": True}, headers=headers)
        self.assertEqual(arch.status_code, 200)
        self.assertTrue(arch.json()["group"]["is_archived"])
        active_groups = self.client.get("/api/groups", headers=headers).json()["groups"]
        self.assertEqual(len(active_groups), 2)
        all_groups = self.client.get("/api/groups?include_archived=true", headers=headers).json()["groups"]
        self.assertEqual(len(all_groups), 3)

        # 8. Downgrading/canceling never deletes existing data
        cancel = self.client.post("/api/billing/subscription/cancel", json={"immediate": True}, headers=headers)
        self.assertEqual(cancel.status_code, 200)
        self.assertEqual(cancel.json()["plan"]["id"], "free")
        preserved_papers = self.client.get("/api/papers", headers=headers).json()["papers"]
        self.assertEqual(len(preserved_papers), 2)

        # 9. Unsafe file upload rejected cleanly
        bad_upload = self.client.post(
            "/api/evaluate",
            data={"input_type": "pdf"},
            files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
            headers=headers,
        )
        self.assertEqual(bad_upload.status_code, 400)

        # 10. Account & personal data deletion removes all data & revokes access
        del_acc = self.client.delete("/api/auth/account", headers=headers)
        self.assertEqual(del_acc.status_code, 200)
        me_after = self.client.get("/api/auth/me", headers=headers)
        self.assertEqual(me_after.status_code, 401)

    def test_navigation_seo_and_pricing_copy_in_html(self):
        index_html = Path("static/index.html").read_text(encoding="utf-8")
        self.assertIn('<meta name="robots" content="noindex, nofollow">', index_html)
        self.assertNotIn('id="tab-projects-btn"', index_html)
        self.assertNotIn('id="tab-projects"', index_html)
        for nav_label in ["Dashboard", "Research Projects", "Find Papers", "Journal Rankings", "Evaluate Input", "Research projects &amp; literature review"]:
            self.assertIn(nav_label, index_html)

        landing_html = Path("static/landing.html").read_text(encoding="utf-8")
        for nav_label in ["/papers", "/topics", "/journals", "/conferences", "/collections", "₹0", "₹199", "₹499"]:
            self.assertIn(nav_label, landing_html)

    def test_frontend_organized_dashboard_rendering(self):
        js_check = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

function makeEl(id) {
  const classes = new Set();
  return {
    id, value: '', checked: false, disabled: false, required: false,
    textContent: '', innerHTML: '', attributes: {},
    classList: {
      add: (...c) => c.forEach(x => classes.add(x)),
      remove: (...c) => c.forEach(x => classes.delete(x)),
      toggle: (c, f) => { if (f === undefined) { if (classes.has(c)) classes.delete(c); else classes.add(c); } else if (f) classes.add(c); else classes.delete(c); },
      contains: (c) => classes.has(c),
    },
    setAttribute: function(k, v) { this.attributes[k] = String(v); },
    removeAttribute: function(k) { delete this.attributes[k]; },
    addEventListener: () => {}, focus: () => {},
  };
}
const elements = {};
['dashboard-content', 'tab-dashboard', 'tab-dashboard-btn', 'tab-table', 'tab-table-btn', 'project-cards-drawer', 'projects-panel-content', 'toggle-project-cards-btn', 'review-groups-section',
 'review-groups-bar', 'field-group-id', 'literature-table-body', 'nav-count-badge',
 'table-row-count', 'kpi-saved-papers', 'home-saved-papers',
 'review-sync-pill', 'last-sync-time', 'compare-selected-btn', 'settings-plan-pill',
 'settings-subscription-body', 'workspace-plan-badge', 'workspace-upgrade-btn',
 'auth-header-controls'].forEach(id => { elements[id] = makeEl(id); });

const context = {
  console, Math, Date, Number, String, Array, Object, Set, JSON, Promise, URLSearchParams, Headers,
  setTimeout: () => 0, clearTimeout: () => {}, alert: () => {}, confirm: () => true,
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  window: { location: { search: '' }, addEventListener: () => {} },
  navigator: { onLine: true },
  lucide: { createIcons: () => {} },
  document: {
    getElementById: (id) => elements[id] || null,
    addEventListener: () => {},
    documentElement: { classList: { contains: () => false, toggle: () => {} } },
  },
  fetch: async (url) => {
    if (url.startsWith('/api/subscription')) {
      return {
        ok: true, status: 200,
        json: async () => ({
          success: true,
          plan: {
            id: 'student', name: 'Student', price_display: '₹199/month',
            limits: { max_projects: 15, max_papers: 200, max_extractions_per_month: 75, max_analyses_per_month: 25, allow_comparison: true, allow_advanced_filters: true, allow_gap_identification: false }
          },
          subscription: { status: 'active', current_period_end: '2027-01-27T00:00:00Z' },
          usage: { projects_used: 1, papers_used: 2, extractions_used: 4, analyses_used: 0, period_key: '2026-12' },
          available_plans: [],
        }),
      };
    }
    if (url.startsWith('/api/groups')) {
      return {
        ok: true, status: 200,
        json: async () => ({ success: true, groups: [{ id: 10, name: 'Clinical AI', description: 'Triage models', paper_count: 1 }], total_count: 2, ungrouped_count: 1 }),
      };
    }
    if (url.startsWith('/api/papers')) {
      return {
        ok: true, status: 200,
        json: async () => ({
          papers: [
            { id: 1, title: 'ICU Transformer', journal: 'Nature Medicine', year: '2025', doi: '10.1000/1', scimago_quartile: 'Q1', group_name: 'Clinical AI', tags: 'ml', limitations: 'Single hospital sample' },
            { id: 2, title: 'Clinic Survey', journal: 'JMIR', year: '2024', doi: '', scimago_quartile: 'Q2', group_name: null, tags: '', limitations: 'Not explicitly reported in the available source.' },
          ],
        }),
      };
    }
    return { ok: true, status: 200, json: async () => ({}) };
  },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/js/app.js', 'utf8'), context);

(async () => {
  context.setAuthSession('tok_test', { id: 1, name: 'Dr. Priya', email: 'priya@lab.edu', plan: 'student' });
  await context.loadDashboard();
  const html = elements['dashboard-content'].innerHTML;
  assert(html.includes('Research Workflow Pipeline'), 'Missing workflow strip');
  assert(html.includes('Active Research Projects'), 'Missing projects card');
  assert(html.includes('Recent Matrix Entries'), 'Missing recent entries card');
  assert(html.includes('Plan &amp; Quota Usage'), 'Missing quota card');
  assert(html.includes('Library Quality &amp; Readiness'), 'Missing quality & readiness card');
  assert(html.includes('ungrouped paper'), 'Missing ungrouped reminder');
  assert(html.includes('quota-track'), 'Missing quota progress bars');
  context.switchTab('projects');
  assert(!elements['tab-table'].classList.contains('hidden'), 'switchTab("projects") should reveal combined tab-table');
  assert(!elements['project-cards-drawer'].classList.contains('hidden'), 'switchTab("projects") should open project details drawer');
  assert.strictEqual(elements['tab-table-btn'].className, 'nav-tab-active');
  console.log('DASHBOARD_VM_OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        proc = subprocess.run(["node", "-e", js_check], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Dashboard JS test failed:\nSTDOUT:{proc.stdout}\nSTDERR:{proc.stderr}")
        self.assertIn("DASHBOARD_VM_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()
