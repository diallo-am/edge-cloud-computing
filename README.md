# Edge–Cloud Computing

Projet de collecte et de traitement de données de capteurs IoT selon une architecture Edge/Cloud. Le dépôt contient un simulateur de capteurs (Microservice A), le traitement local (Microservice B), la synchronisation avec l’API Cloud (Microservice C) et l’API Cloud de stockage, avec une orchestration Docker Compose pour exécuter le flux complet.

## Architecture

```text
Capteur simulé / Microservice A
                 │
                 ▼
       Microservice B (Edge)
       :8001 — traitement local
       alertes, buffer, agrégats
                 │
                 └── agrégat (toutes les 5 min)
                                      │
                                      ▼
                          Microservice C
                          file SQLite + reprises
                                      │
                                      ▼
                           API Cloud — :8000
                           validation et stockage
                                      │
                                      ▼
                               PostgreSQL — :5432
```

Le Microservice A génère et filtre les mesures avant de les envoyer au service Edge. B compare cinq capteurs à des seuils, conserve les mesures dans un buffer en mémoire et calcule les moyennes à la demande. C interroge B, met les agrégats en file persistante puis les transmet à l’API Cloud, qui les enregistre dans PostgreSQL.

## Contenu du dépôt

| Chemin | Rôle |
|---|---|
| `microservice-a/main.py` | Simulateur IoT : génération des mesures, filtrage exponentiel des vecteurs et envoi à B. |
| `microservice-a/requirements.txt` | Dépendances Python du Microservice A. |
| `microservice-a/Dockerfile` | Image Docker du Microservice A. |
| `microservice-a/test_microservice.py` | Tests unitaires de génération, contrat de données et filtrage. |
| `microservice-c/main.py` | Synchronisation périodique Edge–Cloud avec file d’attente SQLite et reprises. |
| `microservice-c/requirements.txt` | Dépendances Python du Microservice C. |
| `microservice-c/Dockerfile` | Image Docker du Microservice C. |
| `microservice-c/test_microservice.py` | Tests de validation du contrat Cloud et de persistance de la file. |
| `docker-compose.yml` | Orchestration de bout en bout des quatre services applicatifs et PostgreSQL. |
| `.env.example` | Exemple de paramètres pour l’orchestration complète. |
| `edge-microservice/main.py` | API FastAPI Edge : validation, détection d’alertes, buffer et agrégation. |
| `edge-microservice/test_microservice.py` | Script de tests d’intégration manuels du service Edge. |
| `edge-microservice/requirements.txt` | Dépendances Python du service Edge. |
| `edge-microservice/Dockerfile` | Image Docker du service Edge. |
| `edge-microservice/docker-compose.yml` | Lancement local du service Edge avec Docker Compose. |
| `edge-microservice/deployment.yaml` | Deployment et Service Kubernetes dans l’espace de noms `edge`. |
| `api-cloud/main.py` | API FastAPI Cloud : réception, consultation et contrôle de santé. |
| `api-cloud/models.py` | Modèles SQLAlchemy et schémas Pydantic des mesures. |
| `api-cloud/database.py` | Connexion PostgreSQL et gestion des sessions SQLAlchemy. |
| `api-cloud/requirements.txt` | Dépendances Python de l’API Cloud. |
| `api-cloud/Dockerfile` | Image Docker de l’API Cloud. |
| `api-cloud/docker-compose.yml` | API Cloud et base PostgreSQL avec volume persistant. |
| `api-cloud/cloud-api-nginx` | Exemple de configuration Nginx en HTTPS, configuré pour un domaine précis. |
| `PVCE09.pdf` | Rapport technique « Projet 09 : Déploiement et traitement distribué avec Edge Computing », qui décrit l’architecture visée plus large (ESP32/Microservice A, K3s sur Raspberry Pi, Microservice B, API Cloud Azure, Microservice C et tableau de bord). Plusieurs de ces composants décrits dans le rapport ne sont pas présents dans ce dépôt. |
| `LICENSE` | Licence MIT. |

## Prérequis

- Python 3.11 pour une exécution directe.
- Docker avec le greffon Docker Compose pour les lancements conteneurisés.
- Pour le déploiement Kubernetes : un cluster avec l’espace de noms `edge` et l’image du service Edge disponible sur ses nœuds.
- Pour exécuter le script de test Edge : le paquet Python `requests` (il ne figure pas dans le fichier de dépendances du service).

## Lancer le flux complet

