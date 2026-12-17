# Frontend Notes

This directory covers the Expo React Native frontend for Mood Platform.

## App Shell

On a new device, [connect your diary](#server-address-and-owner-access) first. The app then
opens **Diary** by default. Use the four tabs along the bottom to switch screens. Each main
screen has **Check in** at the top. Detail screens have a back button.

- **Diary** (`/diary`) groups check-ins by day. Open an entry (`/diary/:id`) for the answers,
  then expand **Entry details** for context and **Technical details** for timing and version.
- **Trends** (`/trends` or `/dashboard`) opens on the last 7 days. Choose 14 or 30 days to
  look further back. The [date range](../../apps/backend/diary.md#diary-summary) includes
  today in your device's time zone. See [how to read Trends](#how-to-read-trends).
  The summary refreshes when you come back, resume the app or finish syncing a check-in.
- **Health** (`/health`) shows watch status and links to **Past readings** (`/features`) and
  **Past requests** (`/requests`). Open a saved reading at `/features/:id`.
- **Settings** (`/settings`) lets you update **Diary access** and manage **Reminders**,
  **Watch connection**, **Start screen** and **Research study**.

### How to read Trends

Choose **Pleasantness**, **Activation**, **Energy** or **Stress**. Above the chart,
you'll see your latest answer in the period, what it means on that question's 1–7 scale
and when you recorded it. Tap **?** for the question and its scale.

Each dot is one answer. A dash marks a skipped question. Swipe sideways on a busy chart
to see more check-ins. Tap a dot or dash to see its details above the chart, then tap
those details to open the diary entry.

The timeline below the chart has one marker per day, earliest first. A solid bar means
you rated the question at least once. An outline means you checked in but always skipped
that question that day. A short line means no synced check-in using the current questions.
If you checked in on December 15, 16 and 17, the 14-day view shows **Dec 4–17** and
**Check-ins on 3 of 14 days**. Switch to 30 days and the dates and markers change even
if the same answers appear in the chart.

**View check-ins** lists synced entries newest first with their times, sources and the
selected rating. Tap one to open it. Entries waiting to sync stay in **Diary**. Entries
with older questions stay out of the chart, answer counts and active days. Older categories
have separate label counts. Study eligibility is evaluated separately.

Open **Watch readings** for the [separate watch counts](../../apps/backend/diary.md#watch-coverage).
Readings received after check-in can still appear in the entry details.

### Choose a start screen

Open **Settings → Start screen** and tap **Diary**, **Trends**, **Health**, **Settings** or
**Check in**. A check mark shows the saved choice. Switching apps and coming back keeps your
place, including any unfinished check-in.

When you open the app from scratch, a direct link takes you to its destination even if you
also tapped a reminder. Otherwise, tapping an active reminder opens its check-in. In all other
cases the app opens your saved start screen or **Diary** by default. If the app starts on
**Check in**, tap **Cancel** or use Android's Back gesture to return to **Diary**.

The choice stays on this device. The app saves only the route name in SecureStore on mobile
or in local storage for the current browser site. Browser access to your diary still ends
when you reload or close the tab. If the choice is missing, unreadable or refers to an old
screen such as Requests or Features, the app opens Diary. A failed save leaves the previous
selection in place.

The [router](../../apps/frontend/src/router/AppRouter.tsx) keeps earlier links working.
`/dashboard` opens Trends. The history links `/requests`, `/features` and
`/features/:id/mood-label` remain read-only. Unknown paths open the `NotFound` screen.

## Quick Capture

**Check in** opens a focused screen (`/capture/:promptId?`) without the bottom tabs. Use the
question mark beside any question for an explanation. Tap a number to see its meaning and tap
it again to clear it. Expand **Emotions, context and notes** to add optional details.

The first answer, including an optional detail, sets the observation time. You can read
help before then. Saving fixes the answer time and event ID. No notification permission or
wearable account is required. Personal check-ins may be partial. A prompted response requires
all four ratings and keeps its prompt ID and questionnaire version across retries.

For a device smoke test, deny notifications, stop the worker and enroll using synthetic data.
With VoiceOver or TalkBack, check that the dimension, value, anchor and selection state are
spoken. With a keyboard, move through the four scales, activate an option, clear it and retry a
failed save. Open the saved entry, correct one score and confirm deletion removes it from history.
Check small displays and large text. These are manual checks beyond the Jest suite.

## Check-in reminders

After [owner enrollment](#server-address-and-owner-access) on Android or iOS, open
**Settings → Reminders** and choose **Set up reminders**. Reminders start
off. Choose one to three non-overlapping windows in local 24-hour time, then select
**Turn on reminders** and allow notifications. The defaults are 08:00–11:00, 12:00–15:00
and 17:00–20:00, with quiet hours from 22:00 to 07:00. Each window must end the same day
and include time outside quiet hours. If permission is blocked, allow notifications in the
device settings and save again. Manual check-ins remain available, including on the web.

The [scheduler](../../apps/frontend/src/reminders/schedule.ts) draws one random minute per
enabled window and local day, excluding quiet hours and nonexistent minutes during a clock
change. A repeated minute counts once, at its first occurrence. Restarting preserves the
draw. If the minute has passed or no valid minutes exist, the app skips that slot.

The phone schedules up to 14 local days including today. Open the app after travel and
before the 14 days run out. Startup, return to the foreground and changes of date or time
zone while active refresh the schedule. While closed, the phone uses the last schedule.
The OS may delay or suppress a notification. Its text is neutral and contains no answers.
Tapping opens the questionnaire. Only an observed notification event supplies a delivery
time, and the first deliberate answer interaction starts the observation.

**Turn off reminders** cancels future reminders. Forgetting the key also stops scheduling
and pauses uploads. SecureStore keeps preferences, a random installation ID and prompt
metadata per server, separately from saved responses. On refresh the app drops synchronized
events more than 14 days past their scheduled time and keeps unsent changes for retry.
See [prompt sync](../../apps/backend/diary.md#prompt-sync) for what the server retains and
the [device test](../getting-started.md#test-local-reminders) to check the full flow.

## Offline check-ins

Enroll while online first. On Android and iOS, **Save check-in** stores a new personal or
prompted response in [Expo SecureStore](../../apps/frontend/src/offline/storage.ts) before
upload. Up to 40 submissions can wait per server. If the queue is full, keep the form open,
reconnect and let other entries sync, then tap **Retry save**. Unsaved drafts do not survive a restart.
The web client, corrections to sent entries and prompt skips require a connection.

- **Waiting to sync** means the response is saved on this device. Expand the card in
  **Diary** for actions. Keep the app in the foreground while online to resume
  [automatic retries](../../apps/frontend/src/offline/queue.ts).
  The app checks API availability during outages without sending answers or the owner key.
- After the server confirms a save, the entry appears under its date in **Diary**. The
  app removes the local submission after a matching receipt. The entry can still be partial.
- **Retry needed** means automatic attempts have stopped. Check connectivity and tap
  **Retry sync**. For access errors, verify the key in **Settings → Diary access**.
  For a rejected response, update the app before retrying. If a prompt conflicts, check
  sent entries first.
- **Delete** then **Delete copy** removes the pending submission and stops future retries.
  If the server received it before a connection dropped, delete the sent entry separately.

## Wearable sync and history

Open **Health → Watch settings** or **Settings → Watch connection**. On a
[configured server](../backend/google-health.md), tap **Connect Google Health**. Choose the
Google account you use with your watch and select the permissions you want in your browser.
Return to the app after Google's consent screen. **Refresh status** checks the server's
[saved permissions](../backend/README.md#wearable-status) without contacting Google.

**Review permissions** lets you revisit a partial choice or check a blocked import.
If you declined, use **Try again**.
To stop access, choose **Disconnect Google Health** and confirm **Disconnect**. Your diary
and earlier readings stay in place. Fitbit sync has ended. Check-ins work without a watch.

When the server has [scheduled imports](../backend/google-health.md#try-a-live-sync)
enabled, expand **Sync details** in **Health** or **Watch connection**. Each permitted
reading has separate times for the latest successful sync and the latest measurement.
A recorded zero counts as a reading. A successful sync can also find no eligible data.

**Sync overdue** means the diary has no successful import in the last hour. Check the server
and worker. **Readings out of date** means the diary checked recently but the measurement
is old. Sync your watch in its companion app and allow time for the next import. Returning
to Watch connection on your phone or tapping **Refresh status** checks the diary's saved
results without starting a new import.

For **Setup needed**, expand **Setup details** or check the server startup log for the
[Google Health fields](../backend/README.md#startup-configuration) to fix. Keep provider
secrets on the server. If the lookup fails, use **Try again** or verify the owner key.

Open a synced check-in in **Diary** and expand **Watch readings**, or expand **Latest check-in**
in **Health**. Both load [watch readings](../../apps/backend/diary.md#watch-readings-in-the-app)
from the server. Opening the section never starts a Google Health sync. With the default
[worker settings](../backend/README.md#diary-worker), the app explains that watch readings
weren’t set up for that check-in.

**Waiting for watch data** means the server has saved the check-in. Each signal can
arrive separately. While the section is visible, the app checks the server every 30 seconds
for waiting or delayed readings. You can leave and return without saving again. A check-in
can request an early import from Google Health, but the watch still needs to upload.

**Received after check-in** marks data recorded before the check-in that arrived later.
The wait ends 24 hours after the check-in started, even if the phone was offline.
Unresolved gaps show **No reading after 24 hours** or **Partial reading**. Missing
measurements stay missing. A measured zero still counts.

The [history list](../../apps/frontend/src/components/features/HistoryList.tsx) pages through
past readings and requests on demand. The app neither creates nor polls Fitbit requests. Both lists
are read-only. A request with a saved reading opens that reading. Historical mood labels
remain unscored. Trends only counts legacy categories saved as diary entries.

Further [check-in details](https://github.com/peterbucci/mood-platform/issues/148) are planned.

### Wearable signal definitions

Diary, Health and **Past readings** use
[wearable-display-v1](../../apps/frontend/src/utils/wearableSignals.ts) to group **Activity**,
**Heart rate and recovery** and **Sleep** first. Tap a group to see its measurements.
**Source and coverage** shows where readings came from and how much of the recording window
was observed, when known. For check-ins, the window applies to steps and heart rate. Sleep
uses the last completed main sleep session. A recorded session says nothing about the
percentage of the night tracked.

The [display formatter](../../apps/frontend/src/utils/readingValue.ts) rounds steps to the
nearest step, heart rate to at most one decimal place in beats per minute and sleep to the
nearest minute. Screen readers announce these units in full. These rules apply to current
and archived readings. The stored values keep their original precision.

For example, **0 steps** with **24 of 30 minutes** means the watch recorded no steps in
those 24 minutes. The remaining six minutes are unknown. A positive value too small to
round to one step appears as **<1 step**. Missing readings and denied access have separate
labels. Older readings can still show a value marked **Out of date**. Open a group for
the explanation.

Older records can also include **About the day** and **Your usual levels**. **Other readings**
uses generic labels for displayable measurements the app does not recognize. Internal field
names, private metadata and raw data stay hidden.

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
  - `src/api/prompts.ts`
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
2. On **Connect your diary**, confirm the server address under **Diary access**. Enter the key
   in the masked field and choose **Verify and save**. The app checks `GET /owner/session`
   with a bearer header. A 204 response opens your destination automatically, including
   any link you followed. Requests to private routes use the same header.
3. After server rotation, verify the new key in **Settings → Diary access** on each authorized
   device. A rejected key leaves the previous credential intact.
   **Forget key** removes the local credential, clears unsaved drafts, pauses uploads and
   turns reminders off.
   Rotate the key on the server to revoke access for a lost device.

On iOS and Android the app looks up the server's key in Expo SecureStore. You see
**Connect your diary** if the key is missing or unreadable or the server address has changed.
An enrolled phone can open the app without an online key check, so you can still check in
offline. Web sessions keep the key only in memory and require enrollment after a reload.
Use a same-origin web deployment or a proxy that routes API requests to the backend.
Use only synthetic data for testing.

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
on port 8000 and Metro on port 8082. Confirm that **Connect your diary** shows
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
