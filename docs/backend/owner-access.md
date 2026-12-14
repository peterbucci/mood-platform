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
3. Open **Settings → Owner access**, enter the key from a private channel and select
   **Verify and save**. The client checks `GET /owner/session` with the proposed credential.
   A successful check returns 204 with no data. It creates no cookie or secondary token.
4. The native client keeps the credential in Expo SecureStore, scoped to the configured API
   base URL. The web client holds it in memory for the current session only. Re-enroll after
   changing the server address. **Forget key** removes local access from that client.

To rotate or revoke a lost device, replace the server key with a fresh value, restart every
API process (for Compose, `docker compose up -d --force-recreate api`) and re-enroll trusted
devices. Keep the owner UUID and settings encryption key unchanged. Confirm the previous
credential receives 401 and the replacement receives 204 at `GET /owner/session`.

## HTTP contract

Use exactly one `Authorization: Bearer <owner-key>` header on each private call. Missing,
malformed, duplicate, invalid or retired credentials receive 401 with a Bearer challenge.
A missing or invalid server key returns 503. The middleware runs before body parsing and
database access. A healthy probe alone does not establish that owner credentials work.

| Private operations | Scope |
| --- | --- |
| GET `/owner/session` | Check access without reading a diary |
| GET and POST `/diary`, GET, PATCH and DELETE `/diary/{id}`, POST `/diary/prompts/{prompt_id}/skip` | Check-ins, history, corrections, deletion and skips |
| POST `/moods` and `/labels` | Legacy writes |
| POST `/features/request`, GET `/features` and `/features/latest`, GET and DELETE `/features/{id}` | Sensor requests and snapshots |
| GET `/requests` and `/requests/pending/count`, GET and DELETE `/requests/{id}` | Owner request history. A caller-supplied `userId` cannot select another owner. |
| GET and PUT `/settings/fitbit` | Integration settings |
| GET and POST `/fitbit/oauth/start`, GET `/fitbit/oauth/status`, POST `/fitbit/oauth/unlink`, GET `/fitbit/proxy` | Connection, status and provider operations |

All other HTTP routes, including API docs and the OpenAPI schema, also require owner access
by default. This applies to future summary, debug and export routes. The worker's internal
health listener is separate. The mobile client uses POST to start OAuth, receives
`{"authorizationUrl": "..."}` and opens only the provider URL in a browser. The legacy GET
returns a redirect. Never forward an owner credential to a provider.

Only these exact method and path combinations bypass the owner check.

| Public call | Validation and response |
| --- | --- |
| GET `/health/live`, GET `/health/ready` | Process status or coarse service availability. No raw driver errors. |
| GET `/fitbit/oauth/callback` | Consume a one-use, owner-bound state within ten minutes before exchanging the provider code. |
| GET `/fitbit/webhook` | Echo a nonempty challenge as plain text. No data access or writes. |
| POST `/fitbit/webhook` | Verify the signature over the raw body with the configured webhook secret before queuing events. |

## Isolate demonstrations

Use a separate disposable database, restricted database role, deployment URL, owner key and
owner UUID. Give that role access only to the synthetic database. Keep real provider secrets
and exports out of the demo. There is no demo login or authentication bypass on the owner's API.

The [seed command](README.md#seed-demo-data) requires an explicit `DEMO_DATABASE_URL` in its
process. Reserve `mood_demo` or `mood_demo_<suffix>` for the migrated synthetic database.
The seeder ignores dotenv files and refuses the configured application's database name,
including through another host alias. Run it in a dedicated shell. The demo API process itself
uses that synthetic database as its own `DATABASE_URL` and a separate owner key.
