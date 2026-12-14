# Communication obligatoire : Angular → Gateway → Superviseur / KMS

## Contrat des flux — Gateway point d'entrée unique

**Tout trafic extérieur (frontend Angular inclus) arrive d'abord au
Gateway Express.** Son port interne `GATEWAY_PORT` (3000 par défaut)
est l'unique port publié localement, sous
`127.0.0.1:${FRONTEND_PORT:-4200}`.

```text
Navigateur --HTTP localhost:4200/4201--> Gateway Express
                                             |
                    +------------------------+-----------------------+
                    | dmz                    | internal              | internal
                    v                        v                       v
              Angular/Nginx             Superviseur               KMS FastAPI
              (HTML, JS, CSS)        (identité, sessions,       (métier, vérification
                                     émission des JWT)          des JWT internes)
                                             |                       |
                                             +------ MongoDB --------+
                                              comptes distincts

Seule la Gateway publie un port hôte.
```

Les ressources du frontend passent par un reverse-proxy **GET/HEAD**
dans Express vers `http://frontend:80` sur `dmz`. Aucun cookie
de session ni jeton utilisateur n'est transmis à Nginx. Les URL
`/api/v1/*` sont prises en charge par la Gateway elle-même puis
relayées au Superviseur pour l'identité et les comptes, ou au KMS avec un jeton interne pour le métier, sur `internal` après authentification et contrôle RBAC.
Les chemins inconnus sous `/api/` ou `/health/` retournent 404
sans tomber dans la page Angular.

Nginx reste privé, relié exclusivement à `dmz`, et rejette `/api/`.
L'interface Angular utilise uniquement des URL relatives
`/api/v1/*` vers le Gateway. Les autres microservices n'ont aucun
port publié sur l'hôte. La Gateway est seule à relier `dmz` et `internal`. Le Compose standard déclare également `mcp-private` (réseau interne), et l'overlay d'ingestion ajoute `ingest-private` (réseau interne). Ces liaisons optionnelles ne créent aucun port hôte supplémentaire.

Le KMS et le Supervisor ont leurs gardes provisoires de pairs réseau :
sur `/api/v1`, KMS n'accepte que la Gateway ; ses sondes
`/health` et `/health/ready` acceptent également le Supervisor,
ainsi que l'adresse loopback pour le healthcheck local. Le Supervisor
n'accepte `/snapshot` que depuis le KMS ; son `/health` est réservé
à son propre healthcheck loopback. Les appels inattendus reçoivent 404.
MongoDB n'expose pas de route HTTP ; son accès requiert les identifiants
MongoDB applicatifs.

Ces contrôles d'origine utilisent les adresses IP obtenues par le DNS
interne Docker. Uvicorn ignore les en-têtes proxy entrants pour déterminer
l'adresse du pair : ils ne prouvent **pas** l'identité cryptographique
du service appelant et ne protègent pas contre un conteneur compromis
ayant des privilèges réseau élevés. Le circuit d'identité utilise également une clé partagée Gateway/Superviseur et des jetons HS256 émis par le Superviseur pour le KMS. Les gardes échouent de
façon sécurisée si la résolution DNS interne échoue.

## Relais optionnels MCP et ingestion

- Profil `mcp` : `MCP_BASE_URL=http://mcp:8001`, route `/mcp` en Streamable HTTP. FastMCP communique avec la Gateway sur `mcp-private`, sans accès direct aux bases. Les permissions sont revérifiées via la Gateway ; voir [contrat MCP](../../backend/mcp-service/README.md).
- Overlay `compose.ingest.yaml` : la Gateway communique avec `knowledge-ingest:8010` sur `ingest-private`. Les routes `/api/v1/sources`, `/api/v1/ingestions` et `/api/v1/ingestions/{job_id}` contrôlent l'identité et les droits ; les travaux sont propres à leur utilisateur. L'overlay ajoute aussi deux outils si le profil MCP est activé. Le flux `/index-feed` est interne et n'est pas relayé publiquement ; voir [contrat ingestion](../../backend/knowledge-ingest/README.md).

## Authentification et autorisation

La Gateway porte la responsabilité du contrôle d'accès HTTP externe :
vérification du cookie de session opaque `dk_session`, interrogation
du référentiel d'identité du Superviseur et vérification des permissions
avant tout relais métier. Les identifiants et sessions persistent dans MongoDB sous l'autorité du Superviseur. Le KMS vérifie la signature, l'audience, l'expiration et la permission du jeton interne. Les routes d'identité KMS sont absentes en mode obligatoire. La création du premier administrateur se fait par `scripts/bootstrap_supervisor.py`, jamais par une route publique. Voir [la migration identité](../operations/identity-migration.md).

Voir [le guide Authentification et ports](../operations/auth-gateway.md).

