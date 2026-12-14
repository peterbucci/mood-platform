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

## Wearable sync and history

After owner enrollment, **Settings → Wearable sync** loads the authenticated
[wearable status](../backend/README.md#wearable-status). **Refresh status** checks local setup.
The app handles disconnected, migration required, demo and connected states. If the lookup fails,
use **Try again** or verify the owner key. Check-ins work without a wearable.

Fitbit setup and sync have ended. An existing connection will require fresh consent when
[Google Health access](https://github.com/peterbucci/mood-platform/issues/131) is available.
Dashboard, Requests and Features still display older records. The
[history hook](../../apps/frontend/src/hooks/useRequestHistory.ts) loads previous requests
without polling the retired queue. Use Diary for new observations.

Planned work covers [diary summaries](https://github.com/peterbucci/mood-platform/issues/133),
[four rating trends](https://github.com/peterbucci/mood-platform/issues/134),
[Health Data navigation](https://github.com/peterbucci/mood-platform/issues/147) and
[entry-specific sensor details](https://github.com/peterbucci/mood-platform/issues/148).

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
  - `src/api/wearables.ts`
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
simulator, or `http://10.0.2.2:8000` on the Android emulator. The USB launcher below forwards
the phone's loopback ports to the development computer. For a phone connecting over a network,
use a trusted HTTPS endpoint.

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

### Android phone over USB

After [first-time setup](../getting-started.md), enable USB debugging in Android Developer
options. Connect one unlocked phone with a data cable and accept the computer's debugging
prompt. From the repository root, run this command and leave the terminal open.

```powershell
python .\scripts\start_local.py --phone
```

The launcher updates the computer's npm dependencies if needed, waits up to 90 seconds
for a USB phone and ignores emulators. It keeps any installed Expo Go 58.x. If Expo Go
is missing or older, it downloads [Expo Go 58.0.7](https://github.com/expo/expo-go-releases/releases/tag/Expo-Go-58.0.7),
checks the APK's SHA-256 and installs it over USB. Approve the installation if Android asks.
If direct installation fails, the launcher opens Google Play and waits up to four minutes
for you to tap **Install** or **Update**. Startup continues after it confirms Expo Go 58.x.
The launcher never uninstalls Expo Go or downgrades a newer version.

For the Android emulator, run the same command without `--phone`. The launcher uses a
running emulator or boots the first available Android virtual device. It applies the
same installation check to that emulator only.

The `mood-platform-diary` Docker project has its own test database. ADB forwards the API
on port 8000 and Metro on port 8082. Confirm that **Settings → Owner access** shows
`http://127.0.0.1:8000` before enrolling. Use synthetic entries only. Press Ctrl+C to
stop Metro and release the USB forwards. To stop the test backend and keep the database,
run `python .\scripts\start_local.py --stop`.

### Manual Expo startup

From the repo root:

```bash
npm ci
npm run --workspace apps/frontend start
```

If using a physical device, make sure `EXPO_PUBLIC_API_BASE_URL` points to a host the device can reach.
