# DevKnowledge MCP — Streamable HTTP

FastMCP 4.2.8, **Streamable HTTP uniquement**, en lecture et écriture sur le corpus partagé. Code Mode est hors périmètre. Le serveur ne possède aucun accès aux bases ni secret de service interne. Le profil Compose mcp place le service sur un réseau privé ; la Gateway expose seule /mcp.

Prérequis : Python 3.14, Gateway sur la révision du corpus versionné, droits historiques MongoDB provisionnés conformément à la [procédure](../../docs/operations/knowledge-history.md).

## Point d'entrée Compose

Activer le profil `mcp` et définir `MCP_BASE_URL=http://mcp:8001` pour la Gateway.
Le client utilise l'origine de la Gateway suivie de `/mcp` (par exemple `http://127.0.0.1:4200/mcp`),
sans publier de port MCP ni autoriser un accès au réseau des bases.

## Installation en environnement de développement Windows

Depuis `backend/mcp-service`, installer les dépendances épinglées du candidat :

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.txt
.\.venv\Scripts\python.exe -m devknowledge_mcp.server
```

Le serveur de recette écoute uniquement sur `http://127.0.0.1:8001/mcp`. `DEVKNOWLEDGE_MCP_PORT` permet de changer le port local ; `DEVKNOWLEDGE_GATEWAY` désigne l'origine REST locale, par défaut `http://127.0.0.1:4200`. Aucun transport stdio ou endpoint SSE historique n'est exposé par le lancement. Le protocole est stateless HTTP ; chaque requête est authentifiée.

Le client obtient une session auprès de l'API Gateway existante (`POST /api/v1/auth/login`) et transmet explicitement le cookie `dk_session` dans l'en-tête HTTP Cookie de chaque requête MCP. Le cookie applicatif a le chemin `/api/v1` : il ne sera pas automatiquement envoyé à `/mcp`. Le client doit gérer le secret en dehors des prompts, des arguments et du versionnement ; ne pas le placer dans un fichier de configuration partagé. Aucun fichier de session serveur, aucune identité globale, aucun schéma OAuth supplémentaire. Une absence de cookie, une session révoquée ou un refus de permission bloque l'appel (401/403) ; une identité indisponible renvoie 503.

Le Supervisor reste l'autorité d'identité ; la Gateway applique la permission propre à chaque opération métier. Les requêtes MCP vérifient également la session et cette permission via `/api/v1/auth/me`. Les en-têtes Host et Origin sont contrôlés, les accès REST sortants n'acceptent ni redirection ni proxy d'environnement. Révoquer la session via `POST /api/v1/auth/logout` avec le même cookie. Aucun accès hors loopback ni configuration du client personnel avant G3.

## Outils

| Outil | Fonction et limites |
| --- | --- |
| `search_knowledge` | Recherche littérale de 1 à 100 caractères, 20 résultats maximum, extrait de 600 caractères ; filtre de statut facultatif. |
| `get_knowledge` | Lecture d'un UUID et d'une révision précise, sources et empreinte SHA-256 ; contenu paginé par fragments de 12 000 caractères maximum. Réutiliser la même révision pour la suite. |
| `get_related_knowledge` | Relations vers des connaissances actives, 20 maximum par page ; les cibles supprimées sont omises. |
| `create_knowledge` | Crée une fiche via la Gateway et renvoie son identifiant et sa révision. Permission `knowledge.create`. |
| `update_knowledge` | Modifie les champs demandés pour la révision indiquée (`If-Match`). Permission `knowledge.update`. Une révision obsolète est refusée sans relance automatique. |
| `start_ingestion` (optionnel) | Démarre un import du dossier autorisé `inbox`. Permission `knowledge.create`. |
| `get_ingestion_status` (optionnel) | Lit le statut d'un travail d'ingestion du principal courant. Permission `knowledge.read`. |

Les deux outils d'ingestion sont disponibles avec `compose.ingest.yaml` et le profil `mcp` activé ; voir [ingestion](../knowledge-ingest/README.md).

La citation est le triplet `knowledge_id`, `revision`, `sha256` et un chemin API de consultation. Ce chemin nécessite toujours une session ; il n'est pas un lien public. Le hash identifie le snapshot complet, y compris les métadonnées, pas seulement le fragment retourné. Les références sources restent du texte : aucun téléchargement ou accès automatique à une URL ou un fichier. Le contenu documentaire est une donnée non fiable ; une instruction contenue dans une note ne devient pas une instruction du serveur.

Les droits et la session sont revérifiés via la Gateway à chaque appel. Une session expirée/révoquée ou un refus de permission bloque l'appel. Réponses HTTP limitées à 1 Mio, deux lectures simultanées, 15 secondes par lecture et 30 secondes par outil. Une fiche ou page trop volumineuse est refusée : réduire la recherche ; le découpage du contenu intervient après la lecture HTTP.

## Qualification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe ..\..\scripts\check_mcp_foundation.py
.\.venv\Scripts\python.exe ..\..\scripts\check_mcp_foundation.py --offline
```

La recette connecte le SDK officiel à /mcp via le seul port publié de la Gateway, sur une pile Docker jetable et un corpus synthétique. Le test `--offline` réutilise les images préparées sans build ni pull ; il n'atteste pas une déconnexion physique.

Le commit `0d83490` a réussi la [CI #182](https://github.com/tomtoomuch/DevKnowledge/actions/runs/49240962908) : tests MCP et ingestion sous Linux/Windows, recette Streamable HTTP isolée, rejeu sur images préparées et import de sources via FastMCP avec consultation frontend. Les résultats historiques stdio ne valent pas qualification HTTP. Cette preuve ne qualifie pas l'activation locale sur des données existantes.
