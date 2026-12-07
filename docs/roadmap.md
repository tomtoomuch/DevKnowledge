---
title: "DevKnowledge — Feuille de route"
updated: "2026-12-07"
status: "Fondation connaissances ; reconception MCP et qualification Ollama"
tags: [devknowledge, roadmap, mcp, rag]
---

# Feuille de route DevKnowledge

## Base intégrée et candidat

La migration identité DOC-41 est intégrée par la PR #22. `chat` `337d0c0` et `dev` `429990d` portent le même arbre après la PR #28 ; le tag `recette-2026-11-30` désigne la baseline promue. CI #179 a réussi ses six jobs. `main` reste distinct. Une fusion, une activation locale et une qualification de nouveau code sont trois faits séparés.

Les sources déclaratives, snapshots versionnés et leur interface de consultation sont intégrés. L'implémentation MCP antérieure a été retirée : la conception du microservice reprend à zéro et ne porte plus de promesse de transport, client, stockage de session ni d'outils.

## État des domaines

| Domaine | Acquis | Prochaine limite utile à lever |
| --- | --- | --- |
| Socle | Angular/Nginx, Gateway Express, KMS FastAPI, MongoDB, Superviseur ; cinq services | Dépendances/images reproductibles et recette du candidat exact |
| Exploitation | Readiness, panne/reprise, sauvegarde/restauration isolée, fonctionnement après préparation hors ligne | Build entièrement hors ligne ; automatiser une preuve répétable par révision |
| Identité | Sessions/RBAC sous Superviseur, jetons internes obligatoires, rôles MongoDB distincts | Durcissement DOC-23 : rotation à plusieurs clés et audit centralisé |
| Connaissances | CRUD, huit types, tags/technologies, favoris, relations, If-Match, sources et historique | Pièces jointes et attribution de chaque éditeur |
| Recherche | Recherche littérale avant pagination | DOC-29 : découpage, embeddings et index reconstructible lié aux versions |
| MCP | Aucun microservice actif | Reconcevoir les frontières, l'authentification, les transports, les outils, les données et la qualification avant toute implémentation |
| Ollama/RAG | Corpus synthétique et sonde locale disponibles | DOC-30 : choix d'un modèle donnant une réponse finale valide, puis orchestration et citations |
| Évaluation | Corpus synthétique de départ | DOC-32 : corpus métier approuvé, qualité factuelle, abstention et latence de bout en bout |
| RNCP/PostgreSQL | Fondation optionnelle et dix tables métier | PR #23 à reprendre ; DOC-43 bloque l'activation réelle à cause des références interbases |

## Ordre prioritaire

1. **Reconcevoir le microservice MCP** : fixer les responsabilités, l'identité, les transports, les frontières réseau, le cycle de vie des sessions, les outils et les critères d'admission avant de recréer du code ou une image.
2. **Rendre la recherche pertinente** : DOC-29. Découper par document/révision, conserver les sources et positions, versionner le modèle d'embedding et son digest, reconstruire l'index depuis MongoDB, invalider les entrées modifiées/supprimées. Comparer aux résultats littéraux sur les mêmes questions ; ne pas masquer les échecs par la génération.
3. **Qualifier puis intégrer Ollama** : DOC-30. Choisir un modèle installé compatible avec la VRAM et le contrat de réponse ; mesurer sortie finale, citations, abstention, latence à froid/à chaud et concurrence bornée. Ajouter ensuite le chemin recherche autorisée → contexte borné → génération.
4. **Transformer la démonstration en service exploitable** : DOC-32 et opérations. Recettes de panne/timeout/annulation, diagnostic sans contenu sensible, versions figées, restauration/reconstruction, seuils qualité/latence et parcours utilisateur manuel. MLflow n'est pas une condition du premier usage ; les rapports JSON versionnés suffisent pour commencer.

Le défaut de latence ciblée suivi par DOC-44/PR #27 reste un durcissement distinct, décrit comme non bloquant pour cette baseline. RNCP n'est pas un préalable au premier usage MCP et reste optionnel tant que DOC-43 n'est pas résolu. Ni fermeture de tickets, ni fusion, ni activation ne sont déduites d'un seul test local.

## Principes conservés

- Gateway unique point d'entrée HTTP ; le futur microservice MCP devra expliciter son intégration d'identité.
- Corpus partagé selon `knowledge.read`, sans promesse de cloisonnement par document.
- MongoDB source de vérité ; un futur index vectoriel est dérivé et reconstructible.
- Données et volumes existants préservés ; essais sur projets jetables distincts.
- Le MLD v0.2 décrit 56 tables logiques candidates, pas 56 tables déployées.

Historique : [[iterations/doc-41-producer-convergence]], [[operations/identity-migration]], [[operations/offline-runtime]], [[operations/backup-restore]], [[decisions/ADR-005-strategie-stockage]].
