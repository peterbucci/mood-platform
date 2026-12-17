# Mood Platform

A self-hosted diary for recording how you feel and studying what a wearable can tell you
about those ratings. The Expo app saves check-ins through FastAPI and PostgreSQL. It works
without a watch, a provider account or a running background worker.

## Try a sample diary

With Docker Compose v2 running, start the [local web demo](demo/README.md) from the
repository root. It needs no phone, account, API keys or local configuration.

```sh
docker compose -p mood-walkthrough -f demo/compose.yml up --build --wait
```

Open [the sample diary](http://127.0.0.1:8095/diary). Look for the **Demo** banner and
use fictional entries only. Try **Trends** to compare 7, 14 and 30 days, then save a
check-in and watch a simulated reading arrive. The 32 days of history are synthetic.
The [walkthrough and reset instructions](demo/README.md) cover the complete flow.

## Try the diary

1. Follow [setup](docs/getting-started.md) with an isolated database and synthetic data.
   Upgrade the schema and [configure owner access](docs/backend/owner-access.md). Older
   clients need the new bearer credential before they can access private routes.
2. On **Connect your diary**, check the server address, enter your private owner key and
   tap **Verify and save**. The app continues automatically to **Diary** by default.
   Choose a different [start screen](docs/frontend/README.md#choose-a-start-screen) in Settings.
3. Choose **Check in** at the top. Rate pleasantness, activation, energy and stress from 1 to 7.
   Tap the question mark for help. A personal entry can be partial. A reminder requires all
   four answers or an explicit skip.
4. Choose **Save check-in**. If you see **Waiting to sync**, keep the app open while online.
   Open the saved entry in **Diary** to see the answers, correct them or delete the entry.
5. Open **Trends** and choose 7, 14 or 30 days. Select a rating and tap a dot to see
   the answer and time. The timeline below the chart shows which days you checked in.
   Expand **Watch readings** to see how often steps, heart rate and sleep were available.

The [measurement contract](apps/backend/diary.md) defines the fields and migration.
The [study plan](research/README.md) is a draft. The two-week feasibility pilot and eight-week
study have not run. [Reminders and offline check-ins](docs/frontend/README.md#check-in-reminders)
are available on Android and iOS.

## Wearable status and earlier records

Open **Health** to browse **Past readings** or **Past requests**. Both lists are read-only.
Older mood labels keep their original wording and have no rating. **Settings → Watch connection**
shows the local connection state. Fitbit sync has ended. On a
[configured server](docs/backend/google-health.md), you can choose which Google Health
permissions to grant or disconnect at any time. The owner can separately enable
[scheduled watch imports](docs/backend/google-health.md#try-a-live-sync) for steps, heart rate and sleep.
Check-ins work in every connection state.

## Historical screenshots

These images document the previous release. The capture queue and Fitbit setup controls shown
below are retired.

<table>
  <tr>
    <td align="center">
      <img src="docs/assets/screenshots/dashboard-overview.png" width="220" alt="Dashboard overview" /><br />
      <strong>Dashboard Overview</strong><br />
      Daily mood summary, quick metrics, and recent trend context.
    </td>
    <td align="center">
      <img src="docs/assets/screenshots/dashboard-insights.png" width="220" alt="Dashboard insights" /><br />
      <strong>Mood Insights</strong><br />
      Trend charts and category balance that stay readable on mobile.
    </td>
  </tr>
  <tr>
    <td align="center">
      <img src="docs/assets/screenshots/requests-overview.png" width="220" alt="Requests overview" /><br />
      <strong>Capture Queue</strong><br />
      Request summaries and the main snapshot capture flow.
    </td>
    <td align="center">
      <img src="docs/assets/screenshots/requests-activity.png" width="220" alt="Requests activity" /><br />
      <strong>Recent Activity</strong><br />
      Lightweight request history with clear actions and status.
    </td>
  </tr>
  <tr>
    <td align="center">
      <img src="docs/assets/screenshots/features-history.png" width="220" alt="Features history" /><br />
      <strong>Feature History</strong><br />
      Snapshot browsing organized around mood-first context.
    </td>
    <td align="center">
      <img src="docs/assets/screenshots/feature-detail-summary.png" width="220" alt="Feature detail summary" /><br />
      <strong>Feature Detail</strong><br />
      Summary-first breakdown of the most useful captured signals.
    </td>
  </tr>
  <tr>
    <td align="center">
      <img src="docs/assets/screenshots/feature-detail-sections.png" width="220" alt="Feature detail sections" /><br />
      <strong>Deep Dive Sections</strong><br />
      Structured detail cards for drilling into activity, sleep, and recovery values.
    </td>
    <td align="center">
      <img src="docs/assets/screenshots/settings-fitbit-integration.png" width="220" alt="Fitbit integration settings" /><br />
      <strong>Owner Settings</strong><br />
      Managed Fitbit connection status and integration configuration.
    </td>
  </tr>
</table>

## Stack

- Frontend: Expo, React Native, React Navigation, TypeScript
- Backend: FastAPI, SQLAlchemy, PostgreSQL, Alembic
- Background processing: separate worker with synthetic diary extraction in tests
- Access: self-hosted owner authentication and native device key storage

## Repository Map

```text
mood-platform/
|- apps/
|  |- frontend/   # Expo React Native client
|  `- backend/    # FastAPI API, services, repositories, worker
|- research/      # instrument, draft protocol and evaluation plan
|- docs/          # organized product, setup, frontend, and backend docs
|- scripts/       # repository helpers and verification scripts
|- .env.example   # local environment template
`- docker-compose.yml
```

## Run Locally

Follow [Getting Started](docs/getting-started.md) to configure a disposable development environment,
apply the database migrations and start the API, worker and Expo client.
The [wearable migration](https://github.com/peterbucci/mood-platform/issues/119)
tracks the remaining Google Health work.

## Documentation

- [Documentation Index](docs/README.md)
- [V2 architecture and cleanup priorities](docs/architecture.md)
- [Development conventions and checks](AGENTS.md)
- [Getting Started](docs/getting-started.md)
- [Frontend Notes](docs/frontend/README.md)
- [Backend Notes](docs/backend/README.md)
