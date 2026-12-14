---
title: "DevKnowledge — Feuille de route"
updated: "2026-12-14"
status: "Ingestion et FastMCP qualifiés en CI ; préparation de la promotion et du RAG"
tags: [devknowledge, roadmap, mcp, rag]
---

# Feuille de route DevKnowledge

## Base intégrée et candidat

La migration identité DOC-41 est intégrée par la PR #22. Le 30 novembre, `chat` `337d0c0` a été promue vers `dev` `429990d` par la PR #28 ; le tag `recette-2026-11-30` désigne cette baseline (CI #179 : six jobs réussis). `main` reste distinct. Au 14 décembre, `chat` a neuf commits supplémentaires et son dernier commit fonctionnel `0d83490` (ingestion) a réussi les huit jobs de la [CI #182](https://github.com/tomtoomuch/DevKnowledge/actions/runs/49240962908). Promotion, qualification CI et activation locale restent trois faits séparés.

Les sources et révisions KMS sont conservées. FastMCP HTTP et l'ingestion locale sont implémentés dans `chat` ; le socle stdio reste sur `archive/mcp-stdio`. Voir les [guides MCP](../backend/mcp-service/README.md) et [ingestion](../backend/knowledge-ingest/README.md).

## État des domaines

| Domaine | Acquis | Prochaine limite utile à lever |
| --- | --- | --- |
| Socle | Angular/Nginx, Gateway Express, KMS FastAPI, MongoDB, Superviseur ; cinq services | Dépendances/images reproductibles et recette du candidat exact |
| Exploitation | Readiness, panne/reprise, sauvegarde/restauration isolée, fonctionnement après préparation hors ligne | Build entièrement hors ligne ; automatiser une preuve répétable par révision |
| Identité | Sessions/RBAC sous Superviseur, jetons internes obligatoires, rôles MongoDB distincts | Durcissement DOC-23 : rotation à plusieurs clés et audit centralisé |
| Connaissances | CRUD, huit types, tags/technologies, favoris, relations, If-Match, sources et historique | Pièces jointes et attribution de chaque éditeur |
| Recherche | Recherche littérale avant pagination | DOC-29 : découpage, embeddings et index reconstructible lié aux versions |
| MCP | FastMCP 4.2.8 en Streamable HTTP via /mcp, cinq outils connaissance et deux outils ingestion optionnels ; recette isolée CI #182 | Activation locale explicite et promotion vers dev |
| Ingestion | Conteneur, overlay, écran Angular, parseurs multi-formats et SQLite versionné ; recette CI #182 | Raccorder le flux interne au RAG, politique de retrait et adaptation des formats |
| Ollama/RAG | Corpus synthétique et sonde locale disponibles | DOC-30 : choix d'un modèle donnant une réponse finale valide, puis orchestration et citations |
| Évaluation | Corpus synthétique de départ | DOC-32 : corpus métier approuvé, qualité factuelle, abstention et latence de bout en bout |
| RNCP/PostgreSQL | Fondation optionnelle et dix tables métier | PR #23 à reprendre ; DOC-43 bloque l'activation réelle à cause des références interbases |

## Ordre prioritaire

1. **Préparer la promotion du lot FastMCP et ingestion** : conserver les preuves CI #182, vérifier la convergence documentaire et l'application de la migration des droits KMS sur une installation existante ; activer les profils optionnels explicitement, sans modification des volumes historiques. Ne pas déduire une activation locale des résultats CI.
2. **Rendre la recherche pertinente** : DOC-29. Exploiter les révisions KMS et les passages d'ingestion via leurs contrats respectifs ; versionner le modèle d'embedding et son digest, rendre l'index reconstructible et invalider les entrées modifiées/supprimées. Le retrait des sources ingérées reste à concevoir. Comparer aux résultats littéraux sur les mêmes questions ; ne pas masquer les échecs par la génération.
3. **Qualifier puis intégrer Ollama** : DOC-30. Choisir un modèle installé compatible avec la VRAM et le contrat de réponse ; mesurer sortie finale, citations, abstention, latence à froid/à chaud et concurrence bornée. Ajouter ensuite le chemin recherche autorisée → contexte borné → génération.
4. **Transformer la démonstration en service exploitable** : DOC-32 et opérations. Recettes de panne/timeout/annulation, diagnostic sans contenu sensible, versions figées, restauration/reconstruction, seuils qualité/latence et parcours utilisateur manuel. MLflow n'est pas une condition du premier usage ; les rapports JSON versionnés suffisent pour commencer.

Le défaut de latence ciblée suivi par DOC-44/PR #27 reste un durcissement distinct, décrit comme non bloquant pour cette baseline. RNCP n'est pas un préalable au premier usage MCP et reste optionnel tant que DOC-43 n'est pas résolu. Ni fermeture de tickets, ni fusion, ni activation ne sont déduites d'un seul test local.

## Principes conservés

- Gateway unique point d'entrée HTTP, y compris MCP.
- Corpus partagé selon `knowledge.read`, sans promesse de cloisonnement par document.
- MongoDB source de vérité pour le KMS ; SQLite dédié source de vérité pour l'ingestion du premier incrément. Un futur index vectoriel est dérivé et reconstructible.
- Données et volumes existants préservés ; essais sur projets jetables distincts.
- Le MLD v0.2 décrit 56 tables logiques candidates, pas 56 tables déployées.

Historique : [[iterations/doc-41-producer-convergence]], [[operations/identity-migration]], [[operations/offline-runtime]], [[operations/backup-restore]], [[decisions/ADR-005-strategie-stockage]].
