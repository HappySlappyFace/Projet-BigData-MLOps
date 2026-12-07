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
| Analyse NLP du README, modèle ML documentaire | à faire |
| MLflow, monitoring, réentraînement | à faire |
| Builds/tests en VM isolée | à faire (aucun code du dépôt analysé n'est exécuté aujourd'hui) |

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
  storage/             schéma PostgreSQL, requêtes, stockage brut
  static_analysis/     scanner SonarQube + client API
  pipeline/            enchaînement d'une analyse, file d'attente, worker
  dashboard/           application Streamlit
  cli.py               commande `repoinsight`
migrations/            migrations Alembic
infra/                 Dockerfile, initialisation SonarQube
tests/unit/            tests (pytest)
docs/                  architecture et décisions (ADR)
```
