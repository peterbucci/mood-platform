# A month in the diary

Try the real check-in form, diary and Trends with 25 fictional entries across 32 days.
No phone, Google account, wearable, owner key or existing database is required. This is
a local walkthrough. Anyone who can reach it can change the samples. Keep it on this
computer, outside any tunnel or public proxy, and enter only fictional data.

<p align="center">
  <img src="../docs/assets/screenshots/demo-diary.png" width="30%" alt="Diary with a mix of fictional check-ins and one unscored legacy entry" />
  <img src="../docs/assets/screenshots/demo-trends.png" width="30%" alt="Energy chart with ratings and gaps across a 30-day period" />
  <img src="../docs/assets/screenshots/demo-readings.png" width="30%" alt="Steps marked as received after the check-in" />
</p>

## Start from a clean checkout

Use Docker with Linux containers and Compose v2 with `--wait` support. Run the following
from the repository root. The first build downloads the images and dependencies.

```sh
docker compose -p mood-walkthrough -f demo/compose.yml up --build --wait
```

Open [http://127.0.0.1:8095/diary](http://127.0.0.1:8095/diary). Use that exact address.
The **Demo** banner stays visible on every screen. If the port is occupied, stop the
other service before starting the demo. There is no need to edit your `.env` files.

## Walk through the samples

1. **Diary** — Compare the two newest check-ins. The person who feels anxious and tired
   rated activation 6 and energy 2. In the relaxed example those values reverse. Open
   **Watch readings** on the second entry to see a measured zero for steps. The older
   Calm entry has its original label and no numeric ratings. Drained has unanswered
   questions and missing watch readings.
2. **Trends** — Switch between 7, 14 and 30 days. In UTC the fresh demo has check-ins
   on 5, 10 and 22 days respectively. Dates follow the browser's time zone. Select
   Pleasantness, Activation, Energy and Stress in turn. Look at the day markers, tap
   a dot or dash, then open its entry from the readout. **Watch readings** counts
   only measurements available at check-in.
3. **Settings** — Find two skipped reminders. Skipping a reminder creates no entry.
   A partial personal check-in still counts as a check-in day.
4. **Check in** — Choose four ratings, then **Save check-in** and **View entry**.
   Open **Watch readings** right away. The entry already exists while readings are
   pending. Leave it open for about 10–15 seconds. Simulated steps appear marked
   **Received after check-in**. They stay out of the original snapshot.
5. **Correct entry** — Change Energy and choose **Save correction**. Open **Entry
   details** and **Technical details** to see revision 2. The check-in time stays the
   same. Choose **Delete entry** and **Delete permanently** to remove that sample.

## Stop or reset

The demo database lives in memory. Stopping the database container clears changes.
Reloading the page or restarting only the web container preserves them. To discard
the walkthrough, run this command from the repository root. The project name and file
keep the regular diary stack outside the command.

```sh
docker compose -p mood-walkthrough -f demo/compose.yml down --volumes
```

Run the start command again for a fresh month. If startup fails, inspect only the demo
services with `docker compose -p mood-walkthrough -f demo/compose.yml logs --tail 60`.

## How it works

- A separate [Compose project](compose.yml) builds Expo web with a fixed loopback
  address. The [build inputs](Dockerfile.dockerignore) exclude local environment files.
  PostgreSQL 16 has no network interface beyond loopback and listens on a private
  Unix socket. The only published port binds to 127.0.0.1.
- The [walkthrough server](../apps/backend/app/demo/server.py) checks the configured
  mode, connected database and role before migrations. The [seed](../apps/backend/app/demo/history.py)
  accepts only the dedicated database and synthetic owner. The server generates an
  ephemeral credential for the owner middleware and serves only the diary operations
  required by the walkthrough. The browser sends no owner key.
- A [local replay](../apps/backend/app/demo/enrichment.py) feeds synthetic readings
  to the versioned extractor. It computes the original measurements at observation
  time and stores late arrivals separately. There are no OAuth routes, provider jobs,
  Redis service or calls to a watch. The normal API and worker use their own entry points.

## Automated checks and screenshots

The [Diary walkthrough workflow](../.github/workflows/demo.yml) builds from a fresh
checkout, exercises the web app in Chrome and saves **synthetic-diary** screenshots of
the diary, Trends, Quick Capture and delayed readings. Find them under **Artifacts**
in a [successful walkthrough run](https://github.com/peterbucci/mood-platform/actions/workflows/demo.yml).

To reproduce the screenshots locally, start a fresh demo and use Python 3.12 with
Google Chrome installed. From a virtual environment in the repository root, run

```sh
python -m pip install playwright
python scripts/check_demo.py
```

The script checks the origin and sample IDs before capturing anything. It creates,
edits and deletes its own check-in. Screenshots go to `tmp/demo-screens/`. Reset
before rerunning if you have changed the sample diary.

For the service and screen tests, use the [test setup](../AGENTS.md#verify-from-the-repository-root)
and a disposable PostgreSQL test instance. Never use your personal database.

```sh
python -m pytest apps/backend/tests/test_demo_server.py apps/backend/tests/test_demo_history.py apps/backend/tests/test_demo_enrichment.py -q
npm test --workspace apps/frontend -- --runInBand src/router/Demo.test.tsx src/pages/DashboardPage.test.tsx
```

## What the examples show

The [original MoodPredictionPipeline](https://github.com/peterbucci/MoodPredictionPipeline)
is historical context for the rebuild. These invented entries demonstrate how data
moves through the app. Passing checks measure software behavior only. The
[planned evaluation](../research/README.md) will test whether wearable signals improve
estimates beyond time and prior answers. The demo provides no evidence of prediction
accuracy or health effects.
