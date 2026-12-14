# Getting Started

This guide covers the shared local-development setup for the Mood Platform monorepo.

## Prerequisites

- Docker Desktop
- Python
- Node.js and npm

## First-Time Setup

Use synthetic records in an isolated development environment. The Compose stack exposes development
ports and has no named PostgreSQL data volume. Keep personal data on a separately protected database
with a tested backup and restore procedure.

1. From the repository root, copy `.env.example` to `.env` on a new checkout. Preserve any existing
   private configuration. Use `Copy-Item .env.example .env` on PowerShell or `cp .env.example .env` on Unix.
2. Install the root and mobile workspace packages with `npm ci`. In a Python virtual environment run
   `python -m pip install -r apps/backend/requirements.txt pytest ruff pre-commit`. Run
   `pre-commit install` to enable local hooks.
3. Replace the placeholder `APP_SECRET_ENCRYPTION_KEY` in your private environment with a valid
   Fernet key from `cryptography.fernet.Fernet.generate_key()`. Keep the same key across upgrades.
   Never replace a key used for existing encrypted settings. Migration 000018 validates a supplied
   key even on a fresh database. Use the same environment for any host-side Alembic commands.
4. Generate a private `OWNER_API_KEY` and follow [Owner access](backend/owner-access.md) to
   enroll the client after startup. The verifier uses `API_HEALTH_URL=http://localhost:8000/health/ready`
   and a host-accessible `DATABASE_URL`.
5. Set the public `EXPO_PUBLIC_API_BASE_URL` for the Expo process following the
   [device examples](frontend/README.md). Use HTTPS outside the synthetic emulator or loopback
   environment. Never place owner credentials in the app environment.

## Local Development Stack

Start the dependencies, migrate inside the API image and then launch the services from the root.

```sh
docker compose up -d postgres redis
docker compose build api worker
docker compose run --rm api python -m alembic -c alembic.ini upgrade head
docker compose up -d api worker
```

Check readiness at `http://localhost:8000/health/ready`. Once ready,
use `python scripts/verify.py` for local checks and `npm run --workspace apps/frontend start`
for Expo. See [AGENTS.md](../AGENTS.md) for the separate test suites.

Use `docker compose stop` to pause the same containers and `docker compose start` to resume them.
The reset commands below remove data. Use them only for disposable databases.

## Database And Migrations

Canonical migration command from the repo root:

```bash
python -m alembic -c apps/backend/alembic.ini upgrade head
```

Set `DATABASE_URL` before running migrations.

PowerShell example:

```powershell
$env:DATABASE_URL="postgresql://mood:mood@localhost:5432/mood"
python -m alembic -c apps/backend/alembic.ini upgrade head
```

Optional `Makefile` shortcuts:

```bash
make db-up
make migrate
make migrate-sql
make revision MSG="describe change"
make db-down
```

Create a new migration after model changes:

```bash
python -m alembic -c apps/backend/alembic.ini revision --autogenerate -m "describe change"
```

If a migration fails:

1. Confirm PostgreSQL is running: `docker compose up -d postgres`
2. Verify `DATABASE_URL` points to the running database.
3. Retry the migration command.

Only for a disposable database, remove the Compose volumes and reapply migrations after PostgreSQL is ready.

```bash
docker compose down -v
docker compose up -d postgres
python -m alembic -c apps/backend/alembic.ini upgrade head
```

## Environment Notes

Required for normal local runtime:

- `DATABASE_URL`
- `EXPO_PUBLIC_API_BASE_URL`
- `OWNER_API_KEY` for private API access
- `APP_SECRET_ENCRYPTION_KEY` for encrypted integration-secret storage

The current settings screen covers the legacy Fitbit integration. Keep development on synthetic data.

- Save OAuth credentials and webhook secrets from `Settings -> Fitbit Integration`
- Old Fitbit credential env vars are no longer required for normal runtime operation
- `FITBIT_WEBHOOK_COALESCE_SECONDS` remains environment-driven

## More Documentation

- [Frontend Notes](frontend/README.md)
- [Backend Notes](backend/README.md)