Depuis la racine du dépôt, créez un fichier `.env` à partir de l’exemple puis remplacez les valeurs de démonstration, en particulier le mot de passe PostgreSQL et la clé partagée par C et l’API Cloud :

```powershell
Copy-Item .\.env.example .\.env
notepad .\.env
docker compose up --build -d
```

Cette orchestration démarre PostgreSQL, l’API Cloud, B, puis A et C. A envoie par défaut une mesure par seconde; C demande un agrégat à B toutes les 300 secondes. Pour observer une synchronisation plus rapidement en environnement de développement, réglez `POLL_INTERVAL_SECONDS=10` dans `.env` avant de démarrer.

Les services exposés sur la machine sont liés à `localhost` : API Cloud `http://localhost:8000`, B `http://localhost:8001`, état de A `http://localhost:8002/health` et état de C `http://localhost:8003/health`. PostgreSQL utilise `localhost:5432`. Consultez les journaux avec :

```powershell
docker compose logs -f microservice-a microservice-b microservice-c cloud-api
```

Arrêtez les conteneurs en conservant les volumes PostgreSQL et la file de C :

```powershell
docker compose down
```

## Lancement avec Docker Compose

### Service Edge

Depuis la racine du dépôt :

```powershell
docker compose -f .\edge-microservice\docker-compose.yml up --build -d
```

Le service écoute sur le port `8001`. Vérifiez son état :

```powershell
Invoke-RestMethod http://localhost:8001/health
```

Pour arrêter le service :

```powershell
docker compose -f .\edge-microservice\docker-compose.yml down
```

### API Cloud et PostgreSQL

Depuis la racine du dépôt :

```powershell
docker compose -f .\api-cloud\docker-compose.yml up --build -d
```

L’API est publiée sur `http://localhost:8000` et PostgreSQL sur `localhost:5432` (liaison locale uniquement dans la configuration fournie). Les données PostgreSQL sont conservées dans le volume Docker `pgdata`. L’API crée la table `sensor_data` au démarrage.

Vérifiez l’API et ouvrez sa documentation interactive :

```powershell
Invoke-RestMethod http://localhost:8000/health
Start-Process http://localhost:8000/docs
```

Pour arrêter les conteneurs tout en conservant les données :

```powershell
docker compose -f .\api-cloud\docker-compose.yml down
```

La suppression du volume `pgdata` supprimerait les données persistées. La configuration Compose démarre l’API après le conteneur PostgreSQL, mais ne configure pas de vérification de disponibilité de la base ; au premier démarrage, si la base n’est pas encore prête, l’API peut devoir être relancée.

> **Configuration et sécurité :** les fichiers Compose et le code contiennent des valeurs de démonstration pour la connexion à la base et la clé API. Remplacez-les avant toute utilisation réelle ou exposition réseau. L’API Cloud exige l’en-tête `X-API-Key` sur `/data`; `/health` est public. Le service Edge, lui, ne met pas en œuvre d’authentification.

## Exécution directe avec Python

Chaque service a ses propres dépendances et doit être lancé depuis son répertoire.

### A — Simulateur IoT

Avec le service B déjà accessible sur le port `8001` :

```powershell
Set-Location .\microservice-a
python -m pip install -r requirements.txt
$env:EDGE_URL = "http://localhost:8001/traiter"
python -m uvicorn main:app --host 0.0.0.0 --port 8002
```

### Edge

```powershell
Set-Location .\edge-microservice
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8001
```

### Cloud

L’API Cloud nécessite une instance PostgreSQL accessible. Définissez `DATABASE_URL` avec l’adresse de cette instance et `API_KEY` avec une clé choisie avant de lancer le serveur.

