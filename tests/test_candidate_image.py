#!/usr/bin/env python3
import hashlib
import importlib.util
import json
import os
import stat
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "pocs/balena-actions-runner"
spec = importlib.util.spec_from_file_location(
    "candidate_image", RUNNER / "extract-candidate-image.py"
)
candidate_image = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate_image)


class CandidateImageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.archive = self.root / "artifact.zip"
        self.output = self.root / "balena.img"
        self.contents = b"candidate disk fixture"
        self.digest = hashlib.sha256(self.contents).hexdigest()

    def archive_members(self, members):
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name, contents in members:
                archive.writestr(name, contents)

    def test_extracts_only_the_image_with_matching_digest(self):
        self.archive_members([("balena.img", self.contents)])
        candidate_image.extract_candidate(self.archive, self.output, self.digest)
        self.assertEqual(self.output.read_bytes(), self.contents)

    def test_rejects_mismatched_hash_and_removes_partial_output(self):
        self.archive_members([("balena.img", self.contents)])
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            candidate_image.extract_candidate(self.archive, self.output, "0" * 64)
        self.assertFalse(self.output.exists())

    def test_rejects_invalid_digest_before_extracting(self):
        self.archive_members([("balena.img", self.contents)])
        with self.assertRaisesRegex(ValueError, "lowercase hexadecimal"):
            candidate_image.extract_candidate(self.archive, self.output, "bad")
        self.assertFalse(self.output.exists())

    def test_rejects_unexpected_or_extra_archive_members(self):
        for members in [
            [("../balena.img", self.contents)],
            [("balena.img", self.contents), ("extra", b"unexpected")],
        ]:
            with self.subTest(members=members):
                self.archive_members(members)
                with self.assertRaisesRegex(ValueError, "exactly one"):
                    candidate_image.extract_candidate(self.archive, self.output, self.digest)
                self.assertFalse(self.output.exists())

    def test_does_not_overwrite_existing_image(self):
        self.archive_members([("balena.img", self.contents)])
        self.output.write_bytes(b"existing")
        with self.assertRaises(FileExistsError):
            candidate_image.extract_candidate(self.archive, self.output, self.digest)
        self.assertEqual(self.output.read_bytes(), b"existing")

    def test_rejects_a_symlink_image(self):
        member = zipfile.ZipInfo("balena.img")
        member.create_system = 3
        member.external_attr = (stat.S_IFLNK | 0o777) << 16
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr(member, "target")
        with self.assertRaisesRegex(ValueError, "regular file"):
            candidate_image.extract_candidate(self.archive, self.output, self.digest)
        self.assertFalse(self.output.exists())


class CandidateWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.contents = b"candidate disk fixture"
        self.sha = "a" * 40
        self.digest = hashlib.sha256(self.contents).hexdigest()
        self.run_metadata = {
            "status": "completed",
            "conclusion": "success",
            "event": "pull_request",
            "head_repository": {"full_name": "test/repo"},
            "head_sha": self.sha,
            "workflow_id": 8,
        }
        (self.root / "fake-run.json").write_text(json.dumps(self.run_metadata))
        (self.root / "fake-artifacts.json").write_text(
            json.dumps({"artifacts": [{"id": 3, "name": "balena-os-candidate-x64", "expired": False}]})
        )
        with zipfile.ZipFile(self.root / "fake.zip", "w") as archive:
            archive.writestr("balena.img", self.contents)
        gh = self.root / "gh"
        gh.write_text(
            '#!/bin/sh\nset -eu\ncase "$*" in\n'
            '  "api repos/test/repo/actions/runs/42") cat "$RUNNER_TEMP/fake-run.json" ;;\n'
            '  "api --paginate repos/test/repo/actions/runs/42/artifacts?per_page=100") '
            'cat "$RUNNER_TEMP/fake-artifacts.json" ;;\n'
            '  "api repos/test/repo/actions/artifacts/3/zip") cat "$RUNNER_TEMP/fake.zip" ;;\n'
            '  *) echo "Unexpected gh request: $*" >&2; exit 1 ;;\nesac\n'
        )
        gh.chmod(0o755)
        self.env = {
            **os.environ,
            "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
            "RUNNER_TEMP": str(self.root),
            "GITHUB_OUTPUT": str(self.root / "output"),
            "GITHUB_REPOSITORY": "test/repo",
            "CANDIDATE_RUN_ID": "42",
            "CANDIDATE_HEAD_SHA": self.sha,
            "CANDIDATE_IMAGE_SHA256": self.digest,
            "CANDIDATE_OS_VERSION": "9.2.0",
        }

    def run_step(self, name):
        return subprocess.run(
            ["bash", str(RUNNER / name)], env=self.env, capture_output=True, text=True
        )

    def test_candidate_metadata_and_image_are_verified(self):
        select = self.run_step("select-image-source.sh")
        self.assertEqual(select.returncode, 0, select.stderr)
        self.assertIn("candidate=true", (self.root / "output").read_text())
        download = self.run_step("download-candidate.sh")
        self.assertEqual(download.returncode, 0, download.stderr)
        self.assertEqual((self.root / "balena.img").read_bytes(), self.contents)
        provenance = json.loads((self.root / "candidate-provenance.json").read_text())
        self.assertEqual(provenance["head_sha"], self.sha)
        self.assertEqual(provenance["image_sha256"], self.digest)
        self.assertEqual(provenance["os_version"], "9.2.0")

    def test_partial_inputs_do_not_fall_back_to_release(self):
        self.env["CANDIDATE_HEAD_SHA"] = ""
        result = self.run_step("select-image-source.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "output").exists())

    def test_fork_run_is_rejected(self):
        self.run_metadata["head_repository"]["full_name"] = "other/repo"
        (self.root / "fake-run.json").write_text(json.dumps(self.run_metadata))
        result = self.run_step("download-candidate.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "balena.img").exists())

    def test_incorrect_source_revision_is_rejected(self):
        self.run_metadata["head_sha"] = "b" * 40
        (self.root / "fake-run.json").write_text(json.dumps(self.run_metadata))
        result = self.run_step("download-candidate.sh")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / "balena.img").exists())

    def test_empty_inputs_select_the_released_baseline(self):
        for key in ("CANDIDATE_RUN_ID", "CANDIDATE_HEAD_SHA", "CANDIDATE_IMAGE_SHA256", "CANDIDATE_OS_VERSION"):
            self.env[key] = ""
        result = self.run_step("select-image-source.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.root / "output").read_text(), "candidate=false\nversion=9.1.2\n")


if __name__ == "__main__":
    unittest.main()
