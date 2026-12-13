# Sources, historique et MCP — exploitation du premier lot

État : candidat local du 1er décembre 2026, branche `codex/knowledge-mcp-foundation`, basé sur `chat` `337d0c0`. Le choix historique était un client local stdio et le corpus partagé actuel. La migration G1/G2 cible FastMCP 4.2.8 et Streamable HTTP uniquement ; consulter le guide MCP actuel.

## Données et contrat

Chaque connaissance accepte jusqu'à 16 sources déclaratives : titre, référence et localisation facultative. Angular permet de les ajouter/retirer avec les droits d'édition habituels et `If-Match`. Les références sont affichées comme texte, sans exécution ni téléchargement. Aucune pièce jointe n'est importée.

Avant PATCH ou suppression conditionnelle, le KMS archive le document déjà enregistré dans `knowledge_revisions`, avec une clé unique connaissance/révision et un hash SHA-256 de sa sérialisation canonique. Le rôle MongoDB KMS peut ajouter/lire ces archives, mais pas les modifier/supprimer. Le CAS existant conserve un seul gagnant en cas de concurrence. Une archive indisponible ou incohérente bloque l'écriture. Une écriture perdante peut laisser l'archive de la version courante ; elle n'archive jamais un contenu non enregistré.

Les fiches anciennes restent lisibles avec `sources=[]`. Leur version actuelle est consultable ; l'historique antérieur à ce lot n'est pas reconstitué. La capture débute lors de la première modification. L'API exige une connaissance encore active et `knowledge.read` pour consulter les versions. Une suppression logique rend tout son historique inaccessible via l'application, sans effacer les archives physiques. Il n'y a pas de restauration de version ni de politique de purge dans ce lot. Les archives conservent le créateur présent dans le snapshot ; elles ne constituent pas encore un journal d'attribution de chaque éditeur.

Routes GET via Gateway : `/api/v1/knowledges/{uuid}/revisions` et `/api/v1/knowledges/{uuid}/revisions/{version}`. Les écritures existantes gardent leurs préconditions et droits. Le hash est une preuve d'identité du snapshot, pas une signature ni une preuve externe de véracité.

## Installation existante : migration explicite

L'ajout de la collection impose de nouveaux privilèges au rôle KMS. **Ne pas simplement redémarrer les nouvelles images sur l'ancien rôle** : la création des index échouerait. Aucune migration des données réelles n'a été exécutée dans cette tâche.

1. Conserver les anciennes images/configurations et préparer les nouvelles. Utiliser exactement le projet Compose existant ; interdire les écrivains externes pendant la bascule.
2. Créer une sauvegarde dans un dossier neuf avec `python scripts/mongodb_backup.py backup <dossier> --project <projet> --env-file <configuration>`.
3. Exécuter `python scripts/provision_identity_owners.py --project <projet> --env-file <configuration> --backup <dossier> --add-knowledge-revisions`. Le script arrête les écrivains, vérifie que les documents correspondent toujours à la sauvegarde, teste sa restauration isolée, puis ajoute uniquement les privilèges d'historique au rôle connu. Un rôle inattendu est refusé. Les écrivains restent arrêtés.
4. Démarrer les images candidates avec le même projet et ses volumes. Vérifier readiness, login, lecture, édition conditionnelle, consultation de l'ancienne version, puis révocation MCP sur une fiche de recette.
5. Connecter le client via le [guide MCP](../../backend/mcp-service/README.md). La connexion réclame les identifiants locaux de l'utilisateur et n'est pas automatisée avec ses données réelles.

Sur volume neuf, le provisionnement initial inclut les droits d'historique. Ne jamais utiliser `down --volumes` sur une installation à conserver. Les archives sont incluses dans les sauvegardes génériques des collections MongoDB. Un retour à un ancien écrivain après activation interrompt la garantie de capture : conserver les archives et planifier une nouvelle qualification avant reprise de cette garantie.

## Ollama et évaluation

`tests/ai/corpus.json` contient 12 documents entièrement synthétiques et 24 cas : citations, statuts, contradictions, absence de réponse, reformulations et injection documentaire. La recette MCP mesure la recherche littérale. Elle ne mesure pas un RAG.

`scripts/probe_ollama.py --model <modèle-déjà-installé> --models-dir <stockage-existant>` lance un serveur séparé sur loopback, cloud désactivé, sans pull ni modification des modèles. À exécuter avec le Python du venv MCP. Un seul modèle, contexte 4096, une génération simultanée, sortie bornée et délai 90 secondes par défaut. Il fournit explicitement du contexte synthétique au modèle ; ses vérifications de mots-clés et de citations sont indicatives. Les rapports distinguent transport, format, abstention et contenu. La recette stoppe ses propres processus.

Les essais actuels ne désignent pas encore un modèle de production. Avant intégration : retenir un digest précis sur des réponses valides/citées, mesurer latence à froid/à chaud et VRAM, puis tester le chemin recherche → contexte autorisé → réponse. Un index sémantique doit être reconstructible, lié à la révision/hash, et invalidé à la modification ou suppression. MongoDB reste la source de vérité.
