# DOC-41 — qualification temporaire Producer P3.2

Baseline: ec91fd9abab833cbea4aa108c5977521bd7fb128 (CI #166).
W2: 456884d0b2624f749057485ddd9a6abba31449d9 (CI #165).
Initial merge candidate: 0a4d7346d9c0d0c1d655013556912834e0cd724a.
No existing branch or PR merged. Test-only changes.

| Interaction | Proof to inspect on candidate CI |
| --- | --- |
| INT-01 | Normal readiness and initial RBAC; identity_convergence nominal |
| INT-02 | D036 actual failed Supervisor process, retained marker and absent grant, Gateway 503, Compose cold start |
| INT-03 | D037 actual failed Supervisor process, preserved mutex and marker, Compose cold start |
| INT-04 | D036/D037 explicit recovery after certified backup; readiness 200 |
| INT-05 | Pending account rejects login/introspection while service live |
| INT-06 | Unaffected historical session remains usable after recovery; affected old session denied |
| INT-07 | Existing W1 integration tests for last login-capable ADMIN |
| INT-08 | Existing W1 differential RBAC tests and D037 retained assignment timestamp |
| INT-09 | Existing W2 targeted sessions.find privilege outage and restoration |
| INT-10 | Existing W2 Supervisor outage and new failed-start scenarios |
| INT-11 | Existing isolated MongoDB and SQLite backup/restore checks |
| INT-12 | Existing offline replay including new D036/D037 scenarios |

The test harness uses unique disposable Compose projects, no host ports or external source volumes, test-only accounts, and existing backup tooling. D036 synthesizes a marked incomplete role with a known missing grant; restoring that exact synthetic grant is an explicit test operator decision, not a production recommendation to restore revoked grants. D037 simulates a durable mutation and abandoned mutex. No runtime, Compose or workflow changes. New assertions run in both identity migration passes. Existing Gateway timeout tests and MongoDB failure cases remain; end-to-end DNS latency budget is not independently fault-injected. Verify each test log, exact candidate checkout, all jobs and artifacts before any integration. No production activation is implied.
