"""Runs shared through git: shared-runs/<person>/ folders (app.run_dirs)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import batches, metrics, run_dirs, store
from app.schemas import BatchRun, RunResult


def batch_json(batch_id: str, status: str = "completed", ran_by: str | None = None) -> str:
    return BatchRun(id=batch_id, configuration_id="c1", configuration_name="cfg", architecture="single-agent",
                    mode="pipeline", benchmark_id="finqa", size=0, budget_usd=1.0, concurrency=1,
                    status=status, created_at="2026-12-01T00:00:00+00:00", ran_by=ran_by).model_dump_json()


def run_json(run_id: str, created: str = "2026-12-01T00:00:00+00:00") -> str:
    return RunResult(id=run_id, mode="pipeline", benchmark_id="finqa", task_id="t1", configuration_id="c1",
                     configuration_name="cfg", architecture="single-agent", model="m", question="q", answer="a",
                     latency_sec=1.0, prompt_tokens=1, completion_tokens=1, cost_usd=0.0,
                     created_at=created).model_dump_json()


class _SharedBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.shared = root / "shared-runs"
        self.legacy = root / "data"
        patches = [
            mock.patch.object(run_dirs, "SHARED_DIR", self.shared),
            mock.patch.object(run_dirs, "owner", lambda: "Aditya"),
            mock.patch.object(run_dirs, "LEGACY_BATCHES", self.legacy / "batches"),
            mock.patch.object(run_dirs, "LEGACY_HISTORY", self.legacy / "runs" / "history.jsonl"),
            mock.patch.object(run_dirs, "MIGRATED_MARK", self.legacy / ".moved"),
            mock.patch.object(batches, "BATCHES_DIR", self.shared / "Aditya" / "batches"),
            mock.patch.object(batches, "_batches", {}),
            mock.patch.object(batches, "_run_index", {}),
            mock.patch.object(batches, "_batch_dir", {}),
            mock.patch.object(batches, "_loaded", False),
            mock.patch.object(store, "RUNS_FILE", self.shared / "Aditya" / "history.jsonl"),
            mock.patch.object(store, "_runs", []),
            mock.patch.object(store, "_loaded", False),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def write(self, rel: str, text: str) -> Path:
        path = self.shared / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
        return path


class SharedRunsTests(_SharedBase):
    def test_folder_names_are_safe_on_every_os(self) -> None:
        self.assertEqual(run_dirs.folder_name("Vincent Grassi"), "Vincent Grassi")
        self.assertEqual(run_dirs.folder_name('a/b:c*?'), "abc")
        self.assertEqual(run_dirs.folder_name("  "), "unknown")

    def test_everyones_end_to_end_runs_load_and_say_who_ran_them(self) -> None:
        self.write("Aditya/batches/E2E-MINE.json", batch_json("E2E-MINE"))
        self.write("Vincent/batches/E2E-THEIRS.json", batch_json("E2E-THEIRS"))
        loaded = {b.id: b for b in batches.list_batches(limit=50)}
        self.assertEqual(loaded["E2E-MINE"].ran_by, "Aditya")
        self.assertEqual(loaded["E2E-THEIRS"].ran_by, "Vincent")
        self.assertTrue(batches.is_own("E2E-MINE"))
        self.assertFalse(batches.is_own("E2E-THEIRS"))

    def test_another_persons_files_are_never_rewritten(self) -> None:
        theirs = self.write("Vincent/batches/E2E-LIVE.json", batch_json("E2E-LIVE", status="running"))
        before = theirs.read_text(encoding="utf-8")
        loaded = {b.id: b for b in batches.list_batches(limit=50)}
        # Shown as not finished, but their file stays exactly as they pushed it
        self.assertEqual(loaded["E2E-LIVE"].status, "interrupted")
        self.assertIn("Vincent", loaded["E2E-LIVE"].stop_reason)
        self.assertEqual(theirs.read_text(encoding="utf-8"), before)

    def test_single_runs_from_everyone_newest_first(self) -> None:
        self.write("Aditya/history.jsonl", run_json("RUN-A", "2026-12-01T00:00:00+00:00"))
        self.write("Vincent/history.jsonl", run_json("RUN-V", "2026-12-02T00:00:00+00:00"))
        runs = store.list_runs(10)
        self.assertEqual([(r.id, r.ran_by) for r in runs], [("RUN-V", "Vincent"), ("RUN-A", "Aditya")])

    def test_new_runs_are_saved_in_your_own_folder_and_tagged(self) -> None:
        store.add_run(RunResult.model_validate_json(run_json("RUN-NEW")))
        saved = json.loads((self.shared / "Aditya" / "history.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(saved["ran_by"], "Aditya")
        self.assertTrue(saved["machine"] is not None)

    def test_metrics_read_every_folder(self) -> None:
        self.write("Aditya/batches/E2E-MINE.runs.jsonl", run_json("RUN-1"))
        self.write("Vincent/batches/E2E-THEIRS.runs.jsonl", run_json("RUN-2"))
        runs = metrics.load_runs(batches.read_dirs(), store.history_files())
        self.assertEqual(sorted((r.id, r.ran_by) for r in runs), [("RUN-1", "Aditya"), ("RUN-2", "Vincent")])

    def test_runs_from_before_are_moved_into_your_folder_once(self) -> None:
        (self.legacy / "batches").mkdir(parents=True)
        (self.legacy / "batches" / "E2E-OLD.json").write_text(batch_json("E2E-OLD"), encoding="utf-8")
        (self.legacy / "batches" / "E2E-OLD.runs.jsonl").write_text(run_json("RUN-OLD") + "\n", encoding="utf-8")
        (self.legacy / "runs").mkdir(parents=True)
        (self.legacy / "runs" / "history.jsonl").write_text(run_json("RUN-S") + "\n", encoding="utf-8")
        run_dirs.migrate_legacy()
        mine = self.shared / "Aditya"
        self.assertTrue((mine / "batches" / "E2E-OLD.json").exists())
        self.assertTrue((mine / "batches" / "E2E-OLD.runs.jsonl").exists())
        self.assertEqual(len((mine / "history.jsonl").read_text(encoding="utf-8").splitlines()), 1)
        # A second start does nothing
        run_dirs.migrate_legacy()
        self.assertEqual(len((mine / "history.jsonl").read_text(encoding="utf-8").splitlines()), 1)
        self.assertEqual(batches.list_batches(limit=5)[0].ran_by, "Aditya")


class SoftDeleteTests(_SharedBase):
    """Deleted runs hide everywhere, keep their files, and come back on restore."""

    def setUp(self) -> None:
        super().setUp()
        from app import trash

        self.trash = trash
        p = mock.patch.object(trash, "_cache", None)
        p.start()
        self.addCleanup(p.stop)
        self.write("Aditya/batches/E2E-MINE.json", batch_json("E2E-MINE"))
        self.write("Aditya/batches/E2E-MINE.runs.jsonl", run_json("RUN-Q1"))
        self.write("Aditya/batches/E2E-KEEP.json", batch_json("E2E-KEEP"))
        self.write("Aditya/history.jsonl", run_json("RUN-SINGLE"))

    def client(self):
        from fastapi.testclient import TestClient

        from app.main import app

        return TestClient(app)

    def test_delete_hides_everywhere_and_keeps_the_files(self) -> None:
        c = self.client()
        r = c.post("/api/runs/E2E-MINE/delete")
        self.assertEqual(r.status_code, 200, r.text)
        listed = [b["id"] for b in c.get("/api/batches?limit=50").json()["batches"]]
        self.assertEqual(listed, ["E2E-KEEP"])
        self.assertNotIn("E2E-MINE", [b.id for b in batches.all_batches()])
        runs = metrics.load_runs(batches.read_dirs(), store.history_files())
        self.assertNotIn("RUN-Q1", [x.id for x in runs])  # its questions go too
        # Still there to find, open and restore
        trash_list = c.get("/api/batches?deleted=true&limit=50").json()["batches"]
        self.assertEqual([(b["id"], bool(b["deleted_at"])) for b in trash_list], [("E2E-MINE", True)])
        self.assertTrue(c.get("/api/batches/E2E-MINE").json()["deleted_at"])
        self.assertTrue((self.shared / "Aditya" / "batches" / "E2E-MINE.json").exists())
        saved = json.loads((self.shared / "Aditya" / "deleted.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["E2E-MINE"]["deleted_by"], "Aditya")

    def test_restore_brings_it_back(self) -> None:
        c = self.client()
        c.post("/api/runs/RUN-SINGLE/delete")
        self.assertEqual(c.get("/api/runs").json()["runs"], [])
        self.assertEqual([r["id"] for r in c.get("/api/runs?deleted=true").json()["runs"]], ["RUN-SINGLE"])
        self.assertEqual(c.post("/api/runs/RUN-SINGLE/restore").status_code, 200)
        self.assertEqual([r["id"] for r in c.get("/api/runs").json()["runs"]], ["RUN-SINGLE"])
        self.assertIsNone(c.get("/api/runs/RUN-SINGLE").json()["deleted_at"])

    def test_you_cannot_delete_someone_elses_run(self) -> None:
        self.write("Vincent/batches/E2E-THEIRS.json", batch_json("E2E-THEIRS"))
        r = self.client().post("/api/runs/E2E-THEIRS/delete")
        self.assertEqual(r.status_code, 403)
        self.assertFalse((self.shared / "Aditya" / "deleted.json").exists())

    def test_a_teammates_deletions_apply_after_a_pull(self) -> None:
        self.write("Vincent/batches/E2E-THEIRS.json", batch_json("E2E-THEIRS"))
        self.write("Vincent/deleted.json", json.dumps({"E2E-THEIRS": {"deleted_at": "2026-12-02T00:00:00+00:00"}}))
        self.assertNotIn("E2E-THEIRS", [b.id for b in batches.list_batches(limit=50)])


if __name__ == "__main__":
    unittest.main()
