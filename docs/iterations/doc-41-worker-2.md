---
title: "DOC-41 — Worker 2 : Gateway readiness, résilience et sécurité"
date: "2026-11-29"
status: "Qualification W2 — CI de la contribution en cours"
tags: [devknowledge, doc-41, gateway, readiness, security, qualification]
---

# DevKnowledge — Rapport Worker 2 / DOC-41

## 1. Identification et baseline

| Élément | Valeur |
| --- | --- |
| Worker | W2 — Gateway, résilience et sécurité |
| Baseline source | `codex/doc-41-identity-migration` à `6f1bb2702f5d30afe4158752f50cfd79c1c1d43d` |
| Branche de contribution | `agent/doc-41-w2-resilience` (créée depuis ce SHA, sans réécriture) |
| Pull Request | [#24](https://github.com/tomtoomuch/DevKnowledge/pull/24), **draft**, vers `codex/doc-41-identity-migration` |
| PR principale | [#22](https://github.com/tomtoomuch/DevKnowledge/pull/22), ouverte, non fusionnée |
| PR connexes | [#21](https://github.com/tomtoomuch/DevKnowledge/pull/21) et [#23](https://github.com/tomtoomuch/DevKnowledge/pull/23), ouvertes |
| Issue d'acceptation | [#16](https://github.com/tomtoomuch/DevKnowledge/issues/16), ouverte |
| Linear | [DOC-41](https://linear.app/documentation-perso/issue/DOC-41), en revue ; DOC-23 pour les durcissements différés |
| CI source | [CI #152, run 45404582098](https://github.com/tomtoomuch/DevKnowledge/actions/runs/45404582098), SHA source exact, six jobs réussis |
| CI contribution | [CI #154, run 46273843562](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46273843562), SHA `3bb1f4aa760b9a7fec8bd3c4386f02e2d08be70b` (état à recontrôler après nouveaux commits) |
| Date de qualification | 29 novembre 2026 |

`AGENTS.md` absent à la racine et sous `backend/api-gateway/` sur le SHA de référence. La PR #22 comprend **59 fichiers** (inventaire complet récupéré depuis le diff GitHub). La branche W2 n'existait pas avant sa création ; aucune branche W1, `chat`, `dev`, `main` ni PR #23 n'a été modifiée.

## 2. Matrice A05 / A06 / A07

| ID | Statut | Cause constatée | Remédiation W2 | Risque résiduel |
| --- | --- | --- | --- | --- |
| **A05** | **CORRIGÉE au niveau Gateway et tests simulés ; intégration à confirmer** | `GET /health/ready` relayait uniquement le KMS. Le Superviseur est devenu critique. Sa route `/health` est une liveness locale, sans contrôle MongoDB, et refuse les appels Gateway en mode network guard. | Nouveau `src/readiness.js`, agrégation KMS MongoDB + vérification négative authentifiée de `GET /internal/v1/auth/me` du Superviseur, délais bornés, réponse générique 503, tests de rétablissement. `/health` et mode `legacy` préservés. | Sonde synthétique sans contrat de readiness dédié ; audit futur susceptible de relever ces refus attendus. Test Docker spécifique panne MongoDB identité et vérification /health/ready à ajouter par le Producer dans le script partagé. |
| **A06** | **PARTIELLE : commentaires permis corrigés** | Certains commentaires décrivaient encore l'autorité d'identité comme future, malgré le mode `active` nominal. | Commentaires seulement dans `supervisor-authorization.js`, `supervisor-session-handler.js` ; clarification `api-gateway/src/session-auth.js`. Aucun changement fonctionnel au Superviseur. | Commentaire obsolète dans `supervisor/src/server.js` (« production ne monte pas l'endpoint »), hors périmètre. Note de `peer-guard.js` à revoir pour mentionner la clé de service en défense complémentaire. |
| **A07** | **PARTIELLE : revue effectuée, durcissements différés** | La transition dispose de protections réelles, mais conserve un secret partagé HS256 et des limites de révocation des JWT. | Aucun durcissement prématuré ; examen croisé des contrats Gateway, Superviseur, KMS et Compose. | Signature asymétrique, rotation `kid`, audit centralisé, TLS interne, secrets avancés et décommissionnement des comptes historiques : DOC-23 / Producer. |

### A05 — Contrat vérifié et méthode

- En **mode Supervisor** seulement, un succès exige simultanément un KMS `200` avec `status=ok`, `service=api-kms`, `dependency=mongodb`, **et** une réponse du Superviseur `401` contenant exactement `detail=Authentication required` sur `/internal/v1/auth/me`.
- La requête au Superviseur porte la clé de service déjà prévue et un **cookie de session fictif généré aléatoirement** à chaque sondage. Ce n'est pas le cookie du navigateur : aucun identifiant réel, JWT, mot de passe ou cookie fourni par le client n'est relayé. Une réponse `401 Invalid service credential`, un `404` (mode shadow/disabled), un `503` Mongo, un corps invalide, une redirection, un timeout ou une erreur réseau ne prouvent **pas** la readiness.
- Ce chemin utilise `identity-http.js -> identity-sessions.js -> mongo-session-lookup.js -> sessions.findOne` et déclenche une requête MongoDB en mode `active`. Il atteste donc l'accès à la collection des sessions, **pas** l'intégrité de toutes les collections et fonctions du Superviseur. Un endpoint dédié testant le bon niveau d'autorité est préférable et demande l'accord du Producer.
- En **mode legacy**, le relay KMS historique est conservé sans introduire de dépendance Superviseur. `/health` reste une pure liveness.
- Limitation de taille de la réponse à 2048 octets ; timeout effectif `min(KMS_TIMEOUT_MS,4000)`, contrôle du Content-Type et des statuts, erreurs indistinctes en `503` sans exposition des réponses d'amont.

Tests W2 : `backend/api-gateway/tests/readiness.test.js`. Cas : nominal, KMS/MongoDB 503, Superviseur/identité MongoDB 503, mode shadow, mauvaise clé, JSON ou statut invalide, réponse surdimensionnée, expiration de délai, coupure/restauration Superviseur, reprise KMS, distinction liveness/readiness et rollback legacy. Les sondes des dépendances sont simulées dans des serveurs HTTP jetables ; ces tests **ne sont pas** une reproduction E2E avec MongoDB réel. La réussite du job Gateway est prouvée par la CI #154, mais le statut du job Docker doit être recontrôlé.

### A06 — Incohérences à transmettre au Producer

- `backend/supervisor/src/server.js` : commentaire au-dessus du routage interne toujours rédigé comme si la production ne montait pas l'autorisation. **Aucune modification W2**, fichier hors périmètre d'écriture.
- `backend/supervisor/src/peer-guard.js` : commentaire laissant entendre que seule l'IP protège le protocole ; le code exige déjà aussi une clé de service à l'étape suivante. **Aucune modification W2**.
- `backend/supervisor/src/identity-runtime.js` : commentaire actuel différenciant `disabled`, `shadow`, `active` et le mode nominal jugé cohérent, donc **pas de modification**.
- Documentation partagée : une revue rédactionnelle supplémentaire doit être pilotée par le Producer, notamment si un endpoint Supervisor readiness dédié est accepté.

## 3. Revue complémentaire : matrice de couverture des 59 fichiers PR #22

**Méthode :** récupération de la liste complète de 59 fichiers et des 59 patches ; lecture intégrale ciblée de fichiers Gateway/Superviseur/contrats ; lecture de certains diffs et extraits pour les autres. « Inventorié » n'implique **pas** « relu ligne par ligne ». Les dossiers réservés au Worker 1 ne sont pas audités comme une seconde qualification métier.

| Groupe de fichiers (effectif) | Étendue réelle | Verdict / raison |
| --- | --- | --- |
| `backend/api-gateway/src/{app,identity-proxy,kms-proxy,session-auth,supervisor-client}.js` (5) | **Lu intégralement**, diff également disponible | A05 confirmé dans `app.js` ; séparation des routes et headers observée ; commentaires anciens A06 dans `session-auth.js`. |
| `backend/api-gateway/tests/{identity-migration,supervisor-client}.test.js` (2) | **Lu intégralement** | Contrats de clés, absence de cookie KMS, pannes Superviseur ; absence initiale des scénarios /health/ready. |
| `backend/knowledge-service/{app/auth/bootstrap_admin.py,app/db/mongodb.py,app/main.py,tests/test_identity_migration.py}` (4) | **Diff examiné**, certains modules partiellement lus | Désactivation identité KMS lorsque JWT requis ; `/health/ready` fait un ping Mongo ; pas de modification autorisée. En complément `app/auth/service_tokens.py` et `app/auth/network_guard.py` lus intégralement (hors diff). |
| `backend/mongodb/ops/provision-identity-owners.js` (1) | **Diff examiné intégralement** | Collections KMS/identité distinguées ; opération de provisionnement d'identités restreintes, sans écrasement revendiqué de comptes existants. |
| `backend/supervisor/src/*` modifiés (8) | **Partiellement examiné** ; `server.js`, `identity-http.js`, `identity-runtime.js`, `identity-sessions.js`, `supervisor-authorization.js` et `supervisor-session-handler.js` lus ; `identity-users.js` et `bootstrap-admin.js` réservés W1 | A06 sur commentaires ; A05 sur /health et le chemin de sessions. `service-tokens.js`, `peer-guard.js` et `mongo-session-lookup.js` également lus intégralement, hors diff. Réconciliation métier W1 non réalisée ici. |
| `backend/supervisor/tests/*` modifiés (8) | **Diff inventorié, revue métier non effectuée** | Tests d'identité, MongoDB et sessions réservés W1 ; résultats CI consultés mais pas d'affirmation de relecture exhaustive. |
| `compose.yaml` (1) | **Lu intégralement** | Gateway seul port hôte, deux réseaux, Supervisor `active`, KMS token `required`, healthchecks et comptes de service séparés ; Superviseur /health non suffisant pour la disponibilité MongoDB. |
| `docs/*` modifiés (14) | **Partiellement examiné** | ADR-004, ADR-005 et procédure de migration consultés ; autres documents inventoriés. Des commentaires techniques communs restent à revoir par le Producer. |
| `scripts/*` modifiés (8) | **Diff examiné pour backup/provision/reset**, script d'E2E et tests partiellement consultés | Sauvegarde arrête les trois écrivains et restaure sur environnement distinct ; aucune exécution locale réelle revendiquée. |
| `tests/*` racine modifiés (4) | **Partiellement examiné** ; `identity_roundtrip.js` lu intégralement | Pannes/reprise et RBAC E2E présents, mais scripts/Compose partagés non modifiables par W2. |
| `.env.example`, `.github/workflows/ci.yml`, `README.md` (3) | **Workflow lu intégralement**, configuration et README partiellement examinés | Secrets requis configurés ; workflow exécute tests Gateway, KMS, Superviseur, frontend, Docker et scénarios offline. |
| `frontend/ui-app/README.md` (1) | **Non examiné** | Hors priorité W2, aucun verdict fonctionnel frontend spécifique. |
| **Total** | **59 fichiers inventoriés** | **Aucune prétention de revue exhaustive ligne par ligne.** |

Fichiers connexes non modifiés par #22 également lus : `frontend-proxy.js`, `frontend-proxy.test.js`, `auth-boundary.test.js`, `health.test.js`, `service-tokens.js`, `network_guard.py`, `mongo-session-lookup.js` et le vérificateur de JWT du KMS.

## 4. A07 — Matrice de sécurité : preuves et réserves

| Contrôle | Constat étayé |
| --- | --- |
| Séparation clés Gateway/Superviseur et Superviseur/KMS | **Présente** dans Compose et `identity-runtime.js`, y compris refus des valeurs identiques. |
| Format et robustesse configurée des secrets | **Présent** : format hexadécimal 32 octets vérifié. L'origine aléatoire effective des secrets réels n'a pas été vérifiée. |
| Comparaison en temps constant | **Présente** : `timingSafeEqual` du Superviseur et `hmac.compare_digest` de la signature JWT côté KMS. |
| Validation des pairs réseau | **Présente**, garde IP/DNS privée Gateway/Superviseur/KMS. Ce mécanisme n'est pas une identité cryptographique indépendante. |
| Cookies navigateur | **Présent** : `HttpOnly`, `SameSite=Strict`, chemin /api/v1 ; `Secure` configurable pour HTTPS, non activé sur HTTP local. |
| Suppression de l'Authorization client | **Présente** dans `kms-proxy.js` et `frontend-proxy.js`. Seul le token interne issu du Superviseur peut être transmis au KMS. |
| Allowlist routes/méthodes | **Présente** dans `app.js` ; routes inconnues refusées, pas de repli Nginx pour /api et /health. |
| JWT KMS | **Présent** dans `service_tokens.py` : HS256, signature constante, `iss`, `aud`, `sub`, `scope`, `iat`, `exp`, `jti`, max 60 s, JSON strict. |
| Portée minimale | **Présente** : `service-tokens.js` émet un seul scope `knowledge.*`, sous permission RBAC vérifiée. |
| Identité historique KMS | **Désactivée nominalement** en `KMS_SERVICE_TOKEN_MODE=required` ; legacy conserve un mode distinct de régression/rollback. |
| Cross-origin | **Garde présente** : contrôle Origin/Host et Fetch Metadata côté Gateway pour écritures. Pas de preuve d'une analyse CSRF exhaustive tous navigateurs. |
| 401/403/503 et pannes | **Présents**, tests ciblés Gateway et circuit E2E ; pas de repli automatique vers KMS. |
| Limitation des authentifications | **Présente** mais basique : 10 logins/min/IP en mémoire ; carte d'IP sans purge périodique ni limite globale : risque de croissance mémoire à évaluer, non bloquant pour le périmètre local. |
| Erreurs / journaux | **Messages d'échec sensibles filtrés** dans les fichiers inspectés ; audit complet de tous les logs non réalisé. |
| Compromission croisée | **Risque résiduel** : KMS possède le secret HS256 utilisé pour vérifier les tokens et pourrait en forger si compromis ; isolation réseau/DB atténue d'autres mouvements latéraux. DOC-23. |
| Révocation des JWT émis | **Fenêtre résiduelle <=60 s** : la révocation de session empêche une nouvelle émission, mais les JWT déjà délivrés ne sont pas invalidés individuellement. DOC-23 si réduction nécessaire. |
| TLS interne, Ed25519/ES256, `kid`, audit centralisé, rotation et retrait des comptes historiques | **Non intégrés à W2** ; lot de durcissement DOC-23 / opérations Producer, sans qualification abusive comme défaut bloquant DOC-41. |

**Anomalies supplémentaires et gravité :** aucune vulnérabilité critique Gateway directement démontrée lors de cette revue ciblée. Le throttle en mémoire (faible à modérée selon exposition réelle) et l'absence de readiness native Superviseur (moyenne, A05) sont à suivre ; les risques de compromission HS256/TLS/rotation sont documentés et relèvent des décisions de sécurité.

## 5. Matrice d'acceptation GitHub #16 — évaluation W2

| Critère | Statut | Preuves, limite ou dépendance |
| --- | --- | --- |
| **C01** : navigateur vers Express uniquement, pas de ports hôtes internes | **CONFORME** sur baseline | `compose.yaml` publie seulement Gateway sur `127.0.0.1`; réseaux DMZ/internal. Exécution de recette historique CI #152. Pas de capture du réseau Windows réel dans cette mission. |
| **C02** : pas de cookie/token à Nginx, pas de cookie KMS en autorité | **CONFORME** sur baseline | `frontend-proxy.js`, `kms-proxy.js`, `identity-migration.test.js`, `frontend-proxy.test.js`, `KMS_SERVICE_TOKEN_MODE=required`. |
| **C03** : 401/403/503, signature, expiration, audience, permissions | **PARTIEL** à l'échelle W2 | Implémentations et tests existants observés, CI #152 réussie ; W2 n'a pas répété un audit indépendant de toutes les mutations/session/révocation réservées à W1. |
| **C04** : Node/Python + MongoDB réel et reprise Docker | **PARTIEL** pour nouveau HEAD | CI #152 prouve la baseline ; les nouveaux tests W2 sont des mocks HTTP. Qualification Docker CI #154 à recontrôler. |
| **C05** : sauvegarde/restauration et conservation | **PARTIEL** pour nouveau HEAD | Scripts de backup, provisionnement et rollback inspectés ; CI #152 baseline ; pas de manipulation de volumes réels, aucune restauration exécutée personnellement par W2. |
| **C06** : CI intégralement verte sur le dernier SHA, offline et pas de migration destructrice | **NON VÉRIFIÉ** à l'instant de rédaction | CI #152 réussie sur SHA source seulement ; #154 en cours. Aucun changement de script, Compose, workflow ou migration réalisé par W2. |

La matrice doit être **réévaluée au HEAD final** : un run antérieur ne qualifie pas les nouveaux commits.

## 6. Modifications W2 et coordination

**Fichiers ajoutés :**
- `backend/api-gateway/src/readiness.js`
- `backend/api-gateway/tests/readiness.test.js`
- `docs/iterations/doc-41-worker-2.md` (ce rapport)

**Fichiers modifiés :**
- `backend/api-gateway/src/app.js`
- `backend/api-gateway/src/session-auth.js` (commentaire uniquement)
- `backend/supervisor/src/supervisor-authorization.js` (commentaire uniquement)
- `backend/supervisor/src/supervisor-session-handler.js` (commentaire uniquement)

**Coordination W1 :** aucune édition des fichiers `identity-users.js`, `identity-sessions.js`, `identity-http.js`, `mongo-session-lookup.js`, `bootstrap-admin.js` ni des tests d'identité réservés. La séparation des branches doit être conservée.

**Arbitrages Producer :**
1. Accepter provisoirement la sonde d'introspection négative ou proposer un vrai `GET /health/ready` interne Superviseur avec accès MongoDB, authentification/peer guard et contrat de payload versionné. Ce changement est **hors périmètre W2**.
2. Corriger le commentaire obsolète dans `supervisor/src/server.js` ; pas de correction unilatérale W2.
3. Étendre éventuellement `scripts/check_identity_migration.py` (hors périmètre W2) pour attester `GET /health/ready = 503` lors d'une panne MongoDB identité réelle, et `200` après restauration ; vérifier la compatibilité des modes. Éviter les accès aux volumes réels.
4. Si les refus synthétiques de santé doivent être audités, créer une voie de sonde dédiée évitant un bruit de sécurité régulier.
5. Conserver la PR #23 indépendante : ses **18 fichiers** n'intersectent pas les chemins modifiés par W2 au contrôle du 29 novembre ; sa cible reste la branche de DOC-41. Aucune activation PostgreSQL.

## 7. Qualification, liens et verdict

- Base : [commit source](https://github.com/tomtoomuch/DevKnowledge/commit/6f1bb2702f5d30afe4158752f50cfd79c1c1d43d), [CI #152](https://github.com/tomtoomuch/DevKnowledge/actions/runs/45404582098), six jobs verts.
- Contribution : [PR #24](https://github.com/tomtoomuch/DevKnowledge/pull/24), [CI #154](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46273843562). Consulter cette exécution pour le décompte final jobs, preuves et artefacts.
- La CI s'exécute sur des runners GitHub Actions et des projets Compose jetables. Aucun test sur le Windows réel n'a été lancé ici ; aucun secret ou volume utilisateur n'a été manipulé.
- **Verdict provisoire : NO-GO CONTRIBUTION tant que le dernier HEAD et la CI Docker ne sont pas qualifiés.** Une validation verte suivie d'un arbitrage sur la sonde du Superviseur permettrait de recommander **GO CONTRIBUTION**, sans autorisation de fusion.


## 8. Qualification complémentaire R-W2-01 à 03 (mandat étendu)

Base acceptée par le Producer : CI #159, HEAD `137ba08d7150efc4e6c8cb0483be5c665547b0f1`, six jobs verts, 97 tests Gateway, 90,18 % instructions. A06 et A07 acceptées ; DOC-23 hors périmètre. Les constats historiques ci-dessus sont conservés comme historique et ne décrivent plus le contrat courant.

### Contrat natif

- `GET /internal/v1/health/ready` : route interne du Superviseur, garde réseau existante et clé Gateway comparée en temps constant. Méthode ou URL incorrecte et peer refusé : 404 ; clé invalide : 401. Mode active après initialisation réussie : 200 avec `status: ok, service: supervisor, mode: active, dependency: mongodb`. Échec : 503 générique sans détails internes. Shadow authentifié : 503 ; disabled : route non montée (404). Liveness /health inchangée.
- Lecture non destructive findOne, projection _id uniquement, sur sessions, users, user_roles, roles, role_permissions, permissions, auth_bootstrap et identity_admin_mutex. Un résultat vide est acceptable, notamment avant bootstrap. Aucun cookie, token ou document synthétique. Délai CSOT par opération 2500 ms ; sondes concurrentes mutualisées. Aucun changement de droits, de RBAC ou de contenu par le runtime.
- Gateway exige le nouveau 200 et le payload attendu ; ancien 401 ne vaut plus readiness. Legacy conserve son relais KMS. Aucun changement Compose/workflow.
- Limites : atteste les lectures autorisées et le mode actif, pas la complétude des données, les droits d'écriture, la validité métier des rôles, les marqueurs identity_pending ou les états de verrou. Aucun déverrouillage ou contournement du démarrage : si W1 refuse de démarrer, le Gateway constate la panne. La convergence W1 reste à requalifier par le Producer. Un namespace vide ou absent peut répondre à findOne ; la sonde n'est pas un audit de schéma.

### Qualification prévue dans la CI existante

Tests Gateway et nouveau fichier Supervisor dédié : succès, erreurs de collection, panne générale simulée, reprise, garde/clé/routage, shadow/disabled, liveness et legacy. Script Compose existant étendu : retrait puis restauration du seul privilège find sur sessions du rôle supervisorIdentityOwner, avec KMS prêt et liveness Supervisor/Gateway vérifiées ; arrêt global MongoDB distinct, reprise sans redémarrage des services, arrêt/reprise Supervisor. Les mutations de privilège ne concernent que le projet jetable unique ; restauration en finally. Les phases nominale et offline utilisent les mêmes scénarios. Aucun volume ni secret réel.

### Inventaire complémentaire

- Supervisor : server.js, identity-runtime.js (montage seulement), peer-guard.js (commentaire), nouveau identity-readiness.js et tests/identity-readiness.test.js.
- Gateway : src/readiness.js et tests/readiness.test.js.
- Qualification : scripts/check_identity_migration.py, tests/identity_roundtrip.js.
- Ce rapport. Aucun fichier réservé à W1, aucune branche partagée, aucun workflow, aucun Compose.

### Verdict complémentaire

NO-GO CONTRIBUTION tant que la CI du nouveau HEAD et les preuves Compose ciblées ne sont pas constatées. La CI #159 reste une preuve de la version précédente uniquement. Le verdict final et les liens exacts de qualification seront consignés dans la PR #24 afin de ne pas invalider le SHA testé par une modification documentaire supplémentaire.


### CI #164 et correction de recette

[CI #164](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46276887147) sur `f0d9875b8bec2b7a51af8fb928164ef05d0cac8f` : cinq jobs verts, Gateway 100/100 tests sur 8 suites, instructions 90,13 %. Docker a attesté le retrait ciblé du droit sessions.find (KMS prêt, Supervisor live, readiness Supervisor/Gateway 503), la restauration à 200 sans redémarrage, la panne générale MongoDB et sa récupération sans redémarrage Supervisor/Gateway. Échec ultérieur de la recette arrêt Supervisor : GET KMS /health/ready depuis Gateway a répondu 404 au lieu de 200. Le garde KMS résout les deux peers, donc l'absence DNS du Supervisor peut entraîner ce refus sécurisé. Correction limitée à la recette : vérifier KMS localement dans son conteneur et conserver les assertions Gateway 503/liveness 200 et absence de fallback. Pas de changement du garde. Diagnostic HTTP inclut désormais l'origine. Rejeu offline non exécuté dans #164. Nouvelle CI requise. Artefact : [docker-validation](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46276887147/artifacts/15316174185).

### Coordination D036/D037

Producer confirme : identity_seed_pending incomplet et coexistence identity_pending/mutex abandonné provoquent un refus de démarrage, sans mode dégradé. La sonde W2 constate l'absence de service et ne répare rien. La préservation des comptes et sessions non concernés et les refus D036/D037 seront vérifiés lors de la convergence W1/W2, pas présentés comme preuves de cette branche. Aucun fichier W1 modifié ; la PR #25 (six chemins à la revue) ne recoupe pas les chemins W2. Aucun merge.


## Note de consolidation Producer — 29 novembre 2026

Le texte précédent reste le rapport historique, y compris les verdicts provisoires. Le rapport définitif [W2 — PR #24](https://github.com/tomtoomuch/DevKnowledge/pull/24#issuecomment-7258301552) prononce GO CONTRIBUTION sur CI #165. La sonde synthétique décrite dans les premières sections est remplacée par la readiness native du Superviseur ; se référer au [contrat actuel](../architecture/gateway-kms.md). La convergence intégrée est qualifiée par CI #168/#169 ; voir [rapport Producer](doc-41-producer-convergence.md). Aucun GO activation réelle ne découle de ces preuves.
