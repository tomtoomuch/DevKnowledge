# Ingestion locale de DevKnowledge

Le conteneur `knowledge-ingest` est optionnel. Il lit un seul dossier déclaré (`inbox`), monté en lecture seule. Pas de téléchargement, exécution de code, écriture dans le KMS ou activation automatique d’un RAG. Fournir un dossier d'exports choisi, sans secrets ni données non destinées à l'indexation. Aucun chemin hôte ne peut être fourni depuis Angular ou MCP.

1. Partir de la branche `chat`, conserver la configuration existante, et définir dans l'environnement ou le fichier Compose privé :
   - `INGEST_SOURCE_DIR` : chemin absolu vers un dossier d’import existant.
   - `INGEST_SERVICE_TOKEN` : valeur privée aléatoire de 32 à 128 caractères URL-safe.
   - Pour le RAG seulement, `INGEST_FEED_TOKEN` : autre valeur privée de même format. Sans elle, le flux est désactivé.
   - Pour le pilotage par agent, configurer aussi `MCP_BASE_URL=http://mcp:8001` et ajouter `--profile mcp` à la commande.
2. Sur une pile de développement dédiée, lancer :
   ```sh
   docker compose -f compose.yaml -f compose.ingest.yaml up -d --build
   ```
3. Ouvrir Angular via la Gateway et choisir **Import de sources**. Un compte avec `knowledge.create` peut lancer un import ; `knowledge.read` permet de consulter son historique. Le bouton **Actualiser** relit le bilan ; chaque utilisateur ne voit que ses propres travaux.
4. Si le profil MCP est actif, le même compte appelle `start_ingestion({"source_id":"inbox"})`, puis `get_ingestion_status({"job_id":"…" })` via la route MCP existante de la Gateway.

Le stockage initial utilise SQLite sur le volume Docker dédié `ingest-state`. Le catalogue, les sources originales et le flux de publication restent dans la même transaction, sans migration de MongoDB ni modification des fiches métier. Ce choix du premier incrément ne fait pas partie du contrat externe.

Le RAG (à raccorder) appelle en interne `GET /index-feed?after=0` sur `http://knowledge-ingest:8010` avec son propre jeton Bearer. Une réponse contient zéro ou une version complète, `next_cursor`, un `file_id` stable, la version, le chemin relatif, le SHA-256 et les passages citables. Ne confirmer le curseur qu’après indexation. Il n’existe pas de route publique équivalente. Un import ne supprime pas les sources absentes et n’efface pas leur ancienne version sur erreur ; le retrait explicite est hors périmètre.

Formats : MD, TXT, Python, TypeScript (Angular inclus), JavaScript, PHP, SQL, SQLite3, JSON, CSV, HTML, XML et SVG. Détection par extension. Le découpage du code est léger et basé sur des lignes et débuts de déclarations, pas un AST. Pour SQLite3, placer un export autonome et stable, sans journal ni WAL : seule la structure est indexée dans cet incrément. Le SVG expose les titres, descriptions et textes, pas une interprétation graphique. Fichiers textuels UTF-8, liens symboliques ignorés ou refusés, 1 Mio par fichier, 500 fichiers et 32 Mio lus par import. Les noms sensibles courants sont filtrés, sans garantie de détection exhaustive des secrets.

Tests :
```sh
python -m unittest discover -s backend/knowledge-ingest -v
python scripts/check_mcp_foundation.py --with-ingest
python scripts/check_mcp_foundation.py --with-ingest --offline
```
La recette Docker requiert les dépendances épinglées du client MCP et ne lit que des fixtures.