```powershell
Set-Location .\api-cloud
$env:DATABASE_URL = "postgresql://<utilisateur>:<mot-de-passe>@<hôte>:5432/<base>"
$env:API_KEY = "<votre-cle>"
python -m pip install -r requirements.txt
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

Le code utilise par défaut le nom d’hôte PostgreSQL `postgres`, adapté au réseau Docker Compose mais pas nécessairement à une exécution locale.

### C — Synchronisation Edge–Cloud

Avec B accessible sur `8001`, l’API Cloud sur `8000` et la même clé configurée dans l’API Cloud :

```powershell
Set-Location .\microservice-c
python -m pip install -r requirements.txt
$env:EDGE_AGGREGATE_URL = "http://localhost:8001/agregat"
$env:CLOUD_DATA_URL = "http://localhost:8000/data"
$env:API_KEY = "<meme-cle-que-l-api-cloud>"
$env:SPOOL_DB_PATH = ".\pending.sqlite3"
python -m uvicorn main:app --host 0.0.0.0 --port 8003
```

Le fichier SQLite de la file d’attente est créé automatiquement. Préservez-le entre les redémarrages pour conserver les agrégats en attente.

## Microservice A : simulateur IoT

A génère automatiquement un objet de mesure compatible avec le schéma de B et l’envoie à `POST /traiter`. Les valeurs scalaires sont simulées autour de valeurs nominales; un filtre exponentiel lisse l’accélération et le gyroscope. Avec `ANOMALY_RATE` (0 à 1, 0,02 par défaut), le simulateur peut générer des valeurs hors seuil pour exercer la détection d’alertes de B.

| Route | Description |
|---|---|
| `GET /health` | État du simulateur, identifiant du dispositif, URL Edge et compteurs d’envois/échecs. |

Paramètres d’environnement : `DEVICE_ID`, `EDGE_URL`, `INTERVAL_SECONDS`, `ANOMALY_RATE` et `HTTP_TIMEOUT_SECONDS`. En lancement direct, A vise par défaut `http://localhost:8001/traiter`; dans Docker Compose, l’URL interne est configurée automatiquement.

## Microservice B : traitement Edge

Documentation interactive : `http://localhost:8001/docs`.

| Méthode et route | Description |
|---|---|
| `POST /traiter` | Valide une mesure, produit immédiatement les alertes éventuelles et ajoute la mesure au buffer. |
| `GET /agregat` | Calcule les moyennes du buffer, retourne l’agrégat et vide le buffer. Répond avec `statut: "vide"` si aucune mesure n’est en attente. |
| `GET /alertes?limit=50` | Retourne le nombre total d’alertes conservées et les alertes les plus récentes, limitées par `limit`. |
| `GET /health` | Retourne l’état du service, la taille du buffer et les compteurs d’alertes et d’agrégats. |

Exemple de mesure pour `POST /traiter` :

```json
{
  "device_id": "edge-node-01",
  "timestamp": "2026-05-05T14:32:01.123Z",
  "temperature": 25.0,
  "humidity": 60.0,
  "pressure": 1013.0,
  "acceleration": {"x": 0.12, "y": -0.03, "z": 9.81},
  "gyroscope": {"x": 0.001, "y": 0.002, "z": -0.001},
  "voltage": 3.3,
  "current": 0.5,
  "gps": {"lat": 35.5765, "lon": -5.3682}
}
```

Les bornes ne déclenchent pas d’alerte : une alerte est émise seulement si la valeur est **strictement** au-dessus du maximum ou **strictement** au-dessous du minimum.

| Capteur | Minimum | Maximum |
|---|---:|---:|
| Température | 10 °C | 30 °C |
| Humidité | 20 % | 85 % |
| Pression | 950 | 1050 |
| Tension (`voltage`) | 2,5 V | 5,5 V |
| Courant (`current`) | 0 A | 3 A |

Le buffer est limité à 300 mesures en mémoire. Un `GET /agregat` calcule la moyenne de chaque mesure scalaire et de chaque composante de l’accélération, du gyroscope et des coordonnées GPS, puis vide le buffer. Les alertes, le buffer et l’historique des agrégats sont également conservés uniquement en mémoire : ils sont perdus au redémarrage du processus. Si plusieurs appareils alimentent le même service, les mesures présentes dans le buffer sont agrégées ensemble ; l’agrégat porte le `device_id` de la dernière mesure reçue.

## API Cloud

Documentation interactive : `http://localhost:8000/docs`.

| Méthode et route | Authentification | Description |
|---|---|---|
| `POST /data` | `X-API-Key` requis | Valide et enregistre une mesure dans PostgreSQL ; retourne l’enregistrement avec son identifiant (`201`). |
| `GET /data` | `X-API-Key` requis | Retourne les mesures du plus récent au plus ancien. |
| `GET /health` | Aucune | Indique que l’API répond. Ne vérifie pas la disponibilité de PostgreSQL. |

Le corps de `POST /data` suit le même schéma que l’exemple Edge. `GET /data` accepte les paramètres optionnels suivants :

| Paramètre | Description |
|---|---|
| `limit` | Nombre maximal de résultats (100 par défaut). |
| `device_id` | Filtre les enregistrements par identifiant de dispositif. |
| `since` | Date/heure ISO 8601 minimale, incluse dans les résultats. |

Exemple d’appel authentifié avec PowerShell :

