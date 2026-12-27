import json
import subprocess
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.server as server_mod


def _make_paper(idx: int, *, is_oa: bool = False, work_type: str = "article", year: str = "2023", cited_by: int = 10):
    return {
        "provider": "openalex",
        "title": f"Paper {idx}",
        "author": f"Author {idx}",
        "journal": f"Journal {idx}",
        "year": year,
        "doi": f"10.1000/test.{idx}",
        "issn": f"1000-{idx:04d}",
        "issn_list": [f"1000-{idx:04d}"],
        "abstract": "Machine learning prediction study.",
        "work_type": work_type,
        "cited_by_count": cited_by,
        "fwci": 1.5,
        "citation_percentile": 75.0,
        "is_in_top_1_percent": False,
        "is_in_top_10_percent": False,
        "is_retracted": False,
        "referenced_works_count": 20,
        "counts_by_year": [],
        "is_oa": is_oa,
        "oa_status": "gold" if is_oa else "closed",
        "oa_url": "",
        "pdf_url": "",
        "landing_url": "",
        "topic": "Hypertension",
        "subfield": "Cardiology",
        "field": "Medicine",
        "domain": "Health Sciences",
        "source_data": {"id": f"S{idx}", "display_name": f"Journal {idx}", "is_oa": is_oa},
    }


def _make_quality(quartile: str, *, scopus_indexed: bool = True, is_preprint: bool = False, core_rank: str = None, score: int = 75):
    return {
        "journal_name": "Mock Journal",
        "issn": "1234-5678",
        "publisher": "Mock Publisher",
        "is_preprint": is_preprint,
        "is_suspected_hijacked": False,
        "core_conference": {"rank": core_rank} if core_rank else None,
        "scopus": {"status": "Active" if scopus_indexed else "Not Indexed", "is_indexed": scopus_indexed, "discontinued": False},
        "web_of_science": {"status": "CWTS Core", "is_indexed": True, "listed_in": []},
        "scimago": {"status": quartile, "best_quartile": quartile, "categories": [], "areas": [], "history": {}},
        "venue_points_60": 45 if quartile == "Q1" else 25,
        "paper_impact": {"paper_points_40": 20, "citations_per_year": 5},
        "quality_score": score,
        "credibility_score": "Tier 1" if score >= 80 else "Tier 2",
        "credibility_badge": "success" if score >= 80 else "primary",
        "credibility_points": score,
        "recommendation": "Mock recommendation",
    }


class SearchStatisticsRegressionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(server_mod.app)

    def test_displayed_summary_matches_displayed_page_not_candidate_pool(self):
        # 35 candidates: 29 Scopus-active, 26 OA; only 20 displayed on page 1.
        # Ensure summary reflects only the 20 displayed papers.
        candidates = []
        quality_by_title = {}
        for i in range(35):
            is_oa = i < 26
            scopus_active = i < 29
            quartile = ["Q1", "Q2", "Q3", "Q4"][i % 4]
            # Give lower quality scores to first 20? No, keep deterministic so we can verify exact displayed items.
            p = _make_paper(i, is_oa=is_oa, cited_by=100 - i)
            candidates.append(p)
            quality_by_title[p["title"]] = _make_quality(
                quartile,
                scopus_indexed=scopus_active,
                score=85 if quartile == "Q1" else 60,
            )

        def fake_search_papers(**kwargs):
            return {
                "provider": "openalex",
                "total": 1200,
                "page": kwargs["page"],
                "per_page": kwargs["per_page"],
                "results": candidates,
            }

        def fake_eval(paper, oa_source_override=None):
            return dict(quality_by_title[paper["title"]])

        with patch.object(server_mod, "search_papers", side_effect=fake_search_papers), \
             patch.object(server_mod, "batch_fetch_openalex_sources", return_value={}), \
             patch.object(server_mod, "evaluate_paper_quality", side_effect=fake_eval):
            resp = self.client.get("/api/papers/search?q=hypertension+prediction+machine+learning&per_page=20&page=1")

        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["candidate_pool_count"], 35)
        self.assertEqual(data["filtered_candidate_count"], 35)
        self.assertEqual(data["displayed_count"], 20)
        self.assertEqual(len(data["results"]), 20)
        self.assertEqual(data["provider_total"], 1200)
        self.assertTrue(data["provider_total_is_filtered"])

        summary = data["summary"]
        self.assertEqual(summary["count"], 20)
        self.assertLessEqual(summary["scopus_active"], 20)
        self.assertLessEqual(summary["open_access"], 20)

        expected_scopus = sum(1 for item in data["results"] if item["quality"]["scopus"]["is_indexed"])
        expected_oa = sum(1 for item in data["results"] if item["paper"]["is_oa"])
        expected_q1 = sum(1 for item in data["results"] if item["quality"]["scimago"]["best_quartile"] == "Q1")
        expected_q2 = sum(1 for item in data["results"] if item["quality"]["scimago"]["best_quartile"] == "Q2")
        expected_q3 = sum(1 for item in data["results"] if item["quality"]["scimago"]["best_quartile"] == "Q3")
        expected_q4 = sum(1 for item in data["results"] if item["quality"]["scimago"]["best_quartile"] == "Q4")

        self.assertEqual(summary["scopus_active"], expected_scopus)
        self.assertEqual(summary["open_access"], expected_oa)
        self.assertEqual(summary["q1"], expected_q1)
        self.assertEqual(summary["q2"], expected_q2)
        self.assertEqual(summary["q3"], expected_q3)
        self.assertEqual(summary["q4"], expected_q4)
        self.assertEqual(summary["q1"] + summary["q2"] + summary["q3"] + summary["q4"] + summary["unranked"], 20)

    def test_q1_and_open_access_filter_excludes_q2_q3_q4_from_summary_and_marks_provider_unfiltered(self):
        # 35 OA candidates: 19 Q1, 8 Q2, 5 Q3, 3 Q4
        candidates = []
        quality_by_title = {}
        quartiles = (["Q1"] * 19) + (["Q2"] * 8) + (["Q3"] * 5) + (["Q4"] * 3)
        for i, q in enumerate(quartiles):
            p = _make_paper(i, is_oa=True, cited_by=50 - i)
            candidates.append(p)
            quality_by_title[p["title"]] = _make_quality(q, scopus_indexed=True, score=85 if q == "Q1" else 55)

        def fake_search_papers(**kwargs):
            return {
                "provider": "openalex",
                "total": 4500,
                "page": kwargs["page"],
                "per_page": kwargs["per_page"],
                "results": candidates,
            }

        with patch.object(server_mod, "search_papers", side_effect=fake_search_papers), \
             patch.object(server_mod, "batch_fetch_openalex_sources", return_value={}), \
             patch.object(server_mod, "evaluate_paper_quality", side_effect=lambda p, oa_source_override=None: dict(quality_by_title[p["title"]])):
            resp = self.client.get(
                "/api/papers/search?q=hypertension+prediction+machine+learning&quartile=Q1&open_access_only=true&per_page=20&page=1"
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["displayed_count"], 19)
        self.assertEqual(data["filtered_candidate_count"], 19)
        self.assertEqual(data["candidate_pool_count"], 35)
        self.assertEqual(data["provider_total"], 4500)
        self.assertFalse(data["provider_total_is_filtered"])
        self.assertTrue(data["has_post_filter"])

        summary = data["summary"]
        self.assertEqual(summary["count"], 19)
        self.assertEqual(summary["q1"], 19)
        self.assertEqual(summary["q2"], 0)
        self.assertEqual(summary["q3"], 0)
        self.assertEqual(summary["q4"], 0)
        self.assertEqual(summary["open_access"], 19)

    def test_two_page_window_pagination_does_not_skip_or_empty_out_on_25_results(self):
        candidates = [_make_paper(i, is_oa=(i % 2 == 0), cited_by=200 - i) for i in range(25)]

        def fake_search_papers(**kwargs):
            # Only page=1 of 40 should contain all 25; page=2 of 40 would be empty.
            if kwargs["page"] == 1:
                return {"provider": "openalex", "total": 25, "page": 1, "per_page": kwargs["per_page"], "results": candidates}
            return {"provider": "openalex", "total": 25, "page": kwargs["page"], "per_page": kwargs["per_page"], "results": []}

        with patch.object(server_mod, "search_papers", side_effect=fake_search_papers), \
             patch.object(server_mod, "batch_fetch_openalex_sources", return_value={}), \
             patch.object(server_mod, "evaluate_paper_quality", side_effect=lambda p, oa_source_override=None: _make_quality("Q1")):
            p1 = self.client.get("/api/papers/search?q=ml&sort_by=recommended&per_page=20&page=1").json()
            p2 = self.client.get("/api/papers/search?q=ml&sort_by=recommended&per_page=20&page=2").json()

        self.assertEqual(p1["displayed_count"], 20)
        self.assertTrue(p1["has_more"])
        self.assertEqual(p2["displayed_count"], 5)
        self.assertFalse(p2["has_more"])
        self.assertEqual(p2["summary"]["count"], 5)

        titles_p1 = [r["paper"]["title"] for r in p1["results"]]
        titles_p2 = [r["paper"]["title"] for r in p2["results"]]
        self.assertEqual(len(set(titles_p1 + titles_p2)), 25)

    def test_crossref_enforces_open_access_and_exclude_preprints_and_empty_results(self):
        candidates = [
            _make_paper(1, is_oa=True, work_type="article"),
            _make_paper(2, is_oa=False, work_type="article"),
            _make_paper(3, is_oa=True, work_type="preprint"),
        ]

        def fake_search_papers(**kwargs):
            return {"provider": "crossref", "total": 3, "page": kwargs["page"], "per_page": kwargs["per_page"], "results": candidates}

        def fake_eval(paper, oa_source_override=None):
            return _make_quality("Q2", is_preprint=(paper["work_type"] == "preprint"))

        with patch.object(server_mod, "search_papers", side_effect=fake_search_papers), \
             patch.object(server_mod, "batch_fetch_openalex_sources", return_value={}), \
             patch.object(server_mod, "evaluate_paper_quality", side_effect=fake_eval):
            resp = self.client.get(
                "/api/papers/search?q=ml&provider=crossref&open_access_only=true&exclude_preprints=true"
            ).json()
            empty_resp = self.client.get(
                "/api/papers/search?q=ml&provider=crossref&quartile=Q1"
            ).json()

        self.assertEqual(resp["displayed_count"], 1)
        self.assertEqual(resp["results"][0]["paper"]["title"], "Paper 1")
        self.assertEqual(resp["summary"]["open_access"], 1)
        self.assertEqual(resp["summary"]["preprints"], 0)
        self.assertFalse(resp["provider_total_is_filtered"])

        self.assertEqual(empty_resp["displayed_count"], 0)
        self.assertEqual(empty_resp["filtered_candidate_count"], 0)
        self.assertEqual(empty_resp["summary"]["count"], 0)
        self.assertEqual(empty_resp["summary"]["q1"], 0)
        self.assertEqual(empty_resp["summary"]["q2"], 0)
        self.assertEqual(empty_resp["summary"]["scopus_active"], 0)
        self.assertEqual(empty_resp["summary"]["open_access"], 0)
        self.assertFalse(empty_resp["has_more"])

    def test_frontend_summary_stale_prevention_and_empty_pagination(self):
        # Execute real static/js/app.js search functions in a lightweight Node VM harness
        js_harness = r"""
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
  };
}

const elements = {};
const ids = [
  'discover-query-input', 'discover-search-btn', 'discover-empty-state',
  'discover-summary-bar', 'discover-result-count', 'discover-provider-pill',
  'discover-scope-note', 'discover-summary-pills', 'discover-results-list',
  'discover-pagination', 'discover-loading', 'prev-page-btn', 'next-page-btn',
  'discover-page-info', 'filter-scopus-only', 'filter-oa-only', 'filter-no-preprints',
  'filter-core-only', 'filter-quartile', 'filter-sort', 'filter-provider',
  'filter-year-from', 'filter-year-to', 'discover-filters-badge',
  'discover-filters-summary', 'discover-filters-reset-btn'
];
for (const id of ids) elements[id] = makeEl(id);
elements['filter-core-only'].checked = true;
elements['filter-quartile'].value = 'all';
elements['filter-sort'].value = 'recommended';
elements['filter-provider'].value = 'auto';

let pendingRequests = [];
const context = {
  console,
  setTimeout,
  setImmediate,
  AbortController: class { constructor() { this.signal = { aborted: false }; } abort() { this.signal.aborted = true; } },
  URLSearchParams,
  document: {
    getElementById: (id) => elements[id] || null,
    addEventListener: () => {},
    documentElement: { classList: { contains: () => false, toggle: () => {} } },
  },
  window: { scrollTo: () => {} },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  lucide: { createIcons: () => {} },
  alert: () => {},
  fetch: (url, opts) => new Promise((resolve, reject) => {
    pendingRequests.push({ url, opts, resolve, reject });
  }),
};
vm.createContext(context);
const code = fs.readFileSync('static/js/app.js', 'utf8');
vm.runInContext(code, context);

(async () => {
  // 1. Start slow search (req 1), then supersede with fast search (req 2)
  elements['discover-query-input'].value = 'hypertension';
  const p1 = context.executePaperSearch();
  elements['filter-provider'].value = 'crossref';
  context.applyDiscoverFilters();

  assert.strictEqual(pendingRequests.length, 2);
  // Resolve req 2 first (empty results)
  pendingRequests[1].resolve({
    ok: true,
    json: async () => ({
      success: true,
      provider: 'crossref',
      provider_total: 500,
      provider_total_is_filtered: false,
      candidate_pool_count: 10,
      filtered_candidate_count: 0,
      displayed_count: 0,
      has_post_filter: true,
      has_more: false,
      summary: { count: 0, q1: 0, q2: 0, q3: 0, q4: 0, scopus_active: 0, open_access: 0 },
      results: [],
    }),
  });
  await new Promise(r => setImmediate(r));
  await new Promise(r => setImmediate(r));

  assert.strictEqual(elements['discover-result-count'].textContent, 'Showing 0 papers');
  assert.strictEqual(elements['discover-summary-pills'].innerHTML, '');
  assert.ok(elements['discover-scope-note'].textContent.includes('0 matched filters of 10 retrieved'));
  assert.ok(elements['discover-scope-note'].textContent.includes('unfiltered provider matches'));

  // Now resolve stale req 1 late — must NOT overwrite req 2's stats!
  pendingRequests[0].resolve({
    ok: true,
    json: async () => ({
      success: true,
      provider: 'openalex',
      provider_total: 999,
      provider_total_is_filtered: true,
      candidate_pool_count: 20,
      filtered_candidate_count: 20,
      displayed_count: 20,
      has_more: true,
      summary: { count: 20, q1: 10, q2: 5, q3: 3, q4: 2, scopus_active: 15, open_access: 12 },
      results: [{ paper: { title: 'Stale' }, quality: {} }],
    }),
  });
  await p1;

  assert.strictEqual(elements['discover-result-count'].textContent, 'Showing 0 papers');
  assert.strictEqual(elements['discover-summary-pills'].innerHTML, '');

  // 2. Empty page 2 keeps Previous enabled
  vm.runInContext('discoverState.page = 2;', context);
  context.renderDiscoverResults({
    success: true,
    provider: 'openalex',
    provider_total: 20,
    provider_total_is_filtered: true,
    candidate_pool_count: 0,
    filtered_candidate_count: 0,
    displayed_count: 0,
    has_more: false,
    summary: { count: 0, q1: 0, q2: 0, q3: 0, q4: 0, scopus_active: 0, open_access: 0 },
    results: [],
  });
  assert.strictEqual(elements['discover-pagination'].classList.contains('hidden'), false);
  assert.strictEqual(elements['prev-page-btn'].disabled, false);
  assert.strictEqual(elements['next-page-btn'].disabled, true);

  // 3. Reset filters with empty query clears stale stats
  elements['discover-query-input'].value = '';
  context.resetDiscoverFilters();
  assert.strictEqual(elements['discover-summary-bar'].classList.contains('hidden'), true);
  assert.strictEqual(elements['discover-summary-pills'].innerHTML, '');
  assert.strictEqual(elements['discover-empty-state'].classList.contains('hidden'), false);
})();
"""
        proc = subprocess.run(["node", "-e", js_harness], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
