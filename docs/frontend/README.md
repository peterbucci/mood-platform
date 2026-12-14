# Frontend Notes

This directory covers the Expo React Native frontend for Mood Platform.

## App Shell

Implemented foundation:

- Expo app setup
- React Navigation stack routing
- Shared app layout with header, navigation, and page container
- Core pages for:
  - `/diary` (home) and `/diary/:id`
  - `/capture/:promptId?`
  - `/dashboard`
  - `/requests`
  - `/features`
  - `/features/:id`
  - `/settings`
  - fallback `NotFound` route
- Shared UI state components:
  - `LoadingState`
  - `EmptyState`
  - `ErrorState`

## Quick Capture

**Check in** opens a focused screen from the header. The first rating or detail starts the
observation. A failed submission keeps its UUID, answers and timestamps for a retry on that
screen. A restart-safe offline queue is separate work (#124). No notification permission or
wearable account is required. The prompt route accepts an existing prompt UUID for testing.
Scheduling, delivery confirmation and clock evidence belong to #125. A supplied ID by itself
does not prove that a prompt was scheduled.

For a device smoke test, deny notifications, stop the worker and enroll using synthetic data.
With VoiceOver or TalkBack, check that the dimension, value, anchor and selection state are
spoken. With a keyboard, move through the four scales, activate an option, clear it and retry a
failed save. Open the saved entry, correct one score and confirm deletion removes it from history.
Check small displays and large text. These are manual checks beyond the Jest suite.

## Fitbit Connection Status And Settings

Implemented:

- `Settings` screen loads Fitbit OAuth connection status from the backend
- UI states for:
  - loading
  - disconnected
  - connected
  - error
- Connect action opens Fitbit OAuth start flow
- Disconnect action calls the backend unlink endpoint
- Refresh action re-checks status
- Reusable `FitbitConnectionCard` component for connected and disconnected states
- Backend-managed Fitbit integration configuration form with masked secret fields

Backend endpoints used:

- `GET /fitbit/oauth/status`
- `POST /fitbit/oauth/start` returns an HTTPS authorization URL. Only that URL opens in the browser.
- `POST /fitbit/oauth/unlink`
- `GET /settings/fitbit`
- `PUT /settings/fitbit`

## Frontend API Client And Environment Config

Implemented:

- Centralized environment config in `src/config/env.ts`
- Centralized API client in `src/api/client.ts` with:
  - base URL prefixing
  - `apiGet`, `apiPost`, `apiDelete`, `apiPatch`
  - shared JSON handling
  - normalized API errors
- Shared error helpers in `src/api/errors.ts`
- Typed endpoint modules:
  - `src/api/diary.ts`
  - `src/api/fitbit.ts`
  - `src/api/requests.ts`
  - `src/api/features.ts`

## Server address and owner access

Set `EXPO_PUBLIC_API_BASE_URL` in the Expo environment. This URL is public and embedded in
the app. Use the final HTTPS address of your trusted API with no redirects, credentials, query
or fragment. On native platforms redirects can be handled below the JavaScript layer. Do not
rely on the client to stop a redirect at a misconfigured server or reverse proxy.

```bash
EXPO_PUBLIC_API_BASE_URL=https://diary.example.test
```

For synthetic development, use `http://localhost:8000` or `http://127.0.0.1:8000` on a local
simulator, or `http://10.0.2.2:8000` on the Android emulator. A physical device needs a trusted
HTTPS endpoint it can reach. On a physical device localhost refers to the device itself.

1. Configure [owner access on the server](../backend/owner-access.md). Never set an Expo
   environment variable for the key or include it in a deep link.
2. In **Settings → Owner access**, confirm the server address. Enter the key in the masked
   field and choose **Verify and save**. The app checks `GET /owner/session` with a bearer
   header and requires a 204 response before replacing a saved key. A rejected key leaves
   the previous credential intact. Requests to private routes use the same header.
3. After server rotation, repeat enrollment with the new key on each authorized device.
   **Forget key** removes the local credential only. Rotate it on the server to revoke access
   for a lost device.

Expo SecureStore holds the key on iOS and Android. Web sessions keep it only in memory and
require enrollment after reload. Use a same-origin web deployment or a proxy that routes API
requests to the backend. A different server URL requires fresh enrollment. Continue using
synthetic data until the device, network and database are secured and tested.

## Run

From the repo root:

```bash
npm ci
npm run --workspace apps/frontend start
```

If using a physical device, make sure `EXPO_PUBLIC_API_BASE_URL` points to a host the device can reach.