## Relais HTTP

Les chemins sont déclarés explicitement dans Express, en particulier
`/api/v1/knowledges`, `/api/v1/auth/*`, les catalogues et
`GET /api/v1/monitoring/services`. Les routes métier CRUD acceptent
seulement la collection et un segment d'identifiant, avec les méthodes
et les contrôles d'accès requis. La Gateway ne relaie pas les routes
arbitraires du KMS et refuse de servir l'application Angular
pour les routes API inexistantes.

Seuls les en-têtes autorisés transitent ; le cookie de session `dk_session` est envoyé uniquement au Superviseur. Le KMS reçoit le jeton interne émis pour la requête, jamais le cookie, le bearer navigateur ou des identités déclarées par le navigateur. Taille du corps métier plafonnée
à 1 Mio ; délais, réponses de panne et validation suivent le contrat
du relais Node existant. Les requêtes de connexion sont ralenties et
les écritures cross-origin refusées.

`GET /health` est une liveness indépendante ; `GET /health/frontend` sonde Nginx via la DMZ. En mode `supervisor`, `GET /health/ready` agrège en parallèle les deux dépendances ci-dessous. Le mode legacy conserve la sonde KMS historique. Les réponses publiques ne contiennent aucun secret.
La surveillance agrégée se consulte, après authentification, par
`GET /api/v1/monitoring/services`.

## Contrat natif de readiness (DOC-41)

| Sonde interne | Succès requis |
| --- | --- |
| KMS `GET /health/ready` | 200, JSON status=ok, service=api-kms, dependency=mongodb |
| Superviseur `GET /internal/v1/health/ready` | 200, JSON status=ok, service=supervisor, mode=active, dependency=mongodb |

La seconde exige le pair Gateway autorisé et `x-service-key` valide (comparaison constante). Mauvais pair/méthode/URL : 404 ; clé invalide : 401 ; mode shadow ou échec de lecture : 503 ; disabled : handler absent. Aucun cookie, JWT, mot de passe ou en-tête client n'est relayé. Huit lectures parallèles `findOne` avec projection _id et timeoutMS 2500 : sessions, users, user_roles, roles, role_permissions, permissions, auth_bootstrap, identity_admin_mutex. Un résultat vide est acceptable ; les sondes simultanées sont mutualisées. Aucun write, bootstrap, réparation, réconciliation ou déverrouillage.

Gateway impose le statut 200, le type JSON et les champs attendus, limite chaque corps à 2048 octets, refuse les redirections, borne les requêtes (4000 ms par défaut) et répond avec Cache-Control: no-store. Succès : `{"status":"ok","service":"api-gateway","dependencies":{"kms":"ok","supervisor":"ok"}}`. Échec d'une dépendance : HTTP 503 `{"status":"error","service":"api-gateway"}`. Les réponses ne divulguent pas la cause interne.

La readiness ne certifie ni les écritures, ni le schéma, ni l'intégrité de tous les documents/grants, ni l'absence de marqueur métier. D036/D037 bloquent l'initialisation avant écoute HTTP si la reprise échoue ; en exploitation, un compte pending est refusé indépendamment de la readiness globale. Compose peut bloquer le démarrage du Gateway ; s'il tourne déjà, l'accès protégé échoue sans fallback. Voir [récupération](../operations/identity-migration.md).

Les gardes DNS restent fail-closed. Le KMS autorise ses sondes loopback indépendamment de la résolution des pairs ; une sonde distante peut échouer si le Superviseur n'est plus résolu. Les délais DNS KMS sont de 1 s par nom ; le garde Superviseur ne définit pas lui-même un délai DNS explicite. Le budget de sonde Gateway de 4 s et celui du healthcheck HTTP de 4 s peuvent se chevaucher (R-CONV-01, injection de latence non qualifiée). Ne pas assimiler les tests de panne à une preuve exhaustive de latence.

## Vérification

```bash
docker compose --env-file .env config --quiet
docker compose --env-file .env ps
```

Dans `ps`, **seule la Gateway** présente un port hôte lié à
`127.0.0.1` (4200 vers 3000 par défaut).
Frontend, KMS, MongoDB, Supervisor et les services optionnels MCP et ingestion n'ont aucun port publié.
Pour inspecter un service de manière autorisée, employer
`docker compose exec` sur son conteneur ; ne pas publier directement
ses ports. L'ancienne superposition `compose.debug.yaml` de
publication du KMS a été retirée.

La CI est configurée pour vérifier la topologie, la propagation HTTP par la
Gateway, les refus d'accès, les jetons interservices et les scénarios de reprise.
La signature asymétrique et la rotation à clés multiples restent un lot de
durcissement distinct de la migration qualifiée localement.
