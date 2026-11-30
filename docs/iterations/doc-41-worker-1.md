# DOC-41 — Worker 1 : cohérence identité, historique RBAC et reprise

Date de qualification : 2026-11-29. Périmètre limité au Superviseur ; aucune migration réelle, aucun changement de configuration/Compose, aucune fusion.

## Identification et baseline

- Worker : W1.
- Dépôt : `tomtoomuch/DevKnowledge`.
- Baseline vérifiée : `codex/doc-41-identity-migration` à `6f1bb2702f5d30afe4158752f50cfd79c1c1d43d`.
- Branche exclusive : `agent/doc-41-w1-identity`, créée depuis cette baseline.
- Cible de PR : `codex/doc-41-identity-migration` (et non `chat`).
- PR principale : [#22](https://github.com/tomtoomuch/DevKnowledge/pull/22), ouverte et non fusionnée.
- PR RNCP dépendante : [#23](https://github.com/tomtoomuch/DevKnowledge/pull/23), aucune modification.
- CI historique : [#152](https://github.com/tomtoomuch/DevKnowledge/actions/runs/45404582098) réussie sur la baseline (six jobs), **ne qualifie pas les correctifs W1**.
- PR intermédiaire : [#25](https://github.com/tomtoomuch/DevKnowledge/pull/25) — Draft, sans fusion.
- CI W1 en cours de qualification : [Validation du socle #157](https://github.com/tomtoomuch/DevKnowledge/actions/runs/46274027832) ; le SHA final doit être vérifié après cette mise à jour documentaire.

## Sources et frontière d'autorité

Sources inspectées : PR #22/#21/#23, issue GitHub #16, Linear DOC-41/DOC-40/DOC-23, ADR-004/ADR-005, procédure `docs/operations/identity-migration.md`, rapport `docs/iterations/identity-migration-2026-11-24.md`, tests et code KMS historique dans `app/auth/local.py` / `app/auth/user_management.py`, workflow `ci.yml`. Pas d'`AGENTS.md` trouvé à la racine ni dans `backend/supervisor` sur la baseline.

- **Source de vérité moderne** : document atomique `users.role_codes` avec `users.revision`. Les associations `user_roles` sont une projection historique à synchroniser de manière différentielle.
- **Source de vérité historique** : pour tout compte **sans** `role_codes`, associations `user_roles`, rôles `roles`, permissions `role_permissions` et `permissions` ; restrictions effectives conservées.
- La comparaison avec le KMS Python montre le défaut candidat déjà présent dans `UserManagement.update` (conversion implicite `role_codes`) et la synchronisation destructrice `_sync_roles`. Le Superviseur corrige le comportement sans modifier le KMS hors périmètre.
- Les objets `identity_pending` sont des **marqueurs durables intégrés à users**, pas de nouvelle collection. Aucun replica set ni transaction multicollection.

## Matrice des anomalies

| ID | Qualification technique | Cause initiale | Remédiation W1 | Tests ajoutés | Risques résiduels |
|---|---|---|---|---|---|
| A01 | Correction proposée, à qualifier en CI | `users`, `sessions` et `user_roles` modifiés séparément ; création et bootstrap également multisteps | Marqueur atomique `identity_pending` dans `users`, déni de session tant que présent, reprise idempotente des sessions/projections au démarrage ou sous mutex ; bootstrap relançable si seul son marqueur existe | Échec synthétique après création, avant purge de session, pendant projection, replay et double replay | Réponse 503 après écriture persistée possible ; contrôle par GET/ETag, pas de rejeu aveugle ; mutex de crash à libérer manuellement ; échec de DB/reprise maintient le fail-closed |
| A02 | Correction proposée, à qualifier en CI | Suppression et recréation de toutes les `user_roles`, y compris quand seul le nom change | Synchronisation différentielle par code de rôle, conservation des `_id`, `assigned_at` et métadonnées existantes ; aucune synchro sur modification sans changement effectif de rôles | Rename, désactivation/réactivation, mot de passe, ajout/suppression de rôle et replay | Une suppression logique supprime les habilitations effectives, conformément au contrat préexistant ; pas d'archive d'attributions introduite |
| A03 | Correction proposée, à qualifier en CI | Une mutation administrative ajoutait `role_codes` aux comptes historiques, élargissant potentiellement les permissions ; comptage ADMIN fondé sur le seul code | Aucun basculement implicite lors des mises à jour neutres ; refus de conversion d'un rôle historique conservé si les permissions builtin sont plus larges ; prise en compte de `users.manage` réel pour la protection du dernier ADMIN ; initialisation ne réattribue pas les grants d'un rôle déjà présent | ADMIN historique restreint, login, update, startup, promotion refusée, dernier ADMIN effectif | Toute migration explicite des rôles historiques restreints vers un nouveau modèle d'autorité RBAC nécessite un arbitrage Producer ; aucune modification des collections de permissions historiques en guise de réparation |
| A04 | Comportement existant conservé | Mutex non-expirable par conception ; un crash laisse `owner` persistant | Pas de lease stealing, réconciliation seulement après acquisition du mutex, fail-closed conservé | Test d'origine «crashed writer mutex» ; tests de reprise A01 | Disponibilité administrative bloquée après crash tant que la procédure d'arrêt total, sauvegarde, inspection et déverrouillage contrôlé n'est pas appliquée |

### Cartographie des mutations et des interruptions

- Création : `insertOne(users)` avec `identity_pending(revision=1,sync_roles=true)` puis projection différentielle et suppression du marqueur. Si interruption, compte conservé sans droit de session jusqu'à récupération.
- Patch nom/statut : `findOneAndUpdate` atomique de révision et marqueur, suppression des sessions, retrait du marqueur ; n'altère ni `role_codes` historique ni associations de rôles.
- Patch rôles : révision + `role_codes` + marqueur atomiques ; purge des sessions ; différence `user_roles` ; retrait marqueur. Les modifications explicites ne doivent pas élargir les droits d'un rôle historique **retenu**.
- Mot de passe : hash scrypt avant mutex, puis révision + hash + marqueur, purge et nettoyage. Les anciennes sessions restent invalides via la révision même si la purge échoue.
- Suppression logique : statut DELETED, mot de passe nul, roles vides, révision + marqueur ; purge et retrait des associations (non des comptes/artefacts métiers).
- Bootstrap : mutex persistant, vérification de l'absence de compte ; marqueur unique `auth_bootstrap` idempotent et création administrative standard. Une interruption avant le compte permet un rejeu **uniquement** après sécurisation du mutex ; l'existence de tout compte interdit un nouveau bootstrap.
- Erreur de retour HTTP : si une mise à jour est déjà persistée, le client doit relire l'état et la révision avant toute nouvelle demande ; aucun code ne rejoue l'intention de modification au hasard.
- Interruption et redémarrage : l'initialisation détecte les marqueurs en attente et les réconcilie sous verrou. Si le mutex du processus décédé reste détenu, les écritures sont bloquées et l'identité en attente ne s'authentifie pas ; il n'existe **aucune récupération automatique dangereuse**.

### Protection historique et sémantique RBAC

La recherche de session rejette également les graphes historiques avec rôles manquants ou inconnus (fail closed). Le Superviseur n'écrase ni `role_permissions` ni `permissions` pour restaurer des privilèges. Lors de l'initialisation, les grants prédéfinis sont créés **uniquement si le rôle lui-même est nouveau** ; un rôle préexistant est respecté. La création d'un rôle partiellement initialisé lors d'une panne peut nécessiter un diagnostic manuel de ses grants. Une migration explicite des comptes historiques restreints reste soumise au Producer, notamment si l'on souhaite changer l'autorité des collections RBAC.

## Qualification et environnement

- **Test conçu** : scénarios d'échec déterministes (injection via wrapper MongoDB), scénarios historiques réels en MongoDB jetable, y compris rôles historiques référencés mais absents.
- **Test ajouté** : `backend/supervisor/tests/integration/identity-users.test.js`, à exécuter dans le job `docker` sur MongoDB de test ; aucun secret ou compte réel.
- **Test exécuté** : CI #152 de la baseline uniquement, avant corrections W1. Les nouvelles suites attendent un run Actions de la PR intermédiaire.
- Les tests Node hors MongoDB sont lancés dans le job `supervisor`; les intégrations nécessitent `SUPERVISOR_TEST_MONGODB_URI` et le Compose jetable du job `docker`.
- Les résultats et SHAs W1 doivent être examinés sur le **dernier HEAD** avant toute recommandation GO. La présence d'un test dans le dépôt ne vaut pas exécution.

## Fichiers, coordination et opération

Fichiers modifiés par W1 : `backend/supervisor/src/identity-users.js`, `backend/supervisor/src/identity-sessions.js`, `backend/supervisor/src/mongo-session-lookup.js`, `backend/supervisor/tests/integration/identity-users.test.js`, `backend/supervisor/tests/integration/identity-sessions.test.js`, ce rapport. Aucun fichier W2, aucune modification de `chat`, `dev`, `main` ni de la branche RNCP.

Dépendance W2 : les comptes en `identity_pending` refusent l'introspection (comportement fail-closed) et les clients HTTP doivent relire l'ETag après réponse ambiguë. La Gateway et l'autorisation interne n'ont pas été modifiées. L'activation éventuelle de tests supplémentaires dans les workflows existants relève de W2/Producer ; W1 ne modifie aucun workflow.

**Récupération opérationnelle après crash** : arrêter tous les writers d'identité ; sauvegarder l'état ; vérifier le propriétaire du mutex et les marqueurs `identity_pending` ; ne retirer que les champs du mutex documentés par `docs/operations/identity-migration.md` et redémarrer le Superviseur. Les marqueurs sont réconciliés sous un nouveau verrou. En cas d'échec, rester en mode fail-closed, sans supprimer les comptes ou les associations à l'aveugle.

**Verdict provisoire : NO-GO CONTRIBUTION tant que le dernier SHA W1 n'a pas une preuve CI suffisante.** Ne constitue aucune autorisation de fusion ni clôture DOC-41.


## Note de consolidation Producer — 29 novembre 2026

Le texte précédent reste le rapport historique, y compris les verdicts provisoires. Le rapport définitif [W1 — PR #25](https://github.com/tomtoomuch/DevKnowledge/pull/25#issuecomment-7257938892) prononce GO CONTRIBUTION sur CI #163. Les réserves complémentaires relatives au marqueur de seed, au mutex et au dernier ADMIN sont traitées dans le rapport définitif. La convergence intégrée est qualifiée par CI #168/#169 ; voir [rapport Producer](doc-41-producer-convergence.md). Aucun GO activation réelle ne découle de ces preuves.
