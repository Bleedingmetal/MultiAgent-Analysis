"""Saved configurations shared through git: shared-runs/<name>/configurations/<id>.json."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app import configs, run_dirs


def config(cid="cfg-1", name="Chain v1"):
    return {"id": cid, "name": name, "version": 1, "architecture": "single-agent",
            "layers": [], "nodes": [{"id": "n1", "type": "model"}], "edges": []}


class ConfigsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for patch in (mock.patch.object(run_dirs, "SHARED_DIR", self.root),
                      mock.patch.object(run_dirs, "owner", return_value="Aditya")):
            patch.start()
            self.addCleanup(patch.stop)

    def put_for(self, person, data):
        path = self.root / person / "configurations" / f"{data['id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_saved_next_to_the_owners_runs_with_their_name(self) -> None:
        saved = configs.save("cfg-1", config())
        path = self.root / "Aditya" / "configurations" / "cfg-1.json"
        self.assertTrue(path.exists())
        self.assertEqual((saved["createdBy"], saved["mine"]), ("Aditya", True))
        # Who made it comes from the folder, so it is never written into the file
        self.assertNotIn("createdBy", json.loads(path.read_text(encoding="utf-8")))

    def test_everyones_configurations_are_listed_with_who_made_them(self) -> None:
        configs.save("cfg-1", config())
        self.put_for("Riley Ducharme", config("cfg-2", "Riley's router"))
        listed = {c["id"]: (c["createdBy"], c["mine"]) for c in configs.list_all()}
        self.assertEqual(listed, {"cfg-1": ("Aditya", True), "cfg-2": ("Riley Ducharme", False)})

    def test_only_the_creator_can_change_or_delete_one(self) -> None:
        self.put_for("Melina", config("cfg-3"))
        with self.assertRaises(configs.ConfigError) as changed:
            configs.save("cfg-3", config("cfg-3", "Mine now"))
        self.assertEqual(changed.exception.status, 403)
        with self.assertRaises(configs.ConfigError) as deleted:
            configs.delete("cfg-3")
        self.assertEqual(deleted.exception.status, 403)
        self.assertTrue((self.root / "Melina" / "configurations" / "cfg-3.json").exists())

    def test_own_configuration_can_be_updated_and_deleted(self) -> None:
        first = configs.save("cfg-1", config())
        second = configs.save("cfg-1", config(name="Chain v2"))
        self.assertEqual(configs.get("cfg-1")["name"], "Chain v2")
        self.assertEqual(second["createdAt"], first["createdAt"])
        configs.delete("cfg-1")
        self.assertIsNone(configs.get("cfg-1"))

    def test_bad_ids_and_bodies_are_refused(self) -> None:
        for bad in ("../escape", "a/b", ""):
            with self.assertRaises(configs.ConfigError):
                configs.save(bad, config(bad))
        with self.assertRaises(configs.ConfigError):
            configs.save("cfg-1", config("cfg-other"))
        with self.assertRaises(configs.ConfigError):
            configs.save("cfg-1", {"id": "cfg-1", "name": ""})


if __name__ == "__main__":
    unittest.main()
