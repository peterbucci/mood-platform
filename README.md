# Mood Platform

A self-hosted diary for recording how you feel and studying what a wearable can tell you
about those ratings. The Expo app saves check-ins through FastAPI and PostgreSQL. It works
without a watch, a provider account or a running background worker.

## Try the diary

1. Follow [setup](docs/getting-started.md) with an isolated database and synthetic data.
   Upgrade the schema and [configure owner access](docs/backend/owner-access.md). Older
   clients need the new bearer credential before they can access private routes.
2. Open **Diary**, choose **Open Settings**, verify the server address and enroll the device.
3. Choose **Check in**. Rate pleasantness, activation, energy and stress from 1 to 7. A personal
   entry can be partial. A prompt requires all four answers or an explicit skip.
4. Choose **View entry** to inspect the saved observation, correct it or delete it. If a save
   is interrupted, retry on the same screen. Keep the app open until the server confirms it.

The [measurement contract](apps/backend/diary.md) defines the fields and migration.
The [study plan](research/README.md) is a draft. The two-week feasibility pilot and eight-week
study have not run. Scheduled notifications, durable offline replay, live wearable enrichment
for diary observations and model evaluation are tracked separately.

## Wearable status and earlier records

**Settings → Wearable sync** shows the local connection state. Fitbit sync has ended. Existing
credentials cannot start a new connection. Google Health will require fresh consent when it
becomes available. Check-ins and diary history work in every connection state.

Use **Diary** for new four-rating observations. **Dashboard**, **Requests** and **Features**
still show historical labels and snapshots. The app no longer creates or polls Fitbit requests.
The [dashboard changes](https://github.com/peterbucci/mood-platform/issues/133),
[navigation changes](https://github.com/peterbucci/mood-platform/issues/147) and
[diary snapshot details](https://github.com/peterbucci/mood-platform/issues/148) are planned.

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
tracks the planned Google Health integration.

## Documentation

- [Documentation Index](docs/README.md)
- [V2 architecture and cleanup priorities](docs/architecture.md)
- [Development conventions and checks](AGENTS.md)
- [Getting Started](docs/getting-started.md)
- [Frontend Notes](docs/frontend/README.md)
- [Backend Notes](docs/backend/README.md)
