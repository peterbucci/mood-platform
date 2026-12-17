# Connect Google Health

This release lets the diary owner grant and remove access. **It doesn't import watch
readings yet.** [Import work](https://github.com/peterbucci/mood-platform/issues/132)
is separate. A Fitbit Sense 2 stays paired with its usual phone app. Choose the Google
account that holds its readings. You don't need to pair the watch with the diary.

## Prepare the server

1. Follow [Google's setup guide](https://developers.google.com/health/setup). Use a dedicated
   development project, enable **Google Health API**, and configure the app name and contact
   details in Google Auth Platform. In **Audience**, choose **External**, keep **Testing**
   and add the intended Google account under **Test users**. Keep production separate.
2. Under **Data Access**, select the three read permissions below. In **Clients**, create
   a **Web application** OAuth client. Register the exact server callback, for example
   `https://diary.example.org/google-health/oauth/callback`. Use your real hostname. Match
   scheme, hostname, port and path [exactly](https://developers.google.com/identity/protocols/oauth2/web-server#uri-validation).
3. On a phone, use a trusted HTTPS hostname the phone's browser can reach, including over
   your private network or VPN. Route the callback to the same API and database that started
   consent. Forward the query intact **without recording it**. Keep raw service ports private.
   `http://localhost:8000/google-health/oauth/callback` works only when the browser and API
   run on the same device. On a phone, localhost points to the phone.
4. Before opening a consent link, disable query, header and body logging at the proxy, API
   and monitoring layers. Log only method, path and result. Check with a harmless synthetic
   query first. Never save authorization links, callback URLs with parameters, codes,
   tokens or keys in logs, screenshots, tickets or test reports.
5. Apply [migrations](README.md#database--migrations) through `20261216_000024` on an isolated
   non-demo database. Set `WEARABLE_MODE=google_health` and the [private server fields](README.md#startup-configuration)
   with this client and redirect URI. Preserve existing encryption keys. Restart the API
   and worker. Only the API base URL belongs in Expo. [Enroll the phone](owner-access.md#enroll-a-device).

## Check the local server before signing in

From the repository root with Docker Desktop running, use the isolated diary stack.

```sh
python scripts/start_local.py --check-google-health
```

This rebuilds the backend, applies migrations, starts the API and worker, and checks both
services. It verifies that only the owner can see watch status, there are no current grants,
and an invalid callback fails without its query appearing in the API access log. It writes
and reads a synthetic check-in for a temporary owner in a transaction that rolls back.
It never starts consent or a public tunnel. Stop if the check fails. Do not paste logs,
the contents of `.env` or expanded Compose configuration into a ticket.

### Optional phone callback through an existing ngrok hostname

Use this only if you trust ngrok to handle the browser response. On the free plan, use the
exact **Dev Domain** from [ngrok Domains](https://dashboard.ngrok.com/domains) for the account
used by your ngrok CLI. It ends in `.ngrok-free.dev` or `.ngrok-free.app`. A custom name
ending in `.ngrok.app` requires a suitable plan and reservation. A hostname saved in an
old configuration can still be rejected with [ERR_NGROK_313](https://ngrok.com/docs/errors/err_ngrok_313).

In the Google web client, register `https://<your-ngrok-host>/google-health/oauth/callback`.
Set the identical `GOOGLE_HEALTH_REDIRECT_URI` in the private root `.env`. When switching
hosts, remove the old redirect and rerun the server check above to reload the containers.
Never point a tunnel at port 8000 or use a saved whole-API tunnel.

1. Confirm **Full Capture** is off in [ngrok Traffic Inspector](https://ngrok.com/docs/obs/traffic-inspection/http-requests).
   Check that no log exports, policies or other monitoring record query values, headers or
   bodies. Local inspection settings alone cannot verify the cloud dashboard.
2. After the server check passes, run the following and keep it open.

   ```sh
   python scripts/google_health_callback.py --confirm-metadata-only
   ```

   The command checks the local callback, binds a temporary loopback port and starts ngrok
   with local inspection and agent logging off. The relay passes only GET requests to the
   exact callback path and sends fixed replies. The phone still uses its private connection
   for the diary.

3. On the phone, open `https://<your-ngrok-host>/health/live`. If ngrok shows a **Visit Site**
   page, verify the hostname first. Expect **Not found** (HTTP 404). In the same browser,
   open the registered HTTPS callback with the harmless test query
   `?state=invalid-probe&error=access_denied`. Expect **No new permissions saved** (HTTP 400)
   with no echoed parameters. Stop on a certificate warning, an unexpected response or any
   captured query values. Verify the phone offers a connection under **Settings → Watch
   connection** before starting consent. Record only the build and pass/fail results.
4. Press Ctrl+C in the relay window when finished. Start it again only when connecting or
   changing permissions.

If the tunnel exits, share only the `ERR_NGROK_…` code. The launcher discards raw output
because ngrok errors can contain account details. For [ERR_NGROK_121](https://ngrok.com/docs/errors/err_ngrok_121),
update the agent with the package manager you used to install it. For Chocolatey, run
`choco upgrade ngrok` from an administrator PowerShell window. Then check `ngrok version`
and retry the callback command from a regular terminal. For other codes, see the
[ngrok error reference](https://ngrok.com/docs/errors/reference). Keep inspection off.

## What Google asks for

Google grants [categories](https://developers.google.com/health/scopes) that can include
more [measurements](https://developers.google.com/health/data-types) than the diary plans
to use. The owner can decline any category in the system browser.

| Planned reading | Read permission                                                                         |
| --------------- | --------------------------------------------------------------------------------------- |
| Steps           | `https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly`            |
| Heart rate      | `https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly` |
| Sleep           | `https://www.googleapis.com/auth/googlehealth.sleep.readonly`                           |

Open **Settings → Watch connection** and tap **Connect Google Health**. The owner-only
`POST /google-health/oauth/start` returns a temporary `authorization_url` for the system
browser. The server requests fresh consent (`prompt=consent`) and offline access so it can
renew access without the phone open. It uses PKCE with S256 and a single-use state tied
to this owner. A new start replaces the previous attempt. After ten minutes, start again.

Google sends the browser to `GET /google-health/oauth/callback` without the diary key.
The server exchanges the code, encrypts both tokens and keeps them off the phone. Return
to the app and check [saved permissions](README.md#wearable-status). **Refresh status**
reads local state only. A change made at Google may take time to show up here.

## Disconnect or change permissions

Choose **Disconnect Google Health → Disconnect**. The authenticated
`POST /google-health/oauth/unlink` clears local credentials and pending consent even if
Google is unreachable. Diary entries and past readings remain. [Google revocation](https://developers.google.com/identity/protocols/oauth2/web-server#tokenrevoke)
affects this account's grants across **all clients in the project**.

The response field `revocation` is `confirmed` if Google acknowledged the request,
`not_needed` if there was no local token to revoke or `unconfirmed` if removal at Google
couldn't be verified. In the last case, remove the project's access under
[Google Account connections](https://myaccount.google.com/connections). To narrow a prior
grant, confirm removal at Google first, then reconnect and select fewer categories.

## Rehearse renewal before a pilot

**Live verification is pending.** Automated scenarios use synthetic data and a simulated
provider. With health scopes, [External apps in Testing](https://developers.google.com/identity/protocols/oauth2#expiration)
receive refresh tokens that expire after **seven days**. Refreshing the status screen
doesn't extend that period.

1. On the intended phone and network, decline a first request. Check **Access declined**,
   save a synthetic check-in, then choose **Try again**. Approve one category, verify
   **Some permissions granted** and use **Review permissions** to add the others.
2. Rehearse planned renewal on day six. Disconnect and reconnect with the same test account.
   Confirm the chosen permissions and check that the earlier diary entry remains. Schedule
   the next reminder six days from the new grant if continuing in Testing.
3. In a separate test cycle, let a grant expire. Confirm **Reconnect needed** when expiry
   is detected, then choose **Reconnect Google Health** and verify recovery. Repeat after
   withdrawing access in Google Account. A local status check cannot prove that Google
   still accepts the grant. Validate actual refresh and resumed reads once import is available.
4. Record dates, build, device type and pass/fail outcomes only. **Hold a watch-data pilot**
   until the live checks pass, the owner can handle renewal and gaps, and applicable Google
   verification requirements are met. If renewal fails, continue diary-only and treat
   missing readings as unavailable.

## Roll back

Before the first grant, stop the relay with Ctrl+C, set `WEARABLE_MODE=diary` in the
private root `.env` and run `python scripts/start_local.py --backend-only`. Keep the
owner key, encryption key and diary volume.

If you already started consent or granted access, follow these steps first.

Disconnect **before** changing mode, credentials or encryption key. Switching to `diary`
alone leaves the grant in place. To downgrade past `20261216_000024`, use the authenticated
unlink operation for each affected owner, including declined or unfinished attempts.
The migration refuses to drop saved connection state or pending requests. Stop the API
and worker before downgrading. Reconnecting after rollback requires fresh consent.
