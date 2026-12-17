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

Disconnect **before** changing mode, credentials or encryption key. Switching to `diary`
alone leaves the grant in place. To downgrade past `20261216_000024`, use the authenticated
unlink operation for each affected owner, including declined or unfinished attempts.
The migration refuses to drop saved connection state or pending requests. Stop the API
and worker before downgrading. Reconnecting after rollback requires fresh consent.
