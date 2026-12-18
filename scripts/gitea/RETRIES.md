# Sync fetch retries

The sync bridge makes up to three attempts for each GitHub or Gitea fetch.
It waits 15 seconds after the first temporary failure and 30 seconds after
the second. A successful retry lets reconciliation continue normally and
does not trigger the workflow's failure email.

Retryable errors include connection failures, DNS failures, timeouts, interrupted
transfers, and HTTP 408, 429, 500, 502, 503 or 504. Authentication, permissions,
certificate trust and invalid refs fail immediately. Unknown errors also fail
immediately so retries do not conceal a persistent configuration problem.

After all three fetch attempts fail, the bridge returns a failing status and
the existing workflow sends its owner notification. Each retry appears in the
job log. The 45 seconds of backoff is additional to the time spent in Git;
this is an attempt limit, not a total runtime deadline.

Only fetches are retried. Checkout failures, pushes and API writes still fail
immediately. The bridge does not rerun reconciliation or replay a pull-request
creation. Non-forced updates, inbound review branches and human merge decisions
keep their existing behavior.

Run the tests from the repository root:

```bash
python3 -m unittest discover -s scripts/gitea/tests -v
```

The retry tests simulate transient failures, recovery, exhaustion and permanent
errors without accessing the network or waiting. The branch integration tests
use temporary bare repositories to verify outbound fast-forwards, inbound
review, divergence and upstream rewrite protection.

Prepared on 2026-12-18 after the blog's GitHub connection failures and the
resume repository's HTTP 503. Both scheduled workflows had already recovered;
this change reduces alerts for short interruptions. The live policy takes
effect when this branch is merged into Gitea main.

Validation: all 19 retry and branch-safety tests passed in each of the three
repository checkouts on 2026-12-18. No live failure or notification was injected.
