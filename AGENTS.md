# Working on Mood Platform

This guide applies to the whole repository. Read the issue and the relevant parts of the
[architecture](docs/architecture.md) before changing behavior. The four-rating diary coexists with legacy
Fitbit requests and categorical labels. The prospective study is a draft pending feasibility.
Keep that distinction explicit in code reviews, examples and documentation.

## Where changes belong

- **Mobile** — `apps/frontend/src`. Register routes in `router/AppRouter.tsx`. Compose screens in
  `pages/`, lifecycle and polling in `hooks/`, presentation in `components/`, pure formatting in
  `utils/` and shared styling in `theme/`. Reuse the existing settings screen. Use typed endpoint
  modules over `api/client.ts` and its error handling. Keep provider credentials and research logic off
  the device.
- **HTTP and domain logic** — `apps/backend/app`. Routes in `api/` translate HTTP inputs and errors.
  Define Pydantic contracts in `schemas/`, enforce invariants in `services/`, put owner-scoped queries
  in `repositories/` and models in `db/`. Wire FastAPI dependencies in `dependencies.py`. Preserve
  `apps/backend/main.py`, the Docker entry point that re-exports `app.main:app`.
- **Background jobs** — use the existing worker for scheduling and retries. Isolate provider I/O from
  pure transforms in `services/features/`. For V2, sync independently of diary writes. Compute each
  snapshot from stored, eligible readings. Saving an entry must work with the worker stopped.
- **Study** — use the [research index](research/README.md). Keep instruments, protocols,
  dataset definitions, evaluation and aggregate reports there. Consume versioned exports. Do not load
  training code from the API, mobile app or worker. See [the protocol issue](https://github.com/peterbucci/mood-platform/issues/136).

## Invariants for V2

- Use `mood_entries` for diary writes. Preserve existing IDs and original categories. Never manufacture
  scores from historical labels. Keep one observed event per owner and client event ID. Retries retain
  the event, timestamps and questionnaire version. Conflicting replays must fail explicitly.
- Record pleasantness, activation, energy and stress as distinct integer ratings from 1 to 7. Missing
  stays null. Research completion requires four choices. Personal entries can be partial. Keep prompt
  status, completion, sync status and protocol eligibility separate. Show no preselected answer or
  model suggestion before submission.
- Keep UTC instants and the original IANA zone. For real-time reports the cutoff is the first active
  interaction with the questionnaire. For each input, check when it happened **and** which version was
  available by that cutoff. Exclude the current answers, emotions, context and notes from predictors.
- Keep applied Alembic revisions intact. Pair model changes with a new reviewed revision. Test a
  fresh upgrade and an upgrade with synthetic legacy rows. Verify foreign keys, counts, replay,
  version identity and a safe downgrade. Refuse a lossy downgrade before changing data.
- Never put credentials, private notes, diary records, identifiable exports or wearable payloads in
  Git, logs, screenshots or CI artifacts. Use synthetic fixtures and isolated databases. Preserve
  [owner authentication](docs/backend/owner-access.md) across all private HTTP routes. Scope each
  query to the configured owner. Keep server credentials out of the public Expo environment.

## Coding conventions

- Follow `.editorconfig`, `pyproject.toml`, `.prettierrc.json` and the local module's naming conventions.
  Use UTF-8, LF, four spaces for Python and two for TypeScript. Both formatters target 100 columns.
- Python uses type hints, snake_case functions and PascalCase classes. Keep domain exceptions
  meaningful. Inject the clock, session and provider where time or external state affects a result.
- Use strict TypeScript, PascalCase components and camelCase functions. Narrow unknown input at
  boundaries. Reuse shared UI, accessibility labels and loading, empty, error and retry states.
  Cancel work on unmount or lost focus and guard against overlapping refreshes.
- Keep diffs scoped to the issue. Add dependencies only for a concrete need. Update the root lockfile
  through npm workspaces. Avoid mass formatting, unrelated moves and speculative abstractions.

## Verify from the repository root

Choose checks that cover the changed paths. Use a virtual environment and a disposable PostgreSQL 16
instance for backend integration tests. CI uses Python 3.12. Several tests create and drop temporary
databases and require a test role with database creation rights. Keep real data separate.

```sh
python -m pip install -r apps/backend/requirements.txt pytest ruff
python -m alembic -c apps/backend/alembic.ini upgrade head
python -m ruff check apps/backend scripts
python -m pytest apps/backend/tests -q
```

Set `DATABASE_URL` in the shell before migration or database tests. See [setup](docs/getting-started.md)
for local services. Direct local Python commands do not inherit the container environment.

```sh
npm ci
npm run lint:frontend
npm exec --workspace apps/frontend -- tsc --noEmit
npm test --workspace apps/frontend -- --runInBand
npm run format:check
```

The frontend lint script checks JS/JSX only. Run the TypeScript and Jest commands explicitly.
Mobile CI runs TypeScript, Jest and an Android bundle check. Backend CI covers migration,
a schema smoke check, backend Ruff and pytest. For documentation-only
changes check links, commands and formatting in the changed files.

Add regression tests beside the behavior. Use `apps/backend/tests/test_*.py` for Python and colocated
`*.test.ts` or `*.test.tsx` for the client. For timing bugs use a fixed clock and a late reading.
For performance work record query counts and timings on sized synthetic fixtures. A pull request
should identify the issue, observable change, checks run, any gaps and migration or rollback impact.
