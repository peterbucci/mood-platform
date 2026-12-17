# Owner access

The self-hosted API serves one owner. `OWNER_USER_ID` identifies the rows to use.
One server-issued secret, `OWNER_API_KEY`, authenticates the client. Treat anyone holding it
as having full read, update and delete access. There are no user signups or per-device scopes.

## Enroll a device

1. Generate a unique random key privately, for example with Python's `secrets.token_urlsafe(32)`.
   Set `OWNER_API_KEY` in the API's private environment. The accepted format is 32–128 ASCII
   letters, digits, underscores or hyphens. The former example placeholder is rejected.
   Keep the key out of Git, Expo config, URLs, logs, analytics and command arguments.
   Use a different value for `APP_SECRET_ENCRYPTION_KEY`, which protects stored settings.
2. Configure the public API base URL in `EXPO_PUBLIC_API_BASE_URL`. Use HTTPS with a trusted
   certificate. Local HTTP is reserved for synthetic development on loopback or the Android
   emulator's host alias. Keep the database, Redis, worker and raw API ports on a private network.
   Disable request body and authorization logging. Strip query strings from access logs because
   provider callbacks can carry short-lived codes.
3. On **Connect your diary**, confirm the server address under **Diary access**. Enter the
   key from a private channel and select **Verify and save**. The client checks
   `GET /owner/session` with the proposed credential. A successful check returns 204 with
   no data and the app continues automatically. It creates no cookie or secondary token.
4. The native client keeps the credential in Expo SecureStore, scoped to the configured API
   base URL. The web client holds it in memory until you reload or close the tab. The app
   asks for the key again if it cannot read one for the configured server. An enrolled phone
   can open the app offline. The API still authenticates each private request.
   In **Settings → Diary access**, **Forget key** removes local access, clears unsaved drafts,
   turns off local reminders and pauses uploads. It leaves existing server history in place.
   [Saved pending entries](../frontend/README.md#offline-check-ins) stay protected on the
   device and can resume after verifying a key for the same server. Keep each server URL
   dedicated to one owner.

To rotate or revoke a lost device, replace the server key with a fresh value, restart every
API process (for Compose, `docker compose up -d --force-recreate api`) and verify the new key in
**Settings → Diary access** on trusted devices. Keep the owner UUID and settings encryption
key unchanged. Confirm the previous credential receives 401 and the replacement receives
204 at `GET /owner/session`.

## HTTP contract

Use exactly one `Authorization: Bearer <owner-key>` header on each private call. Missing,
malformed, duplicate, invalid or retired credentials receive 401 with a Bearer challenge.
The API refuses to start with a missing or invalid server key, including in demo mode.
If the key becomes unavailable after startup, private calls return 503. The middleware runs before body parsing and
database access. A healthy probe alone does not establish that owner credentials work.

The API has three exceptions to owner authentication. The exact `GET /health/live` and
`GET /health/ready` probes return process status or coarse dependency health without
driver errors. The browser returns to `GET /google-health/oauth/callback` without an owner
key. Completing [Google Health consent](google-health.md) requires a valid, single-use state
from an owner-authorized start. Keep the [worker listener](README.md#diary-worker) internal.

| Private operations                                                                                                 | Scope                                                                                |
| ------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------ |
| GET `/owner/session`                                                                                               | Check access without reading a diary                                                 |
| GET and POST `/diary`, GET, PATCH and DELETE `/diary/{id}`, POST `/diary/prompts/{prompt_id}/skip`                 | Check-ins, history, corrections, deletion and skips                                  |
| GET `/diary/{id}/snapshot` and `/diary/snapshots/latest`                                                           | [Saved watch readings](../../apps/backend/diary.md#saved-watch-readings)             |
| POST `/diary/prompts/sync`, GET `/diary/prompts/report`                                                            | [Reminders, clocks and timing](../../apps/backend/diary.md#prompt-sync)              |
| POST `/diary/ratings/export`                                                                                       | Selected owner ratings and questionnaire definitions, excluding pilot data           |
| GET `/diary/pilot/current`, POST `/diary/pilot/start` and `/diary/pilot/{id}/stop`, GET `/diary/pilot/{id}/export` | [Private pilot enrollment and review](../../apps/backend/diary.md#measurement-pilot) |
| GET `/wearables/status`                                                                                            | [Local connection status](README.md#wearable-status)                                 |
| POST `/google-health/oauth/start` and `/google-health/oauth/unlink`                                                | [Begin consent or disconnect Google Health](google-health.md)                        |
| POST `/moods` and `/labels`                                                                                        | Legacy writes                                                                        |
| GET `/features` and `/features/latest`, GET and DELETE `/features/{id}`                                            | Historical snapshots                                                                 |
| GET `/requests` and `/requests/pending/count`, GET and DELETE `/requests/{id}`                                     | Owner request history. A caller-supplied `userId` cannot select another owner.       |

All other HTTP routes, including API docs and the OpenAPI schema, require owner access by
default. The same rule applies to future summary, debug, export and sync routes. Never forward
an owner credential to a provider.

### Retired routes

The following operations return **410 Gone** after owner authentication. They never redirect,
exchange tokens, write settings, accept subscriptions or enqueue work. Stop retrying these calls.
The former callback and webhook have no public exception.

- GET and POST `/fitbit/oauth/start`, GET `/fitbit/oauth/callback` and `/fitbit/oauth/status`,
  POST `/fitbit/oauth/unlink`
- GET and POST `/fitbit/webhook`, GET `/fitbit/proxy`
- GET and PUT `/settings/fitbit`
- POST `/features/request`

Existing Fitbit credentials cannot authorize Google Health. Connecting requires fresh
consent. Use [the diary API](../../apps/backend/diary.md) for new check-ins.

## Isolate demonstrations

For a local tour, use the [disposable web demo](../../demo/README.md). Its loopback
server uses a separate Compose project, a private database socket and a freshly generated
owner key. Its web client never receives the key. Only a small set of diary routes is
available. Keep this local and never put the demo behind a tunnel or public proxy.

For a manually provisioned demonstration, follow the safeguards below.

Use a separate disposable database, restricted database role, deployment URL, owner key and
owner UUID. Give that role access only to the synthetic database. Keep real provider secrets
and exports out of the demo. There is no demo login or authentication bypass on the owner's API.

The [seed command](README.md#seed-demo-data) requires an explicit `DEMO_DATABASE_URL` in its
process. Reserve `mood_demo` or `mood_demo_<suffix>` for the migrated synthetic database.
The seeder ignores dotenv files and refuses the configured application's database name,
including through another host alias. Run it in a dedicated shell. The demo API process itself
uses that synthetic database as its own `DATABASE_URL` and a separate owner key.
