import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import app.academic_api as academic_mod
import app.directory as dir_mod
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

    def test_recommended_sort_prioritizes_query_relevance_over_offtopic_quartile(self):
        on_topic = _make_paper(1, is_oa=True, year="2023", cited_by=18)
        on_topic["title"] = "Vision Transformers for Medical Imaging Triage"
        on_topic["abstract"] = "A transformer architecture for automated radiology triage in emergency departments."
        on_topic["topic"] = "Medical Imaging"

        off_topic = _make_paper(0, is_oa=True, year="2025", cited_by=250)
        off_topic["title"] = "Music During Medical Imaging Should Complement Brief Anxiety Triage"
        off_topic["abstract"] = "Acoustic interventions reduce patient anxiety during hospital imaging visits."
        off_topic["topic"] = "Patient Care"

        quality_map = {
            on_topic["title"]: _make_quality("Q2", scopus_indexed=True, score=62),
            off_topic["title"]: _make_quality("Q1", scopus_indexed=True, core_rank="A*", score=96),
        }

        def fake_search_papers(**kwargs):
            return {
                "provider": "crossref",
                "total": 2,
                "page": kwargs["page"],
                "per_page": kwargs["per_page"],
                "results": [off_topic, on_topic],
            }

        with patch.object(server_mod, "search_papers", side_effect=fake_search_papers), \
             patch.object(server_mod, "batch_fetch_openalex_sources", return_value={}), \
             patch.object(server_mod, "evaluate_paper_quality", side_effect=lambda p, oa_source_override=None: dict(quality_map[p["title"]])):
            resp = self.client.get(
                "/api/papers/search?q=transformer+medical+imaging+triage&sort_by=recommended&per_page=10&page=1"
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        titles = [item["paper"]["title"] for item in resp.json()["results"]]
        self.assertEqual(titles[0], "Vision Transformers for Medical Imaging Triage")

    def test_crossref_fallback_reranks_relevant_title_first(self):
        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.json.return_value = {
            "message": {
                "total-results": 2,
                "items": [
                    {
                        "title": ["Music During Medical Imaging Should Complement Brief Anxiety Triage"],
                        "DOI": "10.1000/offtopic",
                        "author": [{"given": "Ada", "family": "Lovelace"}],
                        "container-title": ["Radiology Review"],
                        "issued": {"date-parts": [[2024]]},
                        "abstract": "Hospital anxiety reduction before imaging.",
                        "is-referenced-by-count": 80,
                    },
                    {
                        "title": ["Transformers for Medical Imaging Triage in Acute Care"],
                        "DOI": "10.1000/ontopic",
                        "author": [{"given": "Alan", "family": "Turing"}],
                        "container-title": ["Medical AI Journal"],
                        "issued": {"date-parts": [[2024]]},
                        "abstract": "Vision transformer model trained on clinical triage scans.",
                        "is-referenced-by-count": 25,
                    },
                ],
            }
        }

        academic_mod._CACHE.clear()
        with patch.object(academic_mod.requests, "get", return_value=fake_response):
            res = academic_mod.search_crossref_works(
                "transformer medical imaging triage",
                sort_by="relevance",
                page=1,
                per_page=10,
            )

        self.assertEqual(len(res["results"]), 2)
        self.assertEqual(
            res["results"][0]["title"],
            "Transformers for Medical Imaging Triage in Acute Care",
        )

    def test_directory_papers_empty_numeric_params_and_multiword_match(self):
        remote_paper = _make_paper(101, is_oa=True, year="2024", cited_by=42)
        remote_paper["title"] = "Vision Transformers for Rapid Medical Imaging Triage"
        remote_paper["abstract"] = "Evaluated across emergency cohorts."
        remote_paper["doi"] = "10.1000/triage.2024"

        with patch.object(
            dir_mod,
            "search_papers",
            return_value={"provider": "openalex", "results": [remote_paper]},
        ):
            resp = self.client.get(
                "/papers?q=transformer+medical+imaging+triage&topic=&quartile=&core_rank=&year_from=&min_citations=&sort_by=citations"
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertIn("Vision Transformers for Rapid Medical Imaging Triage", resp.text)

    def test_frontend_initial_url_query_triggers_discover_search(self):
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
    style: {},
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
    scrollIntoView: () => {},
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
  'discover-filters-summary', 'discover-filters-reset-btn',
  'tab-discover', 'nav-btn-discover'
];
for (const id of ids) elements[id] = makeEl(id);
elements['filter-core-only'].checked = true;
elements['filter-quartile'].value = 'all';
elements['filter-sort'].value = 'recommended';
elements['filter-provider'].value = 'auto';

const fetchedUrls = [];
const context = {
  console,
  setTimeout,
  setImmediate,
  AbortController: class { constructor() { this.signal = { aborted: false }; } abort() { this.signal.aborted = true; } },
  URLSearchParams,
  document: {
    getElementById: (id) => elements[id] || null,
    querySelectorAll: () => [],
    addEventListener: () => {},
    documentElement: { classList: { contains: () => false, toggle: () => {} } },
  },
  window: {
    location: { search: '?tab=discover&q=hypertension', pathname: '/', hash: '' },
    history: { replaceState: () => {} },
    scrollTo: () => {},
  },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  lucide: { createIcons: () => {} },
  alert: () => {},
  fetch: (url) => {
    fetchedUrls.push(url);
    return Promise.resolve({
      ok: true,
      json: async () => ({
        success: true,
        provider: 'openalex',
        provider_total: 1,
        provider_total_is_filtered: true,
        candidate_pool_count: 1,
        filtered_candidate_count: 1,
        displayed_count: 1,
        has_post_filter: false,
        has_more: false,
        summary: { count: 1, q1: 1, q2: 0, q3: 0, q4: 0, scopus_active: 1, open_access: 1 },
        results: [],
      }),
    });
  },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('static/js/app.js', 'utf8'), context);

(async () => {
  await context.handleInitialUrlParams();
  assert.strictEqual(elements['discover-query-input'].value, 'hypertension');
  assert.ok(fetchedUrls.some(u => u.includes('/api/papers/search?') && u.includes('q=hypertension')));
})();
"""
        proc = subprocess.run(["node", "-e", js_harness], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")

    def test_relevance_sort_prioritizes_lexical_match_over_citations(self):
        exact = _make_paper(1, is_oa=True, year="2023", cited_by=12)
        exact["title"] = "Transformer Networks for Medical Imaging Triage"
        exact["abstract"] = "Triage workflow using vision transformers."

        loose = _make_paper(0, is_oa=True, year="2024", cited_by=900)
        loose["title"] = "Medical Practice and Emergency Care"
        loose["abstract"] = "Broad clinical review of hospital care."

        def fake_search_papers(**kwargs):
            return {
                "provider": "openalex",
                "total": 2,
                "page": kwargs["page"],
                "per_page": kwargs["per_page"],
                "results": [loose, exact],
            }

        with patch.object(server_mod, "search_papers", side_effect=fake_search_papers), \
             patch.object(server_mod, "batch_fetch_openalex_sources", return_value={}), \
             patch.object(server_mod, "evaluate_paper_quality", side_effect=lambda p, oa_source_override=None: _make_quality("Q1")):
            resp = self.client.get(
                "/api/papers/search?q=transformer+medical+imaging+triage&sort_by=relevance&per_page=10&page=1"
            )

        self.assertEqual(resp.status_code, 200, resp.text)
        titles = [item["paper"]["title"] for item in resp.json()["results"]]
        self.assertEqual(titles[0], "Transformer Networks for Medical Imaging Triage")

    def test_arxiv_search_reranks_relevant_title_first(self):
        atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
  <opensearch:totalResults>2</opensearch:totalResults>
  <entry>
    <id>http://arxiv.org/abs/2501.00001</id>
    <published>2025-01-02T00:00:00Z</published>
    <title>General Survey on Clinical Workflows</title>
    <summary>Mentions triage in one hospital case.</summary>
    <author><name>Ada Lovelace</name></author>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2501.00002</id>
    <published>2025-01-03T00:00:00Z</published>
    <title>Transformer Models for Medical Imaging Triage</title>
    <summary>Automated radiology triage using vision transformers.</summary>
    <author><name>Alan Turing</name></author>
  </entry>
</feed>"""
        fake_response = MagicMock()
        fake_response.status_code = 200
        fake_response.text = atom_xml

        academic_mod._CACHE.clear()
        with patch.object(academic_mod.requests, "get", return_value=fake_response):
            res = academic_mod.search_arxiv_works(
                "transformer medical imaging triage",
                sort_by="relevance",
                page=1,
                per_page=10,
            )

        self.assertEqual(len(res["results"]), 2)
        self.assertEqual(res["results"][0]["title"], "Transformer Models for Medical Imaging Triage")

    def test_venue_and_conference_searches_prioritize_title_and_acronym_matches(self):
        sci_resp = self.client.get("/api/venues/search?q=Science&limit=5").json()
        self.assertTrue(sci_resp["venues"])
        self.assertEqual(sci_resp["venues"][0]["title"], "Science")

        img_resp = self.client.get("/api/venues/search?q=Medical+Imaging&limit=5").json()
        self.assertTrue(img_resp["venues"])
        self.assertIn("medical imaging", img_resp["venues"][0]["title"].lower())

        chi_resp = self.client.get("/api/directory/conferences?q=CHI&per_page=5").json()
        self.assertTrue(chi_resp["conferences"])
        self.assertEqual((chi_resp["conferences"][0].get("acronym") or "").upper(), "CHI")

        multi_conf = self.client.get("/api/directory/conferences?q=neural+information&per_page=5").json()
        self.assertTrue(multi_conf["conferences"])
        self.assertTrue(any("neurips" in (c.get("acronym") or "").lower() for c in multi_conf["conferences"]))

    def test_landing_interactive_uses_single_workflow_search_bar_and_table_token_filter(self):
        landing_html = Path("static/landing.html").read_text(encoding="utf-8")
        self.assertIn('id="hero-paper-search-form"', landing_html)
        self.assertNotIn('id="hero-venue-search-form"', landing_html)
        self.assertNotIn('data-hero-filter=', landing_html)

        js_harness = r"""
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');

let lastNav = null;
const docListeners = {};
const landingForm = {
  listeners: {},
  addEventListener: function(evt, fn) { this.listeners[evt] = fn; },
};
const landingInput = { value: '  federated healthcare  ', focusCalled: false, focus: function() { this.focusCalled = true; } };

const landingCtx = {
  window: {
    location: { hash: '' },
    addEventListener: () => {},
    matchMedia: () => ({ matches: false }),
    set href(v) {},
  },
  localStorage: { getItem: () => null, setItem: () => {} },
  document: {
    documentElement: { classList: { contains: () => false, toggle: () => {} } },
    querySelector: () => null,
    querySelectorAll: () => [],
    addEventListener: (e, fn) => { docListeners[e] = fn; },
    getElementById: (id) => {
      if (id === 'hero-paper-search-form') return landingForm;
      if (id === 'hero-paper-query') return landingInput;
      return null;
    },
  },
};
Object.defineProperty(landingCtx.window.location, 'href', {
  set: (v) => { lastNav = v; },
  get: () => '',
});
landingCtx.window.encodeURIComponent = encodeURIComponent;
landingCtx.encodeURIComponent = encodeURIComponent;

vm.createContext(landingCtx);
vm.runInContext(fs.readFileSync('static/js/landing.js', 'utf8'), landingCtx);
assert.ok(typeof landingForm.listeners.submit === 'function');
landingForm.listeners.submit({ preventDefault: () => {} });
assert.strictEqual(lastNav, '/?tab=discover&q=federated%20healthcare');

// Also check saved matrix filterTable supports tokens split across title and methodology
const tableInput = { value: 'transformer cohorts' };
const tbody = { innerHTML: '' };
const countEl = { textContent: '' };
const stubEls = {
  'table-search-input': tableInput,
  'table-quartile-filter': { value: 'all' },
  'table-sort-select': { value: 'newest' },
  'literature-table-body': tbody,
  'table-row-count': countEl,
  'nav-count-badge': { textContent: '' },
  'kpi-saved-papers': { textContent: '' },
  'compare-selected-btn': { textContent: '', disabled: true },
  'compare-select-all': { checked: false },
};
const appCtx = {
  console,
  setTimeout,
  AbortController: class { constructor() { this.signal = {}; } abort() {} },
  document: {
    getElementById: (id) => stubEls[id] || null,
    addEventListener: () => {},
    documentElement: { classList: { contains: () => false, toggle: () => {} } },
  },
  window: {},
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
  lucide: { createIcons: () => {} },
};
vm.createContext(appCtx);
vm.runInContext(fs.readFileSync('static/js/app.js', 'utf8'), appCtx);
vm.runInContext(`authState.token = 'test-token'; papersCache = [
  { id: 1, title: 'Vision Transformer Review', author: 'A', journal: 'J', methodology: 'Evaluated on multi-site cohorts', scimago_quartile: 'Q1' },
  { id: 2, title: 'Unrelated Study', author: 'B', journal: 'J2', methodology: 'Single center', scimago_quartile: 'Q2' }
]; filterTable();`, appCtx);
assert.ok(tbody.innerHTML.includes('Vision Transformer Review'));
assert.ok(!tbody.innerHTML.includes('Unrelated Study'));
"""
        proc = subprocess.run(["node", "-e", js_harness], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Node harness failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")


if __name__ == "__main__":
    unittest.main()
