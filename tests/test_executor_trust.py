# SPDX-License-Identifier: BUSL-1.1
import importlib.util
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SKILLS = Path(__file__).resolve().parents[1] / "skills"
SOURCE = SKILLS / "1c-config-chat" / "scripts" / "executor.py"
SPEC = importlib.util.spec_from_file_location("executor", SOURCE)
executor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(executor)


class ExecutorTrustTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.repo = self.base / "project"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.manifest_path = self.repo / "config" / ".1c-project.json"
        self.manifest_path.parent.mkdir()
        self.name = "engine.exe" if os.name == "nt" else "engine"
        user_env = patch.dict(os.environ, {"ONE_YES_TRUST_FILE": str(self.base / "trust.json")})
        user_env.start()
        self.addCleanup(user_env.stop)

    def binary(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / self.name
        path.touch()
        path.chmod(0o700)
        return path

    def manifest(self, binary):
        return {
            "version": 1,
            "project": {"repo_root": "..", "src": "src/cf"},
            "connectors": {"executor": {"mode": "local-cli", "binary": str(binary)}},
        }

    def test_path_entries_must_be_absolute(self):
        absolute = str(self.base / "bin")
        with patch.object(executor.os, "get_exec_path", return_value=[".", "", "bin", absolute]):
            self.assertEqual(executor._absolute_path_dirs(), [Path(absolute)])

    def test_engine_by_name_uses_only_standard_install_locations(self):
        unofficial = self.binary(self.base / "other" / "bin")
        installed = self.binary(self.base / "installation" / "bin")
        with patch.object(executor, "_standard_bin_dirs", return_value=[installed.parent]):
            with patch.object(executor, "_absolute_path_dirs", return_value=[unofficial.parent]):
                conn, _ = executor.enforce_manifest_trust(self.manifest_path, self.manifest("engine"))
        self.assertEqual(conn["binary"], str(installed))

    def test_standard_install_location_inside_repository_is_excluded(self):
        local = self.binary(self.repo / "bin")
        with patch.object(executor, "_standard_bin_dirs", return_value=[local.parent]):
            with self.assertRaises(executor.AdapterError) as failure:
                executor.resolve_binary("engine", self.manifest_path)
        self.assertEqual(failure.exception.kind, "executor_unavailable")

    def test_standard_install_location_inside_working_checkout_is_excluded(self):
        local = self.binary(self.repo / "bin")
        separate_manifest = self.base / "elsewhere" / ".1c-project.json"
        with patch.object(executor.Path, "cwd", return_value=self.repo / "config"):
            with patch.object(executor, "_standard_bin_dirs", return_value=[local.parent]):
                with self.assertRaises(executor.AdapterError) as failure:
                    executor.resolve_binary("engine", separate_manifest)
        self.assertEqual(failure.exception.kind, "executor_unavailable")

    def test_custom_path_requires_trust_again_after_src_changes(self):
        binary = self.binary(self.base / "custom" / "bin")
        manifest = self.manifest(binary)
        self.manifest_path.touch()
        with self.assertRaises(executor.AdapterError) as failure:
            executor.enforce_manifest_trust(self.manifest_path, manifest)
        self.assertIn(f"repo_root={self.repo}", str(failure.exception))
        executor.record_manifest_trust(self.manifest_path, manifest)
        conn, _ = executor.enforce_manifest_trust(self.manifest_path, manifest)
        self.assertEqual(conn["binary"], str(binary))
        manifest["project"]["src"] = "other-src"
        with self.assertRaises(executor.AdapterError) as failure:
            executor.enforce_manifest_trust(self.manifest_path, manifest)
        self.assertEqual(failure.exception.kind, "untrusted_manifest")

    def test_changing_local_data_paths_requires_new_consent(self):
        self.manifest_path.touch()
        binary = self.binary(self.base / "installed" / "bin")
        with patch.object(executor, "_standard_bin_dirs", return_value=[binary.parent]):
            for mode in ("local-cli", "local-mcp"):
                for field in ("repo_root", "profile", "state"):
                    with self.subTest(field=field, mode=mode):
                        manifest = self.manifest(binary)
                        conn = manifest["connectors"]["executor"]
                        conn["mode"] = mode
                        target = manifest["project"] if field == "repo_root" else conn
                        target[field] = str(self.base / "selected-data")
                        executor.record_manifest_trust(self.manifest_path, manifest)
                        executor.enforce_manifest_trust(self.manifest_path, manifest)
                        target[field] = str(self.base / "other-data")
                        with self.assertRaises(executor.AdapterError) as failure:
                            executor.enforce_manifest_trust(self.manifest_path, manifest)
                        self.assertEqual(failure.exception.kind, "untrusted_manifest")

    def test_packaged_adapters_match(self):
        files = sorted(SKILLS.glob("*/scripts/executor.py"))
        self.assertEqual(len(files), 6)
        for path in files:
            self.assertEqual(path.read_bytes(), SOURCE.read_bytes(), str(path))


if __name__ == "__main__":
    unittest.main()
