# DOC-41 — qualification Producer P3.2

> Plan initial conservé ci-dessous à titre historique. Le bilan définitif du 29 novembre figure en fin de document.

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

## Bilan définitif P3.2 — 29 novembre 2026

GO technique et intégration post-qualification. PR #25 fusionnée dans DOC-41, puis PR #26 par merge commit, avec reconnaissance automatique de l'intégration de la PR #24 par GitHub (aucun appel de fusion séparé). PR #22 reste ouverte vers chat ; aucune promotion dev/main ni activation réelle de la baseline consolidée.

| CI | HEAD associé | Résultat |
| --- | --- | --- |
| [163](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46275729476) | e329f7ab555343c22d15336e041e16e86a91f0e7 | 6/6 |
| [165](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46278081866) | 456884d0b2624f749057485ddd9a6abba31449d9 | 6/6 |
| [166](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46280003834) | ec91fd9abab833cbea4aa108c5977521bd7fb128 | 6/6 |
| [167](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46281767389) | 7e6cb785218aa6e7e8b417537100b280923150b3 | 5/6, échec recette D037 |
| [168](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46283221467) | e25e4d1d44693dbce7afd58c62b1e452f4d3b891 | 6/6 |
| [169](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46285088930) | 9aa7ec0bfa16af012a923c5b5b9d9778f3754446 | 6/6 |

R-CONV-03 : collision de déclaration admin dans AUTH + fixture D037, corrigée par fixtureAdmin et renforcement de la vérification du cookie, de la permission et de la nouvelle session. Aucun runtime modifié. CI 168 et 169 rejouent les deux campagnes avec succès.

