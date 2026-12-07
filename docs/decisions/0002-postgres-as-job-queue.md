# ADR 0002 — PostgreSQL as the analysis job queue (no broker yet)

**Status:** accepted (2026-12-07). Revisit when a trigger below is met.

## Context

Submitting a repository must not block on a multi-minute analysis (download + SonarQube).
That needs a queue between "submit" and "worker". Options: Kafka, RabbitMQ/Redis + Celery,
Airflow, or the database we already run.

## Decision

The `analyses` table *is* the queue: `status = 'pending'` rows are jobs, workers claim
one with `SELECT … FOR UPDATE SKIP LOCKED` (`pipeline/worker.py`). The claim and the
transition to `running` happen in one short transaction, so two workers never take the
same job, and a crash never loses one silently (status/error are always recorded).

## Consequences

- No extra service, no extra failure mode; the job and its results share one transaction
  model, and the full history is queryable for the dashboard and monitoring.
- Scales horizontally by adding workers (`docker compose up --scale worker=N`), bounded
  in practice by SonarQube CE throughput (one task at a time in Community Edition).
- Polling (every few seconds) adds latency, irrelevant next to minutes-long analyses.

## Triggers to revisit

- **Kafka:** event streams with several independent consumers (e.g. continuous GitHub
  event ingestion feeding analysis + monitoring + retraining). Only `pipeline/` changes:
  the worker consumes from a topic instead of claiming rows.
- **Airflow:** scheduled multi-step workflows (periodic corpus re-collection, scheduled
  evaluation/retraining with dependencies). It would orchestrate the same CLI commands.
