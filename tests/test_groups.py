import csv
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from openpyxl import load_workbook

import app.config as config_mod
import app.database as db_mod
import app.server as server_mod


class ReviewGroupsTestCase(unittest.TestCase):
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
        return {"Authorization": f"Bearer {data['token']}"}

    def test_group_lifecycle_filtering_isolation_and_exports(self):
        headers_a = self._register("alice@example.edu", "Alice")
        headers_b = self._register("bob@example.edu", "Bob")

        # 1. Create two research topic groups for Alice
        r1 = self.client.post(
            "/api/groups",
            json={"name": "LLM Reasoning", "description": "Chain-of-thought and tool use"},
            headers=headers_a,
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        g_llm = r1.json()["group"]

        r2 = self.client.post(
            "/api/groups",
            json={"name": "Federated Learning", "description": "Privacy-preserving training"},
            headers=headers_a,
        )
        self.assertEqual(r2.status_code, 200, r2.text)
        g_fl = r2.json()["group"]

        # Duplicate case-insensitive name rejected
        dup = self.client.post(
            "/api/groups",
            json={"name": "llm reasoning"},
            headers=headers_a,
        )
        self.assertEqual(dup.status_code, 409)

        # Empty name rejected
        empty = self.client.post("/api/groups", json={"name": "   "}, headers=headers_a)
        self.assertEqual(empty.status_code, 400)

        # 2. Add papers across groups and ungrouped
        p1_resp = self.client.post(
            "/api/papers",
            json={
                "title": "Chain of Thought Prompting",
                "author": "Wei et al.",
                "journal": "NeurIPS",
                "year": "2022",
                "group_id": g_llm["id"],
            },
            headers=headers_a,
        )
        self.assertEqual(p1_resp.status_code, 200, p1_resp.text)
        p1_id = p1_resp.json()["paper_id"]

        p2_resp = self.client.post(
            "/api/papers",
            json={
                "title": "FedAvg Optimization",
                "author": "McMahan et al.",
                "journal": "AISTATS",
                "year": "2017",
                "group_id": g_fl["id"],
            },
            headers=headers_a,
        )
        self.assertEqual(p2_resp.status_code, 200, p2_resp.text)
        p2_id = p2_resp.json()["paper_id"]

        p3_resp = self.client.post(
            "/api/papers",
            json={
                "title": "General Survey Paper",
                "author": "Doe",
                "journal": "Nature",
                "year": "2024",
            },
            headers=headers_a,
        )
        self.assertEqual(p3_resp.status_code, 200, p3_resp.text)
        p3_id = p3_resp.json()["paper_id"]

        # Bob cannot assign Alice's group
        cross = self.client.post(
            "/api/papers",
            json={
                "title": "Cross Tenant Paper",
                "author": "Bob",
                "journal": "ICML",
                "year": "2025",
                "group_id": g_llm["id"],
            },
            headers=headers_b,
        )
        self.assertEqual(cross.status_code, 400)

        # 3. Verify group counts
        groups_list = self.client.get("/api/groups", headers=headers_a).json()
        self.assertEqual(groups_list["total_count"], 3)
        self.assertEqual(groups_list["ungrouped_count"], 1)
        counts_by_name = {g["name"]: g["paper_count"] for g in groups_list["groups"]}
        self.assertEqual(counts_by_name, {"Federated Learning": 1, "LLM Reasoning": 1})

        # Bob sees zero groups
        bob_groups = self.client.get("/api/groups", headers=headers_b).json()
        self.assertEqual(bob_groups["groups"], [])
        self.assertEqual(bob_groups["total_count"], 0)

        # 4. Filter papers by group and ungrouped
        llm_papers = self.client.get(f"/api/papers?group_id={g_llm['id']}", headers=headers_a).json()["papers"]
        self.assertEqual([p["id"] for p in llm_papers], [p1_id])
        self.assertEqual(llm_papers[0]["group_name"], "LLM Reasoning")

        ungrouped_papers = self.client.get("/api/papers?ungrouped=true", headers=headers_a).json()["papers"]
        self.assertEqual([p["id"] for p in ungrouped_papers], [p3_id])

        # Search matches group name too
        search_by_group = self.client.get("/api/papers?search=Federated", headers=headers_a).json()["papers"]
        self.assertEqual([p["id"] for p in search_by_group], [p2_id])

        # 5. Move paper p3 into LLM Reasoning, then move p2 to Ungrouped (null)
        mv1 = self.client.put(f"/api/papers/{p3_id}", json={"group_id": g_llm["id"]}, headers=headers_a)
        self.assertEqual(mv1.status_code, 200)
        mv2 = self.client.put(f"/api/papers/{p2_id}", json={"group_id": None}, headers=headers_a)
        self.assertEqual(mv2.status_code, 200)

        groups_after_move = self.client.get("/api/groups", headers=headers_a).json()
        counts_after_move = {g["name"]: g["paper_count"] for g in groups_after_move["groups"]}
        self.assertEqual(counts_after_move, {"Federated Learning": 0, "LLM Reasoning": 2})
        self.assertEqual(groups_after_move["ungrouped_count"], 1)

        # 6. Rename group
        upd = self.client.put(
            f"/api/groups/{g_llm['id']}",
            json={"name": "Reasoning & Agents", "description": "Updated scope"},
            headers=headers_a,
        )
        self.assertEqual(upd.status_code, 200)
        self.assertEqual(upd.json()["group"]["name"], "Reasoning & Agents")

        # 7. Export CSV, XLSX, Markdown for a specific group and all
        md_group = self.client.get(f"/api/export/markdown?group_id={g_llm['id']}", headers=headers_a)
        self.assertEqual(md_group.status_code, 200)
        self.assertTrue(md_group.text.startswith("**Topic Group:** Reasoning & Agents\n"))
        self.assertIn("| Title | Author | Journal | Year | Doi | Methodology | Result | Limitations | Relevance |", md_group.text)
        self.assertNotIn("| Topic Group |", md_group.text)
        self.assertNotIn("FedAvg Optimization", md_group.text)

        csv_group = self.client.get(f"/api/export/csv?group_id={g_llm['id']}", headers=headers_a)
        self.assertEqual(csv_group.status_code, 200)
        rows = list(csv.reader(io.StringIO(csv_group.text)))
        self.assertEqual(rows[0], ["Topic Group", "Reasoning & Agents"])
        self.assertEqual(rows[1], [])
        self.assertEqual(rows[2], [
            "Title", "Author", "Journal", "Year", "Doi",
            "Methodology", "Result", "Limitations", "Relevance",
        ])
        self.assertNotIn("Topic Group", rows[2])
        self.assertEqual(len(rows), 5)  # topic row + blank + 9-col header + 2 papers
        self.assertEqual(len(rows[3]), 9)

        xlsx_ungrouped = self.client.get("/api/export/xlsx?ungrouped=true", headers=headers_a)
        self.assertEqual(xlsx_ungrouped.status_code, 200)
        wb = load_workbook(io.BytesIO(xlsx_ungrouped.content))
        ws = wb.active
        self.assertEqual(ws.cell(1, 1).value, "Topic Group")
        self.assertEqual(ws.cell(1, 2).value, "Ungrouped")
        self.assertEqual(ws.max_column, 9)
        self.assertEqual(ws.cell(3, 1).value, "Title")
        self.assertEqual(ws.cell(3, 9).value, "Relevance")
        self.assertEqual(ws.max_row, 4)  # topic row + spacer + header + 1 ungrouped paper (p2)
        self.assertEqual(ws.cell(4, 1).value, "FedAvg Optimization")

        # Exporting all topics summarizes included groups at the top
        csv_all = self.client.get("/api/export/csv", headers=headers_a)
        self.assertEqual(csv_all.status_code, 200)
        all_rows = list(csv.reader(io.StringIO(csv_all.text)))
        self.assertEqual(all_rows[0][0], "Topic Group")
        self.assertIn("Reasoning & Agents", all_rows[0][1])
        self.assertIn("Ungrouped", all_rows[0][1])
        self.assertEqual(len(all_rows[2]), 9)

        # 8. Delete group moves papers to Ungrouped without deleting them
        del_resp = self.client.delete(f"/api/groups/{g_llm['id']}", headers=headers_a)
        self.assertEqual(del_resp.status_code, 200)
        all_after_del = self.client.get("/api/papers", headers=headers_a).json()["papers"]
        self.assertEqual(len(all_after_del), 3)
        self.assertTrue(all(p["group_id"] is None for p in all_after_del))

    def test_legacy_sqlite_migration_preserves_existing_papers(self):
        # Simulate pre-existing DB without review_groups or papers.group_id
        db_mod.DB_PATH.unlink(missing_ok=True)
        conn = sqlite3.connect(db_mod.DB_PATH)
        conn.execute("""
            CREATE TABLE papers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                title TEXT NOT NULL,
                author TEXT NOT NULL,
                journal TEXT NOT NULL,
                year TEXT NOT NULL
            )
        """)
        conn.execute(
            "INSERT INTO papers (user_id, title, author, journal, year) VALUES (1, 'Legacy', 'Auth', 'J', '2020')"
        )
        conn.commit()
        conn.close()

        db_mod.init_db()
        papers = db_mod.get_papers(user_id=1)
        self.assertEqual(len(papers), 1)
        self.assertEqual(papers[0]["title"], "Legacy")
        self.assertIsNone(papers[0]["group_id"])
        self.assertIsNone(papers[0]["group_name"])


if __name__ == "__main__":
    unittest.main()
