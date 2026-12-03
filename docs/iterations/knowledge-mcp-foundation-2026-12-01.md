# Premier lot sources, historique et MCP — 1er décembre 2026

## Verdict et périmètre

**Activé localement le 2 décembre 2026 après sauvegarde vérifiée.** Branche `codex/knowledge-mcp-foundation`, base `chat` `337d0c00be1b3d20c1c0d2bfc46ca73da85ca1ee`. Le choix utilisateur est un orchestrateur maison utilisant un client local **stdio**, sur le **corpus partagé** accessible avec `knowledge.read`.

Le serveur MCP fonctionne avec un client réel sur une pile isolée. L'installation locale active possède maintenant la collection d'historique et ses droits append-only ; les cinq services sont sains. Aucun modèle Ollama n'est encore qualifié pour le contrat de réponse essayé et aucune session réelle n'a été créée pour l'orchestrateur. Les tickets n'ont pas été fermés ; la CI distante du candidat reste à exécuter.

## Livré

- Sources déclaratives bornées dans l'API et Angular ; consultation de l'historique et d'une version précise.
- Snapshots de versions enregistrées avant mutation conditionnelle ; hash canonique SHA-256, contrôle d'intégrité et rôle MongoDB sans modification/suppression des archives.
- Migration explicite d'un rôle KMS existant, après les contrôles de sauvegarde/restauration du script d'exploitation ; refus des grants inattendus, second passage idempotent.
- Serveur FastMCP 4.2.6 sur le SDK MCP v2, stdio uniquement : `search_knowledge`, `get_knowledge`, `get_related_knowledge`. Session utilisateur via Gateway, DPAPI Windows, bornes de requêtes et réponses, délais, révocation, contenu documentaire traité comme donnée.
- Corpus synthétique de 12 documents et 24 questions, recette Docker/stdio reproductible, sonde Ollama indépendante. Dépendances MCP figées avec hashes et marqueurs Windows/Linux ; jobs CI ajoutés.
- README, index et feuille de route alignés sur l'intégration de DOC-41 et la promotion du 30 novembre.

## Résultats locaux

| Vérification | Résultat |
| --- | --- |
| KMS complet sur MongoDB jetable | **238 tests réussis**, couverture 83 % ; concurrence réelle, archives, panne d'archivage, suppression et corruption incluses |
| Gateway | **103 tests réussis**, dont routage lecture seule et migration des droits |
| Angular | **39 tests réussis**, build réussi ; avertissement de budget CSS préexistant (12,09 ko pour 12 ko) |
| MCP Windows | **3 tests réussis**, protocole SDK, refus, limites et session DPAPI |
| MCP Linux / Python 3.14 en conteneur | Installation du lock universel et **3 tests réussis**, fichier de session POSIX |
| Scripts d'exploitation | **25 tests réussis** |
| Recette réelle stdio | **Réussite**, modes SDK `auto` et `legacy`, migration/idempotence, citations exactes, relations, refus d'accès après suppression et révocation |
| Régression identité et restauration | **Réussite** : pannes/reprise, sauvegarde/restauration des documents/index et grants restreints, session historique après restauration |

## Activation locale — 2 décembre 2026

La migration de l'installation `devknowledge` a été exécutée après une sauvegarde cohérente de ses 15 collections. L'archive est `backups/mcp-activation-20261202-3767da5`, de hash SHA-256 `16ee20d6b7c6d27683170548f31a5972f22b3433b2afc552fe7789c17164f199`. Les images en cours d'exécution ont aussi été préservées sous `devknowledge-pre-mcp-20261202:*`; les systèmes de fichiers historiques KMS et frontend sont archivés localement pour le retour arrière.

Le rôle KMS possède désormais seulement `find`, `insert`, `createIndex`, `createCollection` et `listIndexes` sur `knowledge_revisions`. Un contrôle depuis le conteneur KMS confirme la lecture, et MongoDB refuse les opérations `update` et `delete`. La collection active est vide, avec les index `_id_` et `knowledge_revision`. La route d'historique via Gateway renvoie 401 sans session, ce qui établit que le nouveau routage passe bien par l'autorité d'identité. Gateway, KMS, frontend, Supervisor et MongoDB sont tous sains après recréation des services applicatifs ; aucune connaissance existante n'a été créée, modifiée ou supprimée pendant l'activation.

Le serveur MCP attend une session utilisateur et échoue délibérément sans `DEVKNOWLEDGE_SESSION_FILE`. Sa suite locale de trois tests a réussi après l'activation. L'orchestrateur maison reste à raccorder avec un compte autorisé ; cette étape demandera une authentification interactive et n'a pas été simulée avec des identifiants réels.

Commandes principales :

```text
docker compose -p dk-mcp-foundation-kms -f backend/knowledge-service/tests/compose.integration.yaml up --build --abort-on-container-exit --exit-code-from kms-tests kms-tests
backend/mcp-service/.venv/Scripts/python.exe scripts/check_mcp_foundation.py --offline
backend/knowledge-service/.venv/Scripts/python.exe scripts/check_identity_migration.py --offline
```

