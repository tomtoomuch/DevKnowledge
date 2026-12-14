# Architecture générale de DevKnowledge

## 1. Objectif et principes

DevKnowledge est une application métier locale destinée à organiser, classer, rechercher et exploiter les connaissances acquises en formation et en pratique. L'assistant IA cible doit s'appuyer sur un corpus autorisé, citer les passages utilisés et reconnaître les limites de ses informations.

- Local-first : fonctions essentielles disponibles localement.
- Responsabilités séparées et contrats interservices explicites.
- Gateway unique point d'entrée HTTP externe, y compris Angular et MCP.
- Authentification, autorisation, validation et gestion des secrets par défaut.
- Données versionnées et traçabilité Git des décisions, recettes et preuves.

## 2. Architecture implémentée — état de référence au 14 décembre 2026

Référence fonctionnelle : `chat` `0d83490`, [CI #182](https://github.com/tomtoomuch/DevKnowledge/actions/runs/49240962908) réussie. La branche `dev` conserve la baseline du 30 novembre. Le succès CI sur une pile isolée ne signifie pas que les profils optionnels sont activés sur une installation donnée. Voir la [feuille de route](../roadmap.md) pour le suivi des validations.

| Composant | Technologie | Rôle / activation |
| --- | --- | --- |
| Frontend | Angular / Nginx | Interface privée derrière la Gateway ; connaissances, comptes, monitoring et import de sources |
| API Gateway | Node.js / Express | Entrée HTTP locale unique ; contrôle d'accès et routage |
| Superviseur | Node.js | Autorité d'identité locale, RBAC, sessions, JWT internes ; sondes et métriques SQLite |
| KMS | Python / FastAPI | CRUD métier, sources déclaratives, révisions et recherche littérale |
| MongoDB | MongoDB 8 | Connaissances, historique et identité ; comptes applicatifs distincts |
| MCP | FastMCP 4.2.8 | Streamable HTTP derrière la Gateway, profil `mcp` optionnel ; aucun accès direct aux bases |
| Knowledge Ingest | Python | Overlay `compose.ingest.yaml` optionnel ; extraction de sources versionnées vers SQLite dédié |
| RNCP / PostgreSQL | PostgreSQL, API KMS optionnelle | Fondation relationnelle présente ; activation réelle conditionnée par DOC-43 |

Le Compose standard démarre cinq services ; le profil MCP et l'overlay d'ingestion ajoutent chacun un service. PostgreSQL est un overlay distinct.

```mermaid
flowchart TB
    U["Utilisateur"] --> G["API Gateway · localhost:4200"]
    A["Agent MCP"] -->|"/mcp"| G
    G -->|dmz| UI["Angular / Nginx"]
    G -->|internal| S["Superviseur"]
    G -->|internal| K["KMS FastAPI"]
    S --> M[("MongoDB")]
    K --> M
    S --> SM[("SQLite métriques")]
    G <-->|mcp-private| MCP["FastMCP (optionnel)"]
    G -->|ingest-private| I["Knowledge Ingest (optionnel)"]
    I --> IS[("SQLite ingest-state")]
    Inbox["Dossier inbox en lecture seule"] --> I
```

Seule la Gateway publie un port, lié à localhost. Le Compose standard déclare `dmz`, `internal` et `mcp-private` ; l'overlay d'ingestion ajoute `ingest-private`. Seule la Gateway relie ces réseaux. Le Superviseur émet les jetons internes limités ; le KMS les vérifie. Les gardes IP internes sont complémentaires, pas une preuve cryptographique de l'identité. Le durcissement DOC-23 (rotation multiclés, signatures asymétriques, audit centralisé) reste distinct.

L'ingestion reçoit uniquement un identifiant de source autorisé, pas un chemin hôte arbitraire. Elle lit le dossier `inbox`, extrait des passages citables et conserve leurs versions, sans écrire dans le KMS. Le flux interne `/index-feed` est préparé pour un consommateur RAG (jeton dédié, désactivé sans configuration) ; aucun RAG n'est encore raccordé.

Contrats détaillés : [Gateway et réseaux](gateway-kms.md), [MCP](../../backend/mcp-service/README.md), [ingestion](../../backend/knowledge-ingest/README.md), [historique KMS](../operations/knowledge-history.md), [identité](../operations/identity-migration.md).

## 3. Architecture cible — à construire ou qualifier

| Composant | Cible à confirmer / limite |
| --- | --- |
| RAG Service | Recherche autorisée, récupération des passages et génération avec citations ; intégration non implémentée |
| Embeddings / index vectoriel | Worker Python, index dérivé et reconstructible ; ChromaDB envisagé, choix à qualifier |
| Runtime IA | Ollama, modèle local à qualifier sur les ressources disponibles |
| Évaluation / MLOps | Corpus de référence, mesures de qualité et de latence ; MLflow envisagé |
| Persistance métier | PostgreSQL retenu pour les futurs domaines relationnels par ADR-005 ; migration MongoDB à définir |
| Identité | Superviseur local actuel ; OIDC/OAuth éventuel, non implémenté |

```mermaid
flowchart LR
    G["Gateway"] -.-> R["RAG à développer"]
    K["KMS / MongoDB"] -.->|corpus autorisé| R
    I["Knowledge Ingest"] -.->|index-feed interne| E["Découpage / embeddings"]
    K -.-> E
    E -.-> V[("Index vectoriel reconstructible")]
    R -.-> V
    R -.-> O["Ollama"]
```

Ce diagramme représente la cible et non un déploiement. La persistance SQLite de l'ingestion est un choix du premier incrément, distinct de la persistance métier. Voir [ADR-004](../decisions/ADR-004-superviseur-identite-securite.md) et [ADR-005](../decisions/ADR-005-strategie-stockage.md).
