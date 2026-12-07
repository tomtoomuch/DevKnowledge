# Sources et historique des connaissances — exploitation

Les connaissances peuvent comporter jusqu'à 16 sources déclaratives : titre, référence et localisation facultative. Angular permet de les ajouter ou retirer avec les droits d'édition habituels et `If-Match`. Les références sont du texte, sans exécution ni téléchargement.

Avant une modification ou suppression conditionnelle, le KMS archive le document enregistré dans `knowledge_revisions`, avec une clé unique connaissance/révision et une empreinte SHA-256 de sa sérialisation canonique. Le rôle MongoDB KMS peut ajouter et lire ces archives, mais pas les modifier ni les supprimer. Une archive indisponible ou incohérente bloque l'écriture.

Les routes de consultation sont `/api/v1/knowledges/{uuid}/revisions` et `/api/v1/knowledges/{uuid}/revisions/{version}`. Elles nécessitent `knowledge.read`; une suppression logique rend l'historique indisponible via l'application, sans effacer les archives physiques.

## Installation existante : migration explicite

L'ajout de la collection impose de nouveaux privilèges au rôle KMS. Ne pas redémarrer des images récentes sur l'ancien rôle.

1. Conserver les anciennes images et la configuration, puis préparer les nouvelles avec le même projet Compose.
2. Créer une sauvegarde dans un dossier neuf avec `python scripts/mongodb_backup.py backup <dossier> --project <projet> --env-file <configuration>`.
3. Exécuter `python scripts/provision_identity_owners.py --project <projet> --env-file <configuration> --backup <dossier> --add-knowledge-revisions`.
4. Démarrer les images candidates avec les mêmes volumes, puis vérifier readiness, login, lecture, édition conditionnelle et consultation d'une ancienne version.

Sur volume neuf, le provisionnement initial inclut les droits d'historique. Ne jamais utiliser `down --volumes` sur une installation à conserver.