Les images de recette ont été reconstruites à partir du candidat. Le succès stdio final est le rejeu sans build/pull `test-results/dk-mcp-foundation-fe9afc7fefe2/summary.json` ; nettoyage confirmé. Les modes `auto` et `legacy` désignent les modes du SDK client, pas deux transports différents. La régression identité est `test-results/devknowledge-identity-test-cff20f909381/summary.json`. Logs KMS et Linux : `test-results/mcp-foundation-kms-final.log` et `test-results/mcp-linux-final.log`. Les fichiers bruts sont locaux et ignorés par Git ; ce rapport conserve les résultats et les commandes.

`--offline` qualifie la réutilisation d'images préparées sans téléchargement. La recette MCP publie uniquement la Gateway sur un port loopback éphémère et conserve le réseau DMZ normal ; elle n'atteste pas une déconnexion physique. Le parcours Angular n'a pas fait l'objet d'une recette visuelle humaine dans ce lot.

## Pertinence de la recherche

La recherche littérale retourne l'ensemble exact attendu dans **22 cas sur 24**. Les cas `q21` et `q22` n'obtiennent aucun résultat : reformulation et recherche en anglais d'une connaissance française. Les deux questions sans réponse attendue renvoient bien un ensemble vide. Ce score porte sur les requêtes de test prédéfinies et un corpus synthétique, pas sur la qualité d'un agent reformulant spontanément les questions.

Cela fournit une baseline pour DOC-29. Le prochain index devra améliorer ces échecs tout en conservant les identifiants/révisions, les sources et l'exclusion des fiches supprimées. Les 24 cas ne remplacent pas un corpus métier approuvé ni des mesures sur un volume représentatif.

## Diagnostic Ollama

Matériel observé : NVIDIA RTX 3070 Laptop, 8 Gio. Serveur de sonde séparé sur loopback, cloud désactivé, modèles déjà présents, aucun pull. Version API observée : 0.40.19. Le client natif s'est mis à jour automatiquement pendant l'inspection initiale ; aucune installation manuelle de version ou de modèle n'a été effectuée. Le service natif existant a été conservé ; les processus de sonde ont été arrêtés.

Dernier protocole : contexte synthétique explicitement fourni, JSON structuré, contexte 4096, une génération simultanée, budget 512 tokens, `think=false` pour les modèles déclarant cette capacité, délai 90 secondes. Neuf appels portent sur huit questions distinctes, avec répétition de la première.

| Modèle installé | Résultat du dernier essai | Durée médiane d'appel | Mémoire VRAM déclarée |
| --- | --- | --- | --- |
| `lfm2.5-thinking:latest`, 1,2B Q4_K_M | 9/9 contenus finaux vides, JSON inexploitable | 1,553 s | 850 321 734 octets |
| `olmo-3:latest`, 7,3B Q4_K_M | 9/9 contenus finaux vides, JSON inexploitable | 9,432 s | 5 764 431 216 octets |

Ces durées mesurent la fin des appels, **pas une réponse utile**. Certains appels ont atteint la limite de tokens et d'autres se sont terminés normalement sans contenu final. Les essais initiaux avaient dépassé 45 secondes ; le changement de budget et les reprises ne permettent pas d'attribuer ce délai à une cause unique. Le modèle, son template et son interaction avec la sortie structurée restent à diagnostiquer ; le seul fonctionnement GPU ne vaut pas qualification.

Digests : `95bd9d45385f33bfe96d8b3651c8569e152f21f5bdb7c19894ffde650e9cf140` pour LFM ; `b8d4c92ac9c103f858f4f09a418b62de8ca1abf1b20b4020006346535634dd35` pour OLMo. Rapports : `test-results/ollama-probe-a8127d2b8ead/summary.json` et `test-results/ollama-probe-8b7e24ffa867/summary.json`. La sonde fournit le contexte : elle ne qualifie ni retrieval, ni RAG, ni utilisation d'outils par le modèle.

## Suites prioritaires

1. Revoir ce candidat et activer les droits d'historique sur sauvegarde vérifiée, puis connecter le client personnel : [procédure](../operations/knowledge-mcp.md), [lancement MCP](../../backend/mcp-service/README.md).
2. DOC-29 : index reconstructible et lié aux versions, embeddings évalués sur les reformulations, invalidation après modification/suppression.
3. DOC-30 : obtenir une réponse finale valide avec un modèle/digest précis, puis intégrer le chemin recherche autorisée → contexte borné → réponse citée.
4. DOC-32 : corpus métier approuvé, abstention/contradictions/injection, latence à froid/à chaud, pannes et diagnostic reproductible.

Les sources sont déclaratives, pas vérifiées automatiquement. L'historique ancien n'est pas recréé et l'attribution de chaque éditeur reste à développer. Pièces jointes, génération intégrée, corpus privés, transport distant et RNCP réel sont hors de ce premier lot. Les références interbases DOC-43 restent le préalable à l'activation RNCP.