```powershell
$headers = @{ "X-API-Key" = "<votre-cle>" }
Invoke-RestMethod -Uri http://localhost:8000/data -Headers $headers
```

## Microservice C : synchronisation Edge–Cloud

C interroge `GET /agregat` sur B toutes les 300 secondes par défaut. Lorsqu’un agrégat est disponible, il le valide selon le schéma de l’API Cloud, retire le champ Edge `nb_mesures`, puis l’envoie à `POST /data` avec l’en-tête `X-API-Key`. Les agrégats en attente sont conservés dans une file SQLite (volume `c-spool` avec l’orchestration racine) et les erreurs réseau ou Cloud déclenchent des tentatives ultérieures.

| Route | Description |
|---|---|
| `GET /health` | Compteurs d’agrégats reçus/transmis, erreurs par destination, dernière erreur et nombre d’éléments en attente. |

Paramètres : `EDGE_AGGREGATE_URL`, `CLOUD_DATA_URL`, `API_KEY`, `SPOOL_DB_PATH`, `POLL_INTERVAL_SECONDS`, `RETRY_INTERVAL_SECONDS` et `HTTP_TIMEOUT_SECONDS`. La clé `API_KEY` doit être identique dans C et dans l’API Cloud. La file persistante protège les agrégats déjà récupérés de B lors d’un redémarrage de C; comme l’API Cloud ne gère pas de clé d’idempotence, une coupure après l’enregistrement Cloud mais avant la confirmation HTTP peut exceptionnellement produire un doublon lors d’une reprise.

## Tests du service Edge

Le script `edge-microservice/test_microservice.py` envoie des requêtes HTTP au service en cours d’exécution sur `localhost:8001`. Il exerce le contrôle de santé, des mesures normales et hors seuil, les alertes multiples, le calcul d’une moyenne, la remise à zéro du buffer et une mesure indicative de latence.

Dans un autre terminal, après avoir démarré le service Edge :

```powershell
python -m pip install requests
python .\edge-microservice\test_microservice.py
```

La latence mesurée par ce script dépend de la machine et du réseau local ; le seuil affiché est une observation, pas une garantie de performance.

Les tests unitaires de A et C ne nécessitent pas que les API Edge ou Cloud soient démarrées :

```powershell
python -m pip install -r .\microservice-a\requirements.txt
python -m unittest discover -s .\microservice-a -p test_microservice.py -v

python -m pip install -r .\microservice-c\requirements.txt
python -m unittest discover -s .\microservice-c -p test_microservice.py -v
```

## Déploiement Kubernetes

Le manifeste `edge-microservice/deployment.yaml` crée un Deployment à une réplique et un Service `ClusterIP` sur le port `8001`, dans l’espace de noms `edge`. La sonde de vie appelle `/health`.

Avant l’application du manifeste, l’espace de noms et l’image référencée (`microservice-b:latest`) doivent exister dans le cluster. Pour un cluster local utilisant l’image Docker locale, construisez l’image :

```powershell
docker build -t microservice-b:latest .\edge-microservice
```

Assurez-vous ensuite que cette image est chargée ou construite dans le runtime du cluster Kubernetes. La politique `imagePullPolicy: Never` signifie que Kubernetes ne téléchargera pas l’image depuis un registre. Puis créez l’espace de noms et appliquez le manifeste :

```powershell
kubectl create namespace edge
kubectl apply -f .\edge-microservice\deployment.yaml
kubectl -n edge get pods,services
```

Si l’espace de noms existe déjà, `kubectl create namespace edge` peut signaler qu’il est déjà créé ; appliquez alors directement le manifeste.

## Remarques sur les configurations

- `api-cloud/cloud-api-nginx` est un exemple de configuration Nginx avec un nom de domaine et des chemins de certificats Let’s Encrypt spécifiques. Il nécessite d’être adapté à votre domaine et à votre installation ; il n’est pas lancé par les fichiers Compose.
- La configuration Cloud publie ses ports sur l’interface locale, tandis que le Compose Edge publie le port `8001` sans restriction d’interface.
- Les fichiers Compose propres à `edge-microservice/` et `api-cloud/` sont indépendants et ne créent pas de réseau commun. Utilisez le Compose à la racine pour exécuter le flux complet avec A et C.
- Les seuils de capteurs sont définis dans `edge-microservice/main.py` et l’authentification Cloud repose sur une clé partagée simple ; prévoyez une configuration et une gestion de secrets adaptées avant une mise en production.

## Licence

Ce projet est distribué sous licence MIT. Voir [`LICENSE`](LICENSE).
