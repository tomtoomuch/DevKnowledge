# Documentation DevKnowledge

## État actuel et prochaines étapes

- [[operations/identity-migration|Migration identité DOC-41 : procédure de bascule et récupération D036/D037]]
- [[iterations/identity-migration-2026-11-24|Qualification de la migration identité — 24 novembre 2026]]

État du code et limites au 1er décembre 2026 : [[roadmap]]. Les rapports datés ci-dessous conservent leurs preuves historiques.

- [[iterations/knowledge-mcp-foundation-2026-12-01|Sources, historique et MCP stdio : premier candidat et résultats]]
- [[operations/knowledge-mcp|Exploitation et migration de l'historique / MCP]]
- [Guide de lancement du client MCP local](../backend/mcp-service/README.md)

- [Suivi des tickets Linear DOC](https://linear.app/documentation-perso/team/DOC/all)
- [[iterations/issue-16-supervisor-session-store|Reprise des sessions du Superviseur — PR #21]]

- [[iterations/revue-sortie-stabilisation-2026-11-09|Dossier de revue de sortie de stabilisation]]
- [[operations/offline-runtime|Qualification du fonctionnement hors ligne]]
- [[iterations/validation-stab08-2026-11-09|Validation STAB-08 — sauvegarde et concurrence]]
- [[iterations/validation-gateway-2026-11-09|Validation STAB-06 — Gateway vers KMS]]
- [[iterations/point-avancement-2026-11-04|Point d'avancement — 4 novembre 2026]]
- [[iterations/iteration-2-stabilisation|Itération 2 — Plan de stabilisation à réaliser ensemble]]
- [[roadmap|Feuille de route actualisée]]
- [[operations/mongodb-bootstrap|MongoDB : provisionnement et smoke test isolé]]

- [[operations/backup-restore|Sauvegarde locale et restauration isolée]]
- [[operations/monitoring|Monitoring — santé des services via la Gateway]]
- [[architecture/knowledge-concurrency|Révisions et écritures conditionnelles]]

- [[iterations/doc-41-producer-convergence|DOC-41 — qualification consolidée W1/W2, CI #168/#169 et risques]]
- [[iterations/doc-41-worker-1|Rapport historique Worker 1 et verdict final]]
- [[iterations/doc-41-worker-2|Rapport historique Worker 2 et verdict final]]

## Implémentation et référentiel

- [[architecture/gateway-kms|Gateway → Superviseur/KMS : contrat du relais et readiness native]]
- [[architecture/kms-knowledge-crud|KMS : architecture, contrat CRUD et vérification manuelle]]
- [[iterations/iteration-1-kms-crud|Itération 1 : livraison et résultats historiques des tests]]
- [[DevKnowledge_MLD_3NF_v0.2|Modèle logique candidat 3NF — 56 tables, non intégralement implémentées]]
- [[architecture/architecture-globale|Architecture globale cible]]

## Décisions

- [[decisions/ADR-001-architecture|ADR 001 : architecture]]
- [[decisions/ADR-002-stockage|ADR 002 : stockage historique MongoDB]]
- [[decisions/ADR-003-identite-securite|ADR 003 : identité et sécurité — acceptée pour le prototype local]]

- [[iterations/iteration-4-search]] — Recherche globale et favoris via Gateway et KMS.

- [[iterations/iteration-5-identite-locale]] — Comptes locaux, sessions et RBAC.

- [[iterations/iteration-6-specializations]] — Huit spécialisations métier et catalogue des types (itération 6, PR #8).

- [[iterations/iteration-7-tags]] — Catalogue, affectation et filtrage des tags (PR #9 intégrée).

- [[iterations/iteration-7b-technologies]] — Technologies, versions et associations aux connaissances (PR #10 intégrée).

- [[iterations/iteration-8-knowledge-relations]] — Graphes typés de connaissances, prévention des doublons et révisions (PR #11).
- [Gateway, authentification et ports locaux](operations/auth-gateway.md)

- [Réseaux DMZ et interne / règles de communication](architecture/gateway-kms.md)

- [[iterations/iteration-9-user-crud]] — CRUD complet des comptes locaux (PR #12).
- [[operations/volume-persistence]] — Audit sans destruction du stockage MongoDB, identité Compose et persistance.

- [[decisions/ADR-004-superviseur-identite-securite]] — Gateway unique, Superviseur autorité d’identité et tokens interservices.

- [[decisions/ADR-005-strategie-stockage]] — **Décision acceptée** : PostgreSQL pour le métier, MongoDB pour les métadonnées et besoins LLM, SQLite pour les métriques.
- [[operations/metrics-sqlite]] — Échantillonnage, stockage, lecture interne et sauvegarde des métriques du Superviseur.

- [[iterations/postgres-rncp-fondation-2026-11-10]] — Premier lot PostgreSQL RNCP isolé : schéma, migrations, API de lecture et tests Docker ([PR #19](https://github.com/tomtoomuch/DevKnowledge/pull/19)).

- [[iterations/postgres-rncp-api-2026-11-10]] — Routes RNCP protégées et écriture PostgreSQL prévisualisée derrière Gateway ; opt-in, tests Docker et limites interbases.
