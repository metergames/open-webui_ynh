import json
import os
import tarfile
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import check
import manifest
import publish
import report
import resolution
from source import Snapshot, inspect

DIGEST = "d" * 64
ORIGINAL = manifest.MANIFEST.read_text()
CURRENT, SHA = manifest.validate(ORIGINAL)
NEXT = f"{manifest.number(CURRENT)[0]+1}.0.0"
LATER = NEXT[:-1] + "1"


class ReleaseTests(unittest.TestCase):
    def test_stable_numeric_order(self):
        def release(tag, draft=False, pre=False):
            return {"tag_name": tag, "draft": draft, "prerelease": pre}
        self.assertEqual(check.newest([release("v0.10.0"), release("v0.9.9"), release("v1.0.0-rc1"),
                                       release("v2.0.0", True), release("v3.0.0", pre=True),
                                       release("v4.0.0\nbad")]), "0.10.0")
        self.assertIsNone(check.newest([]))

    def test_no_update_without_network(self):
        for candidate in (None, "0.0.1", CURRENT):
            self.assertIsNone(check.compare(None, candidate))

    def test_manifest(self):
        new = manifest.update(ORIGINAL, NEXT, DIGEST)
        self.assertEqual(manifest.validate(new), (NEXT, DIGEST))
        self.assertIn(f'version = "{NEXT}~ynh1"', new)
        self.assertEqual(sum(a != b for a, b in zip(ORIGINAL.splitlines(), new.splitlines())), 3)
        for version in (CURRENT, "0.0.1", "../x", "1.0.0b1"):
            with self.assertRaises(ValueError):
                manifest.update(ORIGINAL, version, DIGEST)
        for bad in (ORIGINAL.replace(SHA, "short"), ORIGINAL.replace("github.com", "example.org")):
            with self.assertRaises(ValueError):
                manifest.validate(bad)

    def test_pypi(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            path = folder / f"{NEXT}.json"
            data = {"info": {"name": "open-webui", "version": NEXT},
                    "urls": [{"yanked": True, "packagetype": "bdist_wheel"}]}
            path.write_text(json.dumps(data))
            self.assertIsNone(check.compare(folder, NEXT, True))
            data["info"]["version"] = CURRENT
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                check.metadata(folder, NEXT, True)

    @patch("check.metadata", return_value={"requires_python": ">=3.11"})
    def test_bad_baseline_hash(self, _):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / f"{CURRENT}.tar.gz").write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "does not match"):
                check.compare(folder, NEXT, True)

    def test_archive_layout(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "unsafe.tar.gz"
            with tarfile.open(path, "w:gz") as tar:
                tar.addfile(tarfile.TarInfo(f"open-webui-{NEXT}/../unsafe"), BytesIO())
            with self.assertRaisesRegex(ValueError, "archive layout"):
                inspect(path, NEXT, set())

    def test_defaults_aliases_and_renames(self):
        a, b = Snapshot(CURRENT), Snapshot(NEXT)
        a.examine("backend/other.py", "A = os.getenv('OLD', '1')\nB = os.environ.get('B', '2')")
        b.examine("backend/other.py", "A = os.environ['NEW']\nB = os.environ.get('B', '3')")
        self.assertEqual(report.delta(a.reads, b.reads), ({"NEW"}, {"OLD"}, {"B"}))
        self.assertEqual(report.renames(a, b), {"OLD -> NEW"})
        self.assertEqual(report.delta(a.defaults, b.defaults)[2], {"B"})
        b.examine("backend/config.py", "C = os.getenv('EMBEDDING_ENGINE', os.getenv('RAG_EMBEDDING_ENGINE'))")
        self.assertEqual(b.fallbacks["RAG_EMBEDDING_ENGINE"], "EMBEDDING_ENGINE")
        b.examine("backend/broken.py", "if")
        self.assertTrue(b.skipped)

    def test_dependencies_and_python(self):
        old = report.dependencies(["A==1", "test-lib==1", "old"])
        new = report.dependencies(["A==2", "test-lib==1", "new"])
        self.assertEqual(report.delta(old, new), ({"new"}, {"old"}, {"a"}))
        self.assertEqual(report.support({"requires-python": ">=3.11"}, {"requires_python": "<3.13.0a1"}),
                         {"3.11": True, "3.12": True, "3.13": False})


class CandidateTests(unittest.TestCase):
    def test_drift_and_downgrade(self):
        pending = manifest.update(ORIGINAL, LATER, DIGEST)
        for text, version in [(pending, NEXT), (pending, LATER), (pending + "# human edit", LATER)]:
            with self.assertRaises(ValueError):
                publish.needs_commit(ORIGINAL, text, version, "a" * 64)

    def test_template(self):
        body = publish.body(CURRENT, NEXT, "report")
        template = Path(".github/PULL_REQUEST_TEMPLATE.md").read_text()
        for prefix in ("## ", "- [ ]"):
            self.assertEqual([s for s in body.splitlines() if s.startswith(prefix)],
                             [s for s in template.splitlines() if s.startswith(prefix)])
        self.assertNotIn("<!--", body)
        self.assertNotIn("!testme", body)
        self.assertIn("## Automatic tests\n\nreport", body)
        self.assertIn(f"/releases/tag/v{NEXT}", body)
        marked = body.replace("- [ ] Code", "- [x] Code")
        self.assertEqual(publish.body(CURRENT, NEXT, "report", marked), marked)

    @patch("resolution.subprocess.run")
    def test_resolution_includes_failures(self, run):
        def resolve(cmd, **kwargs):
            self.assertIn("--no-build", cmd)
            self.assertNotIn("GH_TOKEN", kwargs["env"])
            if "3.11" in cmd:
                Path(cmd[-1]).write_text(f"open-webui=={NEXT}\nnvidia-test==1\nother==1\n")
                return type("Result", (), {"returncode": 0})
            return type("Result", (), {"returncode": 1, "stderr": "unavailable"})
        run.side_effect = resolve
        result, details = resolution.resolve(NEXT, "uv")
        self.assertIn("PASS 3.11 (1 GPU packages)", result)
        self.assertIn("FAIL 3.12", result)
        self.assertIn("unavailable", details)

    @patch("publish.api")
    def test_closed_or_manual_candidate(self, api):
        base = {"object": {"sha": publish.git("rev-parse", "HEAD")}}
        api.side_effect = [base, [{"title": f"Bump Open WebUI to v{NEXT}", "state": "closed", "merged_at": None}]]
        publish.publish(NEXT, DIGEST, "Review")
        self.assertEqual(api.call_count, 2)
        api.side_effect = [base, [{"state": "open", "user": {"login": "human"}}]]
        with self.assertRaisesRegex(ValueError, "manual control"):
            publish.publish(NEXT, DIGEST, "Review")

    @patch("publish.api", return_value={"object": {"sha": "stale"}})
    def test_stale_default_branch(self, api):
        with self.assertRaisesRegex(ValueError, "Stale run"):
            publish.publish(NEXT, DIGEST, "Review")
        api.assert_called_once()

    def test_local_push_retry_and_update(self):
        # Exercise real Git operations only inside a new temporary repository.
        git = publish.git
        template = Path(".github/PULL_REQUEST_TEMPLATE.md")
        contents = template.read_bytes()
        with tempfile.TemporaryDirectory() as tmp, patch("publish.api") as api:
            try:
                previous = Path.cwd()
                os.chdir(tmp)
                git("init", "-q", "-b", "main")
                git("config", "core.autocrlf", "false")
                git("init", "--bare", "-q", "remote.git")
                git("remote", "add", "origin", str(Path("remote.git").resolve()))
                template.parent.mkdir()
                template.write_bytes(contents)
                manifest.MANIFEST.write_bytes(ORIGINAL.encode())
                git("add", "manifest.toml")
                git("-c", "user.name=Local", "-c", "user.email=test@example.org",
                    "-c", "commit.gpgsign=false", "commit", "-qm", "baseline")
                base = {"object": {"sha": git("rev-parse", "HEAD")}}
                api.side_effect = [base, [], [], {}]
                publish.publish(NEXT, DIGEST, "Review")
                pr = dict(api.call_args.kwargs)
                self.assertTrue(pr["draft"])
                ref = "refs/heads/" + publish.BRANCH
                tip = git("rev-parse", "origin/" + publish.BRANCH)
                refs = [{"ref": ref, "object": {"sha": tip}}]
                pr.update(number=1, user={"login": publish.BOT}, state="open",
                          head={"repo": {"full_name": manifest.FORK}, "sha": tip}, base={"ref": "main"})
                for version in (NEXT, LATER):
                    git("restore", "--source=HEAD", "--staged", "--worktree", "manifest.toml")
                    api.side_effect = [base, [pr], refs] + ([{}] if version == LATER else [])
                    publish.publish(version, DIGEST, "Review")
                    latest = git("rev-parse", "origin/" + publish.BRANCH)
                    self.assertEqual(latest == tip, version == NEXT)
                self.assertEqual(api.call_args.args, ("pulls/1", "PATCH"))
                self.assertEqual(git("rev-parse", latest + "^"), tip)
                self.assertIn(LATER, git("show", latest + ":manifest.toml"))

                # A workflow edit alone must not move the candidate.
                git("restore", "--source=HEAD", "--staged", "--worktree", "manifest.toml")
                pr.update(api.call_args.kwargs)
                pr["head"]["sha"] = refs[0]["object"]["sha"] = latest
                def commit_base(path, value):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(value)
                    git("add", str(path))
                    git("-c", "user.name=Local", "-c", "user.email=test@example.org",
                        "-c", "commit.gpgsign=false", "commit", "-qm", "maintain package")
                    base["object"]["sha"] = git("rev-parse", "HEAD")

                commit_base(Path(".github/README.md"), "Workflow notes")
                api.side_effect = [base, [pr], refs]
                publish.publish(LATER, DIGEST, "Review")
                self.assertEqual(git("rev-parse", "origin/" + publish.BRANCH), latest)

                # Pick up the package fix once, retaining both parents and the PR.
                commit_base(Path("scripts/restore"), "restore logs first")
                pr["body"] = pr["body"].replace("- [ ]", "- [x]")
                api.side_effect = [base, [pr], refs, {}]
                publish.publish(LATER, DIGEST, "Review")
                refreshed = git("rev-parse", "origin/" + publish.BRANCH)
                self.assertEqual(git("rev-parse", refreshed + "^1"), latest)
                self.assertEqual(git("rev-parse", refreshed + "^2"), base["object"]["sha"])
                self.assertEqual(git("diff", "--name-only", "HEAD", refreshed), "manifest.toml")
                self.assertEqual(api.call_args.args, ("pulls/1", "PATCH"))
                self.assertNotIn("- [x]", api.call_args.kwargs["body"])

                git("restore", "--source=HEAD", "--staged", "--worktree", "manifest.toml")
                pr.update(api.call_args.kwargs)
                pr["head"]["sha"] = refs[0]["object"]["sha"] = refreshed
                api.side_effect = [base, [pr], refs]
                publish.publish(LATER, DIGEST, "Review")
                self.assertEqual(git("rev-parse", "origin/" + publish.BRANCH), refreshed)
            finally:
                os.chdir(previous)
