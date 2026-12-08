# RepoInsight

Plateforme d'évaluation de la qualité, de la maintenabilité et de la facilité de prise en
main des repositories GitHub — projet Big Data / MLOps (Ayman REBAI, Fares KHLAIFI).

Le cadrage complet du projet est dans [`contexte.md`](contexte.md) ; l'architecture dans
[`docs/architecture.md`](docs/architecture.md) ; les choix techniques justifiés dans
[`docs/decisions/`](docs/decisions/).

## État actuel

| Fonction | État |
|---|---|
| Soumission d'une URL GitHub (CLI et dashboard) | fonctionne |
| Collecte GitHub : métadonnées, langages, README, commit exact | fonctionne |
| Téléchargement et extraction sécurisée du code (commit figé) | fonctionne |
| Analyse statique SonarQube (Python, JavaScript/TypeScript) | fonctionne |
| Stockage PostgreSQL avec provenance de chaque valeur | fonctionne |
| File d'attente des analyses + worker | fonctionne |
| Dashboard Streamlit : analyser, rapport, comparer, historique | fonctionne |
| Analyse du README par règles explicites (sections, preuves, indicateurs textuels) | fonctionne |
| Structure du dépôt : licence, CI, dépendances, lockfiles, conteneurs, docs, tests | fonctionne |
| Modèle ML documentaire (comparé aux règles) | à faire |
| MLflow, monitoring, réentraînement | à faire |
| Tests Python en microVM Firecracker isolée + couverture importée dans SonarQube | fonctionne (optionnel, nécessite `/dev/kvm`) |

Chaque valeur stockée porte un statut : `measured` (GitHub/SonarQube), `computed`
(dérivée par RepoInsight), `predicted` (modèle ML) ou `unavailable` (avec la raison).
Une valeur indisponible n'est jamais remplacée par 0.

## Démarrage (Docker)

Prérequis : Docker + Compose, ~4 Go de RAM libres, et sous Linux
`vm.max_map_count >= 262144` (exigé par SonarQube) :
`sudo sysctl -w vm.max_map_count=262144`.

```bash
cp .env.example .env              # puis remplir POSTGRES_PASSWORD et SONAR_DB_PASSWORD
docker compose up -d --build      # postgres, sonarqube, migrations, worker, dashboard

# Une seule fois par instance SonarQube (attendre que http://localhost:9000 réponde) :
SONAR_ADMIN_PASSWORD='un-mot-de-passe-fort' infra/sonarqube/bootstrap.sh
# -> copier le token affiché dans .env (SONAR_TOKEN=...), puis :
docker compose up -d worker
```

- Dashboard : <http://localhost:8501>
- SonarQube : <http://localhost:9000> (utilisateur `admin`, mot de passe choisi ci-dessus)

`bootstrap.sh` remplace le mot de passe admin par défaut et crée l'utilisateur
`repoinsight-worker`, limité aux droits d'analyse : le worker ne détient jamais d'accès
administrateur. `GITHUB_TOKEN` est optionnel (sans token : 60 requêtes GitHub/heure).

### Exécution isolée des tests (optionnelle)

Les tests des dépôts analysés s'exécutent uniquement dans une microVM Firecracker
éphémère (une par analyse), jamais sur l'hôte. Conception et menaces :
[ADR 0003](docs/decisions/0003-isolated-execution.md). Prérequis : `/dev/kvm` accessible.

```bash
# dans .env : EXECUTION_ENABLED=true et KVM_GID=$(getent group kvm | cut -d: -f3)
docker compose --profile sandbox up -d --build   # ajoute executor + sandbox-proxy
uv run pytest -m sandbox tests/sandbox           # suite d'attaques contre la vraie VM
```

Sans ce profil (`EXECUTION_ENABLED=false`), aucun code des dépôts n'est exécuté et les
résultats de tests sont affichés comme indisponibles.

## Utilisation en ligne de commande

```bash
docker compose exec worker repoinsight submit https://github.com/pallets/click
docker compose exec worker repoinsight list
docker compose exec worker repoinsight show <analysis-id>
```

## Développement

```bash
uv sync                    # Python 3.12+, dépendances + outils de dev
uv run pytest              # tests unitaires (SQLite, aucun service requis)
uv run ruff check . && uv run ruff format --check .
uv run alembic revision --autogenerate -m "..."   # après modification de storage/db.py
```

Pour lancer le worker ou le dashboard hors Docker, PostgreSQL et SonarQube doivent tourner
(`docker compose up -d postgres sonarqube`) et `.env` doit contenir `DATABASE_URL` vers
`localhost`. Le worker hors Docker nécessite aussi `sonar-scanner` installé localement.

## Structure

```
src/repoinsight/
  domain.py            types partagés : URL validée, Measurement (valeur + provenance)
  collection/          client GitHub, extraction sécurisée des archives
  documentation/       analyse du README par règles (base de comparaison du futur modèle)
  storage/             schéma PostgreSQL, requêtes, stockage brut
  static_analysis/     scanner SonarQube + client API, structure du dépôt (noms de fichiers)
  execution/           côté worker de l'exécution isolée : politique, spool, lecture des résultats
  pipeline/            enchaînement d'une analyse, file d'attente, worker
  dashboard/           application Streamlit
  cli.py               commande `repoinsight`
sandbox/guest/         programme exécuté dans la microVM (PID 1)
sandbox/host/          executor : lance une microVM Firecracker par job
migrations/            migrations Alembic
infra/                 Dockerfiles, initialisation SonarQube, proxy d'egress du sandbox
tests/unit/            tests (pytest)
tests/sandbox/         charges hostiles exécutées dans la vraie VM (-m sandbox)
docs/                  architecture et décisions (ADR)
```
