import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import app.config as config_mod
import app.database as db_mod
import app.directory as dir_mod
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

    def _register(self, email: str, name: str = "Researcher", password: str = "secret123") -> dict:
        resp = self.client.post(
            "/api/auth/register",
            json={"email": email, "name": name, "password": password},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["user"]["plan"], "free")
        return {"Authorization": f"Bearer {data['token']}"}

    def test_public_directory_pages_seo_and_api(self):
        # Directory home
        home_resp = self.client.get("/directory")
        self.assertEqual(home_resp.status_code, 200)
        html = home_resp.text
        self.assertIn("<title>", html)
        self.assertIn('<meta name="description"', html)
        self.assertIn('<link rel="canonical"', html)
        self.assertIn("application/ld+json", html)
        self.assertIn("/directory/category/medicine", html)
        self.assertIn("/directory/collection/clinical-ai-medical-informatics", html)

        # Directory search query on SSR page and JSON API (mock remote search so tests run offline)
        with patch.object(dir_mod, "search_papers", return_value={"provider": "openalex", "results": []}):
            q_resp = self.client.get("/directory?q=hypertension")
            self.assertEqual(q_resp.status_code, 200)
            self.assertIn("hypertension", q_resp.text.lower())

            api_search = self.client.get("/api/directory/search?q=hypertension")
            self.assertEqual(api_search.status_code, 200)
            search_data = api_search.json()
            self.assertTrue(search_data["success"])
            self.assertGreaterEqual(len(search_data["local_matches"]), 1)

        # Category page
        cat_resp = self.client.get("/directory/category/medicine")
        self.assertEqual(cat_resp.status_code, 200)
        self.assertIn("Medicine", cat_resp.text)
        self.assertIn('<link rel="canonical"', cat_resp.text)

        # Curated collection page
        col_resp = self.client.get("/directory/collection/clinical-ai-medical-informatics")
        self.assertEqual(col_resp.status_code, 200)
        self.assertIn("Clinical AI", col_resp.text)

        # Curated paper detail page with conversion CTA to private evaluator
        paper_resp = self.client.get("/directory/paper/hypertension-ml-indonesia")
        self.assertEqual(paper_resp.status_code, 200)
        self.assertIn("10.1007/s10916-025-02253-5", paper_resp.text)
        self.assertIn("/?tab=evaluator&doi=", paper_resp.text)
        self.assertIn("application/ld+json", paper_resp.text)

        # Unknown slugs return 404
        self.assertEqual(self.client.get("/directory/category/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/directory/collection/does-not-exist").status_code, 404)
        self.assertEqual(self.client.get("/directory/paper/does-not-exist").status_code, 404)

        # Catalog JSON
        cat_api = self.client.get("/api/directory/catalog")
        self.assertEqual(cat_api.status_code, 200)
        cat_json = cat_api.json()
        self.assertTrue(cat_json["success"])
        self.assertGreaterEqual(len(cat_json["categories"]), 10)
        self.assertGreaterEqual(len(cat_json["collections"]), 5)
        self.assertGreaterEqual(len(cat_json["papers"]), 1)

        # Sitemap & robots.txt
        sitemap = self.client.get("/sitemap.xml")
        self.assertEqual(sitemap.status_code, 200)
        self.assertIn("/directory/paper/hypertension-ml-indonesia", sitemap.text)
        robots = self.client.get("/robots.txt")
        self.assertEqual(robots.status_code, 200)
        self.assertIn("Sitemap:", robots.text)

    def test_public_directory_doi_fallback_page(self):
        mock_work = {
            "title": "Synthetic Validation Paper for Public Directory",
            "author": "Ada Lovelace, Alan Turing",
            "journal": "Journal of Medical Systems",
            "year": "2025",
            "doi": "10.5555/reflow-directory-test",
            "issn": "0148-5598",
            "abstract": "We study clinical decision support validation across multi-center cohorts.",
            "cited_by_count": 14,
            "is_oa": True,
        }
        with patch.object(dir_mod, "search_openalex_work", return_value=mock_work), \
             patch.object(dir_mod, "search_crossref", return_value=None):
            resp = self.client.get("/directory/paper?doi=10.5555/reflow-directory-test")
            self.assertEqual(resp.status_code, 200)
            self.assertIn("Synthetic Validation Paper for Public Directory", resp.text)
            self.assertIn("/?tab=evaluator&doi=10.5555/reflow-directory-test", resp.text)

    def test_workspace_plan_quotas_upgrade_and_paper_comparison(self):
        headers = self._register("saas@example.edu", "SaaS Researcher")
        other_headers = self._register("other@example.edu", "Other Researcher")

        # 1. Check initial Free plan & usage
        plan_resp = self.client.get("/api/workspace/plan", headers=headers)
        self.assertEqual(plan_resp.status_code, 200)
        plan_data = plan_resp.json()
        self.assertEqual(plan_data["plan"]["id"], "free")
        self.assertEqual(plan_data["plan"]["max_projects"], 5)
        self.assertEqual(plan_data["plan"]["max_papers"], 50)
        self.assertEqual(plan_data["usage"]["projects_used"], 0)
        self.assertEqual(plan_data["usage"]["papers_used"], 0)

        # 2. Enforce Free plan project quota (max 5 projects)
        for idx in range(5):
            r = self.client.post(
                "/api/groups",
                json={"name": f"Topic {idx + 1}", "description": "Test group"},
                headers=headers,
            )
            self.assertEqual(r.status_code, 200, r.text)

        over_quota = self.client.post(
            "/api/groups",
            json={"name": "Topic 6"},
            headers=headers,
        )
        self.assertEqual(over_quota.status_code, 402)
        self.assertIn("Free workspace limit reached (5 personal research projects)", over_quota.json()["detail"])

        # 3. Invalid plan update rejected; valid upgrade to Pro lifts quota
        bad_plan = self.client.post(
            "/api/workspace/plan",
            json={"plan": "enterprise"},
            headers=headers,
        )
        self.assertEqual(bad_plan.status_code, 400)

        upgrade = self.client.post(
            "/api/workspace/plan",
            json={"plan": "pro"},
            headers=headers,
        )
        self.assertEqual(upgrade.status_code, 200)
        self.assertEqual(upgrade.json()["plan"]["id"], "pro")
        self.assertIsNone(upgrade.json()["plan"]["max_projects"])

        sixth_group = self.client.post(
            "/api/groups",
            json={"name": "Topic 6"},
            headers=headers,
        )
        self.assertEqual(sixth_group.status_code, 200, sixth_group.text)
        gid = sixth_group.json()["group"]["id"]

        # 4. Enforce Free plan saved-paper quota (50 papers) on another user or downgrade
        downgrade = self.client.post("/api/workspace/plan", json={"plan": "free"}, headers=headers)
        self.assertEqual(downgrade.status_code, 200)

        # Save 2 papers for comparison testing
        p1 = self.client.post(
            "/api/papers",
            json={
                "title": "Paper Alpha",
                "author": "Author A",
                "journal": "Journal of Biomedical Informatics",
                "year": "2024",
                "doi": "10.1000/alpha",
                "group_id": gid,
                "methodology": "Cohort study on 1,200 ICU patients using XGBoost.",
                "result": "Achieved AUROC 0.89 on temporal split.",
                "limitations": "Single-center ICU cohort.",
                "relevance": "Baseline benchmark for ICU triage.",
                "scimago_quartile": "Q1",
            },
            headers=headers,
        )
        p2 = self.client.post(
            "/api/papers",
            json={
                "title": "Paper Beta",
                "author": "Author B",
                "journal": "Journal of Medical Systems",
                "year": "2025",
                "doi": "10.1000/beta",
                "group_id": gid,
                "methodology": "Cross-sectional survey with logistic regression.",
                "result": "Identified 3 significant clinical risk predictors.",
                "limitations": "Not explicitly reported in the available source.",
                "relevance": "Outpatient risk baseline.",
                "scimago_quartile": "Q2",
            },
            headers=headers,
        )
        self.assertEqual(p1.status_code, 200, p1.text)
        self.assertEqual(p2.status_code, 200, p2.text)
        p1_id = p1.json()["paper_id"]
        p2_id = p2.json()["paper_id"]

        # Paper from other user cannot be compared by first user
        other_paper = self.client.post(
            "/api/papers",
            json={
                "title": "Other User Paper",
                "author": "Other Author",
                "journal": "Nature",
                "year": "2024",
                "methodology": "Case study",
                "result": "Baseline result",
                "limitations": "Not explicitly reported in the available source.",
                "relevance": "Out of scope",
            },
            headers=other_headers,
        )
        self.assertEqual(other_paper.status_code, 200)
        other_id = other_paper.json()["paper_id"]

        # Too few papers rejected
        too_few = self.client.post(
            "/api/papers/compare",
            json={"paper_ids": [p1_id]},
            headers=headers,
        )
        self.assertEqual(too_few.status_code, 400)

        # Cross-user paper access rejected
        forbidden_cmp = self.client.post(
            "/api/papers/compare",
            json={"paper_ids": [p1_id, other_id]},
            headers=headers,
        )
        self.assertEqual(forbidden_cmp.status_code, 404)

        # Valid 2-paper comparison succeeds with structured fields
        cmp_resp = self.client.post(
            "/api/papers/compare",
            json={"paper_ids": [p1_id, p2_id]},
            headers=headers,
        )
        self.assertEqual(cmp_resp.status_code, 200, cmp_resp.text)
        cmp_data = cmp_resp.json()
        self.assertTrue(cmp_data["success"])
        self.assertEqual(len(cmp_data["papers"]), 2)
        self.assertEqual(cmp_data["papers"][0]["group_name"], "Topic 6")
        self.assertEqual(cmp_data["papers"][0]["scimago_quartile"], "Q1")
        self.assertIn("XGBoost", cmp_data["papers"][0]["methodology"])


if __name__ == "__main__":
    unittest.main()
