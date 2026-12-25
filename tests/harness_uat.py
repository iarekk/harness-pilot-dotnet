"""Run against a committed candidate: python3 tests/harness_uat.py -v."""

import json
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
# Keep fixture Git commands independent of any caller's repository or config.
FIXTURE_ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
FIXTURE_ENV.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")


def run(directory, *argv, expected=0):
    result = subprocess.run(argv, cwd=directory, env=FIXTURE_ENV, capture_output=True, text=True)
    if result.returncode != expected:
        raise AssertionError(
            f"{argv!r} exited {result.returncode}, expected {expected}\n"
            f"{result.stdout}{result.stderr}"
        )
    return result


class HarnessAcceptance(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="dotnet-uat-")
        self.addCleanup(temporary.cleanup)
        self.repo = Path(temporary.name).resolve() / "project"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "UAT")
        self.git("config", "user.email", "uat@example.invalid")
        self.git("config", "core.excludesFile", os.devnull)
        self.git("config", "core.hooksPath", os.devnull)
        self.git("fetch", "-q", "--no-tags", str(ROOT), "HEAD")
        self.git("checkout", "-q", "-B", "main", "FETCH_HEAD")
        self.assertEqual(self.git("remote"), "")

    def git(self, *args, directory=None, expected=0):
        return run(directory or self.repo, "git", "--no-pager", *args, expected=expected).stdout.strip()

    def harness(self, *args, directory=None, expected=0):
        return run(
            directory or self.repo, sys.executable, ".harness/harness.py", *args, expected=expected
        )

    def ci(self, *args, expected=0):
        return run(self.repo, sys.executable, ".github/harness_ci.py", *args, expected=expected)

    def commit(self, message, directory=None):
        self.git("add", "-A", directory=directory)
        self.git("commit", "-qm", message, "--no-gpg-sign", directory=directory)

    def write_config(self, config):
        (self.repo / "harness.json").write_text(json.dumps(config) + "\n", encoding="utf-8")

    def test_task_record_privacy(self):
        self.assertEqual(self.git("ls-files", "--", ".harness/state", "tasks"), "")
        for record in self.git("ls-files", "--", ".harness/tasks").splitlines():
            parts = PurePosixPath(record).parts
            self.assertEqual(len(parts), 4, record)
            self.assertIn(parts[-1], {"BRIEF.md", "HANDOFF.md"})

        task = "uat-privacy"
        worktree = self.repo.parent / "task"
        self.git("worktree", "add", "-qb", "uat/privacy", str(worktree))
        self.harness("task", "new", task, "--title", "Synthetic acceptance task", directory=worktree)

        state = Path(".harness/state") / task
        self.assertTrue((self.repo / state / "task.json").is_file())
        self.assertFalse((worktree / state).exists())
        for name in ("evidence.json", "uat.json", "uat/example.log"):
            path = self.repo / state / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic\n", encoding="utf-8")
        for name in ("task.json", "evidence.json", "uat.json", "uat/example.log"):
            self.git("check-ignore", "-q", "--", str(state / name))

        self.git("add", "-A")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "")
        self.ci("--state")
        self.commit("Add public task documents", directory=worktree)
        self.assertEqual(
            self.git("diff", "--name-only", "HEAD^", "HEAD", directory=worktree).splitlines(),
            [f".harness/tasks/{task}/BRIEF.md", f".harness/tasks/{task}/HANDOFF.md"],
        )

        doctor = self.harness("doctor").stdout
        self.assertIn("[records] tracked task state: none", doctor)
        self.assertIn("[legacy] committed task records: none", doctor)
        task_record = str(state / "task.json")
        self.git("add", "-f", "--", task_record)
        self.assertIn(f"[records] tracked task state: {task_record}", self.harness("doctor", expected=1).stdout)
        self.git("restore", "--staged", "--", task_record)
        artifact = str(state / "uat/example.log")
        self.git("add", "-f", "--", artifact)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), artifact)
        self.assertIn("Tracked paths under .harness/state", self.ci("--state", expected=1).stderr)
        self.git("commit", "-qm", "Synthetic tracked artifact", "--no-gpg-sign")
        self.assertIn("Tracked paths under .harness/state", self.ci("--state", expected=1).stderr)

    def test_version_gate_uses_committed_snapshots(self):
        base = self.git("rev-parse", "HEAD")
        gate = ("--base", base)
        version_file = self.repo / "Directory.Build.props"
        version = ET.parse(version_file).findtext("./PropertyGroup/Version")
        major, minor, patch = version.split(".")
        next_version = f"{major}.{minor}.{int(patch) + 1}"

        self.git("checkout", "-qb", "docs-only", base)
        (self.repo / "docs/uat-probe.md").write_text("# UAT example\n", encoding="utf-8")
        self.commit("Documentation only")
        self.assertIn("no bump required", self.ci(*gate).stdout)

        self.git("checkout", "-qb", "source-change", base)
        with (self.repo / "Greeting.cs").open("a", encoding="utf-8") as greeting:
            greeting.write("\n// Synthetic source change for acceptance.\n")
        self.commit("Non-exempt source change")
        expected_error = f"need a version bump from {version}: Greeting.cs"
        self.assertIn(expected_error, self.ci(*gate, expected=1).stderr)

        version_file.write_bytes(version_file.read_bytes().replace(
            f"<Version>{version}</Version>".encode(), f"<Version>{next_version}</Version>".encode()
        ))
        (self.repo / "harness.json").write_text('{"version": false}\n', encoding="utf-8")
        self.assertIn(expected_error, self.ci(*gate, expected=1).stderr)

        self.git("restore", "--", "harness.json")
        self.commit("Bump patch version")
        self.assertIn(f"Version {version} -> {next_version} (patch)", self.ci(*gate).stdout)

    def test_established_policy_rejects_committed_changes(self):
        base = self.git("rev-parse", "HEAD")
        config = json.loads((self.repo / "harness.json").read_text(encoding="utf-8"))
        policy = config["version"]
        cases = (
            ("disabled", False, "must have a valid, enabled version policy"),
            ("repointed", {**policy, "files": [{**policy["files"][0], "path": "FreshVersion.props"}]},
             "version policy differs from the PR base"),
            ("exempt-all", {**policy, "exempt": ["*"]}, "version policy differs from the PR base"),
        )
        for name, changes, error in cases:
            with self.subTest(case=name):
                self.git("checkout", "-qb", name, base)
                (self.repo / "FreshVersion.props").write_bytes((self.repo / "Directory.Build.props").read_bytes())
                self.write_config({**config, "version": changes})
                self.commit(f"Try committed {name} policy")
                result = self.ci("--base", base, expected=1)
                self.assertIn(error, result.stderr)
                self.assertEqual(result.stdout, "")

    def test_initial_rollout_requires_valid_enabled_policy(self):
        config = json.loads((self.repo / "harness.json").read_text(encoding="utf-8"))
        version = config.pop("version")
        props = self.repo / "Directory.Build.props"
        contents = props.read_bytes()
        self.git("rm", "--", props.name)
        self.write_config(config)
        self.commit("Simulate base without a declared version")
        base = self.git("rev-parse", "HEAD")

        props.write_bytes(contents)
        for name, candidate in (("missing", config), ("disabled", {**config, "version": False}),
                                ("invalid", {**config, "version": {"files": []}})):
            with self.subTest(case=name):
                self.write_config(candidate)
                self.commit(f"Try {name} initial policy")
                result = self.ci("--base", base, expected=1)
                self.assertIn("must have a valid, enabled version policy", result.stderr)
                self.assertEqual(result.stdout, "")
        self.write_config({**config, "version": version})
        self.commit("Establish valid enabled policy")
        self.assertIn("no base version at the merge-base", self.ci("--base", base).stdout)

    def fixture_task(self, ident, status):
        branch = f"uat/{ident}"
        tree = Path(self.harness("worktree", "new", ident, "--branch", branch).stdout.strip())
        self.harness("task", "new", ident, "--title", "Synthetic cleanup task", directory=tree)
        self.commit("Add synthetic task documents", directory=tree)
        commit = self.git("rev-parse", "HEAD", directory=tree)
        state = self.repo / ".harness/state" / ident
        record = state / "task.json"
        data = json.loads(record.read_text(encoding="utf-8"))
        record.write_text(json.dumps({**data, "status": status}) + "\n", encoding="utf-8")
        (state / "probe.log").write_text("synthetic\n", encoding="utf-8")
        return tree, branch, commit, state

    def assert_retirement(self, fixture, *, keep_worktree=False, keep_branch=False, keep_record=False):
        tree, branch, commit, state = fixture
        self.assertEqual(tree.exists(), keep_worktree)
        self.assertEqual(state.exists(), keep_record)
        ref = self.git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}",
                       expected=0 if keep_branch else 1)
        if keep_branch:
            self.assertEqual(ref, commit)
        if keep_record:
            self.assertTrue((state / "task.json").is_file())
            self.assertEqual((state / "probe.log").read_text(encoding="utf-8"), "synthetic\n")

    def test_targeted_cleanup_defaults_and_flags(self):
        cases = (("default", (), False, False), ("branch", ("--keep-branch",), True, False),
                 ("record", ("--keep-record",), False, True))
        for name, flags, keep_branch, keep_record in cases:
            with self.subTest(case=name):
                ident = f"remove-{name}"
                fixture = self.fixture_task(ident, "abandoned")
                self.harness("worktree", "remove", ident, *flags)
                self.assert_retirement(fixture, keep_branch=keep_branch, keep_record=keep_record)

    def test_bulk_cleanup_defaults_and_flags(self):
        abandoned = self.fixture_task("bulk-abandoned", "abandoned")
        merged = self.fixture_task("bulk-merged", "merged")
        active = self.fixture_task("bulk-active", "in-progress")
        self.harness("worktree", "clean", "--keep-branch", "--keep-record")
        for finished in (abandoned, merged):
            self.assert_retirement(finished, keep_branch=True, keep_record=True)
        self.assert_retirement(active, keep_worktree=True, keep_branch=True, keep_record=True)

        fresh = self.fixture_task("bulk-finished", "abandoned")
        self.harness("worktree", "clean")
        for finished in (abandoned, merged, fresh):
            self.assert_retirement(finished)
        self.assert_retirement(active, keep_worktree=True, keep_branch=True, keep_record=True)

    def test_bulk_cleanup_skips_wrong_worktree_branch(self):
        ident = "bulk-foreign"
        foreign = self.fixture_task(ident, "abandoned")
        owned = self.fixture_task("bulk-owned", "merged")
        tree, branch, commit, state = foreign
        other_branch = "uat/unrelated"
        self.git("checkout", "-qb", other_branch, directory=tree)
        self.assertEqual(self.git("status", "--porcelain", directory=tree), "")
        record = (state / "task.json").read_bytes()

        result = self.harness("worktree", "clean")
        self.assertIn(f"Skipped {ident}: {tree} is not the task worktree on {branch}", result.stdout)
        self.assert_retirement(foreign, keep_worktree=True, keep_branch=True, keep_record=True)
        self.assertEqual(self.git("branch", "--show-current", directory=tree), other_branch)
        self.assertEqual(self.git("rev-parse", "HEAD", directory=tree), commit)
        self.assertEqual(self.git("status", "--porcelain", directory=tree), "")
        self.assertEqual((state / "task.json").read_bytes(), record)
        self.assert_retirement(owned)

    def test_in_pr_requires_current_acceptance_after_reverification(self):
        config = json.loads((self.repo / "harness.json").read_text(encoding="utf-8"))
        self.write_config({**config, "checks": [{"name": "fixture-check", "argv": [sys.executable, "-c", "pass"]}]})
        self.commit("Use a fast check for the lifecycle fixture")

        ident = "uat-freshness"
        tree = Path(self.harness("worktree", "new", ident, "--branch", f"uat/{ident}").stdout.strip())

        def cli(*args, expected=0):
            return self.harness(*args, directory=tree, expected=expected)

        cli("task", "new", ident, "--title", "Synthetic acceptance task", "--base", "main")
        self.commit("Add synthetic task documents", directory=tree)
        cli("task", "status", "in-progress")
        cli("verify", "--task", ident)
        cli("task", "status", "in-review")
        cli("task", "status", "in-uat")
        cli("task", "uat", "passed")
        cli("task", "status", "ready")

        state = self.repo / ".harness/state" / ident
        acceptance = (state / "uat.json").read_bytes()
        ready = (state / "task.json").read_bytes()
        # A version-exempt edit still changes the project inputs that acceptance covers.
        (tree / "docs/uat-probe.md").write_text("# Changed after acceptance\n", encoding="utf-8")
        self.commit("Change a project input after acceptance", directory=tree)
        self.assertIn("[fixture-check] PASS", cli("verify", "--task", ident).stdout)
        self.assertEqual((state / "uat.json").read_bytes(), acceptance)
        refused = cli("task", "status", "in-pr", expected=2)
        self.assertIn(f"The acceptance result for {ident} is missing or stale", refused.stderr)
        self.assertIn("return to in-progress and repeat verification, review and acceptance", refused.stderr)
        self.assertEqual((state / "task.json").read_bytes(), ready)

        cli("task", "status", "in-progress")
        cli("verify", "--task", ident)
        cli("task", "status", "in-review")
        cli("task", "status", "in-uat")
        cli("task", "uat", "passed")
        cli("task", "status", "ready")
        self.assertIn("ready -> in-pr", cli("task", "status", "in-pr").stdout)


if __name__ == "__main__":
    unittest.main()
