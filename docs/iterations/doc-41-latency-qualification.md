# DOC-41 — P4.0 R-CONV-01 qualification

Baseline bb2d9736f970b5bf8261606f7964ee9cd3f13d38, CI #170 success. Temporary branch only; no runtime, production Compose, Dockerfile, guards or standard CI modifications. No merge authorized.

## Acceptance and evidence

27 planned scenarios: N1 RLT-01.1–4 (DNS) and RLT-02.1–5 (Mongo mocked coalescing); N2 RLT-03.1–6 (HTTP) and RLT-04.1–3 (client expiration, residual work, recovery); N3 RLT-05.1–4 (targeted traffic), RLT-06.1–2 (DNS), RLT-07.1–3 (health transitions/offline). N1/N2 run first. N3 uses local Docker daemon, dedicated hosted Linux runner, unique disposable volumes, internal networks, no published ports, unchanged app capabilities. Namespace preflight uses unshare; tc counters must demonstrate affected traffic; DNS must also show measured resolver delay. No claims of real DNS coverage based on mocked lookup. Network delay is one-way, not total operation duration. Healthcheck interval 15s restored by test overlay; 4s HTTP deadline, 5s Docker timeout, 3 retries unchanged.

Thresholds approved: zero unauthorized access, fallback, false-positive readiness under certain outage, outside-fixture data writes; 100% nominal controlled HTTP trials; diagnostic 503 within 4500 ms; readiness recovery within 10s; healthy within 45s; unhealthy within 65s; scoped cleanup complete. Client A 4s and client B 8s diagnostic. At 3900ms boundary record actual 200/503 rather than assume sufficient overhead margin. N2 repeats 10 near deadlines, five otherwise; N3 repeats 10 near boundary, five otherwise, three persistent health cycles. Concurrency 1/5/10/25. N1 counts exact eight reads for overlapping batches; DNS lookup may remain pending beyond Gateway timeout; test releases its controlled promise and does not claim runtime cancellation.

## Limits of this first implementation

N3 records HTTP observations and tc packet counts. Exact real Mongo operation counts, real residual operations after HTTP abort, and layer-by-layer timing are not yet instrumented; reported NON_VERIFIED, making N3 non-green even if the remaining assertions pass. DNS feasibility depends on actual namespace path and filters; unavailable or unproven injection is NON_VERIFIED. The test scripts have not yet been executed at publication time. A FAIL/NON_VERIFIED is not automatically an application defect. Review logs and raw measurements; distinguish setup/fixture defects from actual failures. No changes to thresholds or application behavior without separate authorization.

Reports: test-results/devknowledge-readiness-latency-test-*/summary.json and CI logs. The offline run reuses prepared images and uses no build/pull; the host remains connected. Both runs attempted even if nominal fails. A failed preflight or incomplete evidence blocks a final GO. No P4.0 result asserted at publication.

## CI #171 / LATENCY CI #1 (29 November 2026)

CI #171 6/6 green; LATENCY #1 N1/N2 green, N3 failed nominal and offline. Preflight and TCP injection demonstrated. RLT-05.1/2: 90 trials each pass, RLT-05.3 fails recovery at 2700ms one-way delay in both runs. LAT-A01 cause unknown. LAT-T14: previous recipe discarded observations before recovery assertion. R1 persists each sample and cleanup evidence, separates diagnostic observation (60s) from acceptance (10s), and divides independent groups. A late recovery is FAIL, never accepted. No runtime changes.