Checkout CI 167 : 632d1bfbd4e98f75bdaa6a71dad87f716a55a415 ; CI 168 : 654da0e6363ab6c47a9d15dfa2ef2374d7228d7e ; CI 169 : 9e70cf9a783c57af8044d6ae1f8cf5c86a766025 (PR #22 vers chat a26ba97ac705668d627833ad908874babbaf72e1). Les deux derniers checkouts et la baseline intégrée ont le même arbre 55665943456616e9b00518f9b49c280068322737. Les parents de 9aa7ec0 sont ec91fd9 et e25e4d1 ; W1/W2 restent ancêtres.

Rapports finaux : [W1](https://github.com/tomtoomuch/DevKnowledge/pull/25#issuecomment-7257938892), [W2](https://github.com/tomtoomuch/DevKnowledge/pull/24#issuecomment-7258301552).

### Matrice attestée

| ID | Preuve sur CI 168 et 169 | Verdict |
| --- | --- | --- |
| INT-01 | Readiness 200, session historique | PASS |
| INT-02 | D036 refus processus, grant non recréé | PASS nominal/offline |
| INT-03 | D037 refus processus, marqueur et mutex préservés | PASS nominal/offline |
| INT-04 | Récupération opérateur synthétique après sauvegarde, 200 | PASS nominal/offline |
| INT-05 | Login et introspection pending refusés | PASS nominal/offline |
| INT-06 | Session indépendante préservée, nouvelle session fonctionnelle | PASS nominal/offline |
| INT-07 | Dernier ADMIN utilisable, tests MongoDB réel | PASS intégration |
| INT-08 | Associations différentielles et historique D037 | PASS intégration/E2E |
| INT-09 | sessions.find retiré/restauré, KMS indépendant | PASS nominal/offline |
| INT-10 | Arrêt/refus démarrage sans fallback, gating Compose | PASS nominal/offline |
| INT-11 | SQLite backup, MongoDB documents/index/grants, reprise | PASS nominal/offline |
| INT-12 | Rejeu sans build/pull avec images préparées | PASS |

[Docker CI 168](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46283221467/job/141409889240) : D036 refus 16:25:45 / 16:29:21 UTC ; D037 refus 16:26:31 / 16:30:08, récupération 16:27:02 / 16:30:39. [Docker CI 169](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46285088930/job/141415786880) : D036 refus 16:43:47 / 16:46:48 ; D037 refus 16:44:27 / 16:47:27, récupération 16:44:53 / 16:47:53. Gateway 100/100, 8 suites, couverture instructions 90,13 %, branches 87,73 %, fonctions 94,44 %, lignes 95,14 %. Supervisor 60/60 ; intégration MongoDB identité 24/24 sans skips. CI 169 : 17/17 étapes Docker.

### Artefacts et conservation

| CI | Artefact | ID | SHA-256 déclaré |
| --- | --- | --- | --- |
| 168 | docker-validation | 15319366783 | 4d8dba8761e5032b84b7266d77da7ccc11dc4e26ed4a0f5f182ce2e7cc17cf8b |
| 168 | gateway-coverage | 15318842981 | 2674579838b13285bb7360c4d99aafe9a2f58c2b78e8774ad30d970e0be21f3e |
| 168 | kms-unit-ubuntu-latest | 15318564129 | f4dc224be823fccfb71bc300bb1f1b3eb09af852d017fb2ec6c417d09c88a3c3 |
| 168 | kms-unit-windows-latest | 15319305634 | 65639db28dbd8707a9e85f180ba1153b83ca0e3a65b0b1f3e3a91153b46a8b8d |
| 169 | docker-validation | 15320033300 | 29bc20e282a0562e6dcf0538f3b4bd7961c87c60d662fa223a6d45ed75203988 |
| 169 | gateway-coverage | 15319941873 | fab51cfaddccb33031319e843e63de72f41f52a9b2f97e644c1b8e81c9e19e97 |
| 169 | kms-unit-ubuntu-latest | 15319284022 | 7adc9318e5b26fdf9f662982d02a8c6e73e751e11705de7e8439e88bb8e227e4 |
| 169 | kms-unit-windows-latest | 15319232880 | beb5804e9ef0565b64bd1dcd99eb2b0e476fdc3810b4466af63d749e7e7379b1 |

Métadonnées vérifiées, archives non téléchargées ni hashes recalculés. Expiration le 13 décembre 2026 ; Docker CI 168 à 16:32:17 UTC, Docker CI 169 à 16:49:13 UTC. [Artefact Docker 169](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46285088930/artifacts/15320033300). Archiver localement avec accès restreint avant expiration, sans publier les dumps. Rapports CI 168 : test-results/devknowledge-identity-test-a175e43141bc/summary.json et test-results/devknowledge-identity-test-ae6e4804b993/summary.json. CI 169 : test-results/devknowledge-identity-test-4084c501a576/summary.json et test-results/devknowledge-identity-test-763ad964f451/summary.json. Génération attestée par les journaux.

### Risques et décisions

D036/D037 qualifiées sur données synthétiques ; récupération manuelle et limites du marqueur historique demeurent. R-CONV-01 ouvert : latence DNS non injectée spécifiquement ; R-CONV-02 validé ; R-CONV-03 résolu. Readiness limitée aux lectures ; risque DNS, rollback historique non qualifié avec marqueurs, HS256 et fenêtre JWT 60 s, rotation sans kid, TLS/mTLS, audit centralisé, throttle mémoire et retrait des comptes historiques : voir [ADR-004](../decisions/ADR-004-superviseur-identite-securite.md) et [runbook](../operations/identity-migration.md). DOC-23/DOC-22 et DOC-43 restent distincts. Aucune preuve d'activation réelle du nouveau SHA ni revue visuelle exhaustive.

D138–D148 : GO convergence sur CI 168, gel candidat, fusion soumise à autorisation. D149–D158 : fusion exclusive PR 26 autorisée, nouvelle baseline 9aa7ec0, arbre et ascendances conservés, statut PR 24 automatiquement reconnu, CI 169. D159–D169 : six jobs réussis, checkout/arbre vérifiés, INT-01–12 validées, GO définitif P3.2, gel baseline, P3.3 éligible. P3.3 autorisée ensuite pour 14 Markdown seulement ; P4/P5/P6 restent distinctes, aucune clôture de ticket ou fusion PR 22 autorisée.
