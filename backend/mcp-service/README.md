# DevKnowledge MCP local

Premier lot en lecture seule construit avec **FastMCP 4.2.6**, transport **stdio**, corpus partagé entre les comptes ayant `knowledge.read`. Le serveur utilise la Gateway existante ; il ne possède ni accès MongoDB, ni secret de service interne, ni outil d'écriture. Ollama n'est pas nécessaire pour utiliser ces outils depuis un client MCP.

Prérequis : Python 3.14, Gateway locale sur cette révision, droits MongoDB de l'historique provisionnés. Pour une installation existante, suivre d'abord la [procédure de migration](../../docs/operations/knowledge-mcp.md). Ce candidat ne met pas à jour automatiquement une installation existante.

## Installation et connexion Windows

Depuis `D:\DevKnowledge\backend\mcp-service` :

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.txt
New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\DevKnowledge" | Out-Null
.\.venv\Scripts\python.exe -m devknowledge_mcp.login --gateway http://127.0.0.1:4200 --session-file "$env:LOCALAPPDATA\DevKnowledge\reader.session"
```

Le nom du compte puis le mot de passe sont demandés interactivement. Préférer un compte READER. Le mot de passe ne figure pas dans les arguments. Le fichier contient une session opaque chiffrée par Windows DPAPI, liée au compte Windows et à l'origine Gateway. Sur POSIX, le fichier appartient à l'utilisateur et porte le mode `0600` ; il n'est pas chiffré par ce module. Ne pas le versionner ni le partager.

Dans la configuration de lancement du client MCP, utiliser ces champs (adapter le chemin absolu de la session ; les clients n'expansent pas tous les variables d'environnement) :

```json
{
  "command": "D:\\DevKnowledge\\backend\\mcp-service\\.venv\\Scripts\\python.exe",
  "args": ["-m", "devknowledge_mcp.server"],
  "cwd": "D:\\DevKnowledge\\backend\\mcp-service",
  "env": {
    "DEVKNOWLEDGE_GATEWAY": "http://127.0.0.1:4200",
    "DEVKNOWLEDGE_SESSION_FILE": "C:\\Users\\Utilisateur\\AppData\\Local\\DevKnowledge\\reader.session"
  }
}
```

Ce fragment est le contrat de lancement de l'orchestrateur maison : il doit démarrer un processus MCP par session utilisateur et ne jamais mettre `reader.session` dans un prompt, une trace de modèle ou un journal. Aucun port MCP n'est ouvert. `stdout` appartient au protocole ; les journaux vont sur `stderr`. La Gateway doit être une origine HTTP(S) littérale `127.0.0.1` ou `::1`, avec un port explicite. Les redirections et proxies d'environnement sont désactivés.

L'orchestrateur peut appeler Ollama séparément, après une lecture MCP autorisée. Il transmet au modèle uniquement les extraits et citations retournés par les outils, puis conserve avec la réponse les triplets `knowledge_id`, `revision`, `sha256`. Ollama ne reçoit ni session DevKnowledge, ni accès MongoDB, ni pouvoir d'appeler les outils d'écriture ; son choix de modèle est indépendant de ce serveur stdio.

## Outils

| Outil | Fonction et limites |
| --- | --- |
| `search_knowledge` | Recherche littérale de 1 à 100 caractères, 20 résultats maximum, extrait de 600 caractères ; filtre de statut facultatif. |
| `get_knowledge` | Lecture d'un UUID et d'une révision précise, sources et empreinte SHA-256 ; contenu paginé par fragments de 12 000 caractères maximum. Réutiliser la même révision pour la suite. |
| `get_related_knowledge` | Relations vers des connaissances actives, 20 maximum par page ; les cibles supprimées sont omises. |

La citation est le triplet `knowledge_id`, `revision`, `sha256` et un chemin API de consultation. Ce chemin nécessite toujours une session ; il n'est pas un lien public. Le hash identifie le snapshot complet, y compris les métadonnées, pas seulement le fragment retourné. Les références sources restent du texte : aucun téléchargement ou accès automatique à une URL ou un fichier. Le contenu documentaire est une donnée non fiable ; une instruction contenue dans une note ne devient pas une instruction du serveur.

Les droits et la session sont revérifiés via la Gateway à chaque lecture. Une session expirée/révoquée ou un refus de permission bloque l'appel. Réponses HTTP limitées à 1 Mio, deux lectures simultanées, 15 secondes par lecture et 30 secondes par outil. Une fiche ou page trop volumineuse est refusée : réduire la recherche ; le découpage du contenu intervient après la lecture HTTP.

Pour révoquer cette session et supprimer le fichier :

```powershell
.\.venv\Scripts\python.exe -m devknowledge_mcp.login --gateway http://127.0.0.1:4200 --session-file "$env:LOCALAPPDATA\DevKnowledge\reader.session" --logout
```

Une révocation par l'administrateur peut laisser un fichier local inutilisable. Supprimer alors explicitement ce fichier, puis se reconnecter. Ne pas transmettre une session au modèle dans un prompt.

## Qualification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe ..\..\scripts\check_mcp_foundation.py
.\.venv\Scripts\python.exe ..\..\scripts\check_mcp_foundation.py --offline
```

Les deux dernières commandes créent une pile Docker jetable et un corpus synthétique. Le client FastMCP lance réellement le serveur stdio, dans ses modes `auto` et `legacy`. `--offline` réutilise les images préparées sans build ni pull ; le réseau DMZ conserve sa topologie normale, ce test n'atteste pas une déconnexion physique. Résultats sous `test-results/dk-mcp-foundation-*/summary.json`.

Ce lot ne comporte pas de recherche sémantique, d'embeddings, de génération Ollama intégrée, de pièces jointes, de corpus privés par compte, de transport MCP distant ni de configuration automatique du client personnel.
