#!/usr/bin/env python3
"""Deterministic fetch retry tests; no network or real backoff waits."""
import contextlib
import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "sync_retry", Path(__file__).resolve().parents[1] / "sync-branches.py"
)
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


class FetchRetryTests(unittest.TestCase):
    def fetch(self):
        bridge.fetch_refs("https://github.com/owner/project.git", "sync-github", env={"TEST": "1"})

    def test_transient_diagnostics(self):
        for message in (
            "Failed to connect to github.com port 443 after 53 ms: Could not connect to server",
            "The requested URL returned error: 503",
            "RPC failed; HTTP 502 curl 22",
            "HTTP/2 504", "HTTP code = 429", "returned error: 408", "returned error: 500",
            "Could not resolve host: github.com", "Could not resolve proxy: proxy",
            "Operation timed out", "Connection reset by peer", "Connection refused",
            "Empty reply from server", "early EOF", "SSL_ERROR_SYSCALL",
        ):
            with self.subTest(message=message):
                self.assertTrue(bridge.transient_fetch_error(message))

    def test_permanent_errors_are_not_retried(self):
        for message in (
            "Authentication failed", "could not read Username", "Permission denied",
            "returned error: 401", "returned error: 403", "HTTP 404", "HTTP/2 403",
            "repository not found", "SSL certificate problem: unable to get local issuer certificate",
            "server certificate verification failed", "certificate verify failed",
            "couldn't find remote ref main", "non-fast-forward", "protected branch",
            "unknown error", "Authentication failed; connection reset",
            "returned error: 403; returned error: 503",
        ):
            with self.subTest(message=message):
                self.assertFalse(bridge.transient_fetch_error(message))

    def test_success_does_not_wait(self):
        with patch.object(bridge, "run_git", return_value="") as run, patch.object(bridge.time, "sleep") as sleep:
            self.fetch()
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()

    def test_recovers_on_second_or_third_attempt(self):
        failure = bridge.SyncError("returned error: 503")
        for failures in (1, 2):
            with self.subTest(failures=failures), patch.object(bridge, "run_git", side_effect=[failure] * failures + [""]) as run, patch.object(bridge.time, "sleep") as sleep, contextlib.redirect_stderr(io.StringIO()) as log:
                self.fetch()
                self.assertEqual(run.call_count, failures + 1)
                self.assertEqual([c.args[0] for c in sleep.call_args_list], [15, 30][:failures])
                self.assertEqual(log.getvalue().count("RETRY fetch"), failures)
                self.assertNotIn("https://", log.getvalue())
                for call in run.call_args_list:
                    self.assertEqual(call.args[0][0], "fetch")
                    self.assertEqual(call.kwargs["env"], {"TEST": "1"})

    def test_exhaustion_propagates_original_error_after_three_attempts(self):
        failure = bridge.SyncError("Failed to connect to github.com port 443")
        with patch.object(bridge, "run_git", side_effect=failure) as run, patch.object(bridge.time, "sleep") as sleep, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(bridge.SyncError) as raised:
                self.fetch()
        self.assertIs(raised.exception, failure)
        self.assertEqual(run.call_count, 3)
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [15, 30])

    def test_permanent_fetch_error_fails_immediately(self):
        with patch.object(bridge, "run_git", side_effect=bridge.SyncError("returned error: 403")) as run, patch.object(bridge.time, "sleep") as sleep:
            with self.assertRaises(bridge.SyncError):
                self.fetch()
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()

    def test_gitea_fetch_also_retries(self):
        with patch.object(bridge, "run_git", side_effect=[bridge.SyncError("returned error: 502"), ""]) as run, patch.object(bridge.time, "sleep") as sleep, contextlib.redirect_stderr(io.StringIO()):
            bridge.fetch_refs("https://gitea.example.invalid/repo.git", "sync-gitea")
        self.assertEqual(run.call_count, 2)
        sleep.assert_called_once_with(15)

    def test_push_is_never_replayed(self):
        with patch.object(bridge, "run_git", side_effect=bridge.SyncError("returned error: 503")) as run, patch.object(bridge.time, "sleep") as sleep:
            with self.assertRaises(bridge.SyncError):
                bridge.push_ref("https://github.com/owner/project.git", "deadbeef", "main")
        self.assertEqual(run.call_count, 1)
        sleep.assert_not_called()

    def test_api_write_is_never_replayed(self):
        import urllib.error
        failure = urllib.error.HTTPError("https://gitea.example.invalid", 503, "Unavailable", {}, io.BytesIO(b"unavailable"))
        with patch.object(bridge.urllib.request, "urlopen", side_effect=failure) as request, patch.object(bridge.time, "sleep") as sleep:
            with self.assertRaises(bridge.SyncError):
                bridge.api_request("POST", "https://gitea.example.invalid", "test-token", {})
        request.assert_called_once()
        sleep.assert_not_called()

    def test_main_returns_failure_for_alert_step_after_exhaustion(self):
        with patch.object(bridge, "sync", side_effect=self.fetch), patch.object(bridge, "run_git", side_effect=bridge.SyncError("returned error: 503")) as run, patch.object(bridge.time, "sleep"), contextlib.redirect_stderr(io.StringIO()) as log:
            self.assertEqual(bridge.main(), 1)
        self.assertEqual(run.call_count, 3)
        self.assertIn("SYNC ERROR", log.getvalue())


if __name__ == "__main__":
    unittest.main()
