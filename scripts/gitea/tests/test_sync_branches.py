#!/usr/bin/env python3
"""Integration tests for the Gitea/GitHub fast-forward bridge."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "sync-branches.py"
SPEC = importlib.util.spec_from_file_location("sync_branches", SCRIPT)
sync_branches = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(sync_branches)


def git(*args: str, cwd: Path | None = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, text=True, capture_output=True, check=False
    )
    if result.returncode:
        raise AssertionError(f"git {' '.join(args[:2])} failed: {result.stderr}")
    return result.stdout.strip()


class SyncBranchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="gitea-sync-test-")
        self.root = Path(self.temp.name)
        self.gitea = self.root / "gitea.git"
        self.github = self.root / "github.git"
        self.work = self.root / "work"
        self.gh_work = self.root / "github-work"
        git("init", "--bare", "--initial-branch=main", str(self.gitea))
        git("init", "--bare", "--initial-branch=main", str(self.github))
        git("clone", str(self.gitea), str(self.work))
        git("config", "user.name", "Test User", cwd=self.work)
        git("config", "user.email", "test@example.invalid", cwd=self.work)
        (self.work / "README.md").write_text("base\n", encoding="utf-8")
        git("add", "README.md", cwd=self.work)
        git("commit", "-m", "base", cwd=self.work)
        git("push", "origin", "main", cwd=self.work)
        git("remote", "add", "github", str(self.github), cwd=self.work)
        git("push", "github", "main", cwd=self.work)
        git("clone", str(self.github), str(self.gh_work))
        git("config", "user.name", "Test User", cwd=self.gh_work)
        git("config", "user.email", "test@example.invalid", cwd=self.gh_work)
        self.base = git("rev-parse", "main", cwd=self.work)
        self.env = {
            "GITHUB_REMOTE_URL": str(self.github),
            "GITEA_REMOTE": "origin",
            "GITEA_REPOSITORY": "owner/project",
            "GITEA_SERVER_URL": "https://gitea.example.invalid",
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_github_askpass_matches_git_prompt_order(self) -> None:
        env, tempdir = sync_branches.askpass_environment(
            "https://github.com/mcgarrah/resume.git"
        )
        try:
            env["GITHUB_SYNC_TOKEN"] = "test-token-value"
            helper = env["GIT_ASKPASS"]
            username = subprocess.run(
                [helper, "Username for 'https://github.com':"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            password = subprocess.run(
                [helper, "Password for 'https://github.com':"],
                check=True,
                capture_output=True,
                text=True,
                env=env,
            )
            self.assertEqual(username.stdout.strip(), "x-access-token")
            self.assertEqual(password.stdout.strip(), "test-token-value")
        finally:
            tempdir.cleanup()

    def commit(self, repo: Path, name: str, content: str, message: str) -> str:
        (repo / name).write_text(content, encoding="utf-8")
        git("add", name, cwd=repo)
        git("commit", "-m", message, cwd=repo)
        return git("rev-parse", "HEAD", cwd=repo)

    def bridge(self) -> str:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            with contextlib.chdir(self.work), patch.dict(os.environ, self.env, clear=False):
                code = sync_branches.sync()
        self.assertEqual(code, 0)
        return output.getvalue()

    def remote_sha(self, remote: Path, ref: str) -> str | None:
        output = git("ls-remote", str(remote), ref)
        return output.split()[0] if output else None

    def test_gitea_fast_forward_is_pushed_to_github(self) -> None:
        local_tip = self.commit(self.work, "local.txt", "from gitea\n", "gitea change")
        git("push", "origin", "main", cwd=self.work)

        output = self.bridge()

        self.assertEqual(self.remote_sha(self.github, "refs/heads/main"), local_tip)
        self.assertIn("PUSHED Gitea fast-forward main to GitHub", output)

    def test_github_update_is_staged_for_gitea_review(self) -> None:
        upstream_tip = self.commit(self.gh_work, "upstream.txt", "from github\n", "github change")
        git("push", "origin", "main", cwd=self.gh_work)

        output = self.bridge()

        self.assertEqual(self.remote_sha(self.gitea, "refs/heads/main"), self.base)
        self.assertEqual(
            self.remote_sha(self.gitea, "refs/heads/sync/github/main"), upstream_tip
        )
        self.assertIn("REVIEW REQUIRED main", output)
        self.assertIn("OPEN GITEA PR", output)

    def test_divergence_never_changes_either_main_branch(self) -> None:
        gitea_tip = self.commit(self.work, "gitea.txt", "gitea\n", "gitea change")
        git("push", "origin", "main", cwd=self.work)
        github_tip = self.commit(self.gh_work, "github.txt", "github\n", "github change")
        git("push", "origin", "main", cwd=self.gh_work)

        output = self.bridge()

        self.assertEqual(self.remote_sha(self.gitea, "refs/heads/main"), gitea_tip)
        self.assertEqual(self.remote_sha(self.github, "refs/heads/main"), github_tip)
        self.assertEqual(
            self.remote_sha(self.gitea, "refs/heads/sync/github/main"), github_tip
        )
        self.assertIn("REVIEW REQUIRED main", output)

    def test_new_branch_is_copied_without_overwriting_existing_refs(self) -> None:
        git("checkout", "-b", "feature/new", cwd=self.gh_work)
        feature_tip = self.commit(self.gh_work, "feature.txt", "feature\n", "new feature")
        git("push", "origin", "feature/new", cwd=self.gh_work)

        output = self.bridge()

        self.assertEqual(
            self.remote_sha(self.gitea, "refs/heads/feature/new"), feature_tip
        )
        self.assertIn("COPIED GitHub-only branch feature/new to Gitea", output)

    def test_review_branch_advances_after_new_upstream_commit(self) -> None:
        first_tip = self.commit(self.gh_work, "first.txt", "first\n", "first upstream change")
        git("push", "origin", "main", cwd=self.gh_work)
        self.bridge()

        second_tip = self.commit(self.gh_work, "second.txt", "second\n", "second upstream change")
        git("push", "origin", "main", cwd=self.gh_work)
        output = self.bridge()

        self.assertNotEqual(first_tip, second_tip)
        self.assertEqual(
            self.remote_sha(self.gitea, "refs/heads/sync/github/main"), second_tip
        )
        self.assertIn("REVIEW REQUIRED main", output)

    def test_upstream_rewrite_does_not_rewrite_review_branch(self) -> None:
        old_upstream = self.commit(self.gh_work, "old.txt", "old\n", "old upstream")
        git("push", "origin", "main", cwd=self.gh_work)
        self.bridge()
        old_tip = git("rev-parse", "HEAD", cwd=self.gh_work)

        git("checkout", "--orphan", "rewritten", cwd=self.gh_work)
        git("rm", "-rf", ".", cwd=self.gh_work)
        rewritten_tip = self.commit(
            self.gh_work, "replacement.txt", "rewritten\n", "rewritten history"
        )
        git("push", "--force", "origin", "rewritten:main", cwd=self.gh_work)

        with contextlib.chdir(self.work), patch.dict(os.environ, self.env, clear=False):
            with self.assertRaises(sync_branches.SyncError):
                sync_branches.sync()

        self.assertEqual(
            self.remote_sha(self.gitea, "refs/heads/sync/github/main"), old_tip
        )
        self.assertEqual(self.remote_sha(self.gitea, "refs/heads/main"), self.base)
        self.assertNotEqual(old_upstream, rewritten_tip)

    def test_gitea_pr_is_created_when_review_branch_needs_reconciliation(self) -> None:
        with patch.object(
            sync_branches,
            "api_request",
            side_effect=[
                (200, []),
                (201, {"html_url": "https://gitea.example.invalid/owner/project/pulls/1"}),
            ],
        ) as request:
            result = sync_branches.ensure_pull_request(
                api_base="http://gitea.internal:3000/api/v1",
                token="test-token",
                repository="owner/project",
                base="main",
                head="sync/github/main",
                web_base="https://gitea.example.invalid",
            )

        self.assertEqual(result, "https://gitea.example.invalid/owner/project/pulls/1")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[0], "POST")
        self.assertEqual(request.call_args.args[2], "test-token")
        self.assertEqual(request.call_args.args[3]["head"], "sync/github/main")

    def test_existing_open_gitea_pr_is_reused(self) -> None:
        existing = {
            "html_url": "https://gitea.example.invalid/owner/project/pulls/3",
            "base": {"ref": "main"},
            "head": {
                "ref": "sync/github/main",
                "repo": {"full_name": "owner/project"},
            },
        }
        with patch.object(
            sync_branches, "api_request", return_value=(200, [existing])
        ) as request:
            result = sync_branches.ensure_pull_request(
                api_base="http://gitea.internal:3000/api/v1",
                token="test-token",
                repository="owner/project",
                base="main",
                head="sync/github/main",
                web_base="https://gitea.example.invalid",
            )

        self.assertEqual(result, existing["html_url"])
        request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
