# Map retention and audience reporting

## Check storage before changing it

The production image schedules `/cleanup` at midnight in the container. A new preview's access timestamp is deliberately backdated by 365 days. The cleanup query removes rows and map directories when the timestamp is **older than 366 days**. With daily runs, this gives preview-only maps about 24–48 hours. A preview visit does not reset the clock. Share sends a small POST for stored user maps. A shared view or embedded load also refreshes access. Any of these gives about a year from the latest action. Temporary files have a separate one-day modification-time cutoff.

From this checkout, an operator with a configured SSH alias for the deployment account can run the aggregate report without copying the repository onto the host.

```sh
ssh "$CARTOGRAM_SSH_ALIAS" 'cd ~/cartogram-docker && sh -s' < tools/storage_review.sh
```

An operator already signed into the Droplet Web Console can use the same [report](../tools/storage_review.sh). In the console, run `cd ~/cartogram-docker`. On a Mac, review the script and run `pbcopy < tools/storage_review.sh` from the local cartogram-web checkout. Paste the entire block into the Bash console and press Return. The block runs in a subshell and prints `Storage review complete` after both container checks succeed. Share only the summary at the end.

The [release workflow](../.github/workflows/docker-publish.yml#L132) sets `TAG` when deploying the web image. An interactive session may show a [Compose warning](https://docs.docker.com/reference/compose-file/interpolation/) about a missing `TAG`. The report uses `exec` on running containers. It does not pull an image or recreate containers.

The report only reads disk capacity, map and temporary file totals, the last container cleanup report, the tracking ID type, and PostgreSQL aggregates. The surviving rows created in a given week are a lower bound on generation volume. Preview deletion removes many rows. Compare at least two reports across typical busy weeks before deciding on compression or a schema change. Check the last cleanup report after each container replacement. Inspect the cron service and application logs if runs are missing, stale, or unsuccessful. **Do not call the cleanup URL to check its status** because it deletes eligible files and records.

Compare `eligible_for_cleanup` with `eligible_over_24h`. A row that just crossed the cutoff can wait for the next daily run. Rows still eligible after a full day warrant a closer look, even if the latest cleanup reported completion. In v4.6.0 the handler can roll back a database error and still return a completion message.

For each expired record, [cleanup](../internal/routes/maintenance_routes.py) removes its whole map directory, including the processed CSV and custom boundaries, then deletes the database row. It does not discover directories without a matching row. The count of expired records cannot establish whether such directories exist. Backup copies have their own retention schedules.

### Compare map folders with database records

Run the [read-only comparison](../tools/map_folder_review.sh) on a database-backed installation. On a Mac, use `pbcopy < tools/map_folder_review.sh` and paste it into the Droplet Web Console as `cartogram`. The script compares the active web container's `static/userdata` directories with PostgreSQL twice. If the results change, repeat when the service is quiet. It prints aggregate counts and metadata for direct regular files in unmatched directories. It skips symbolic links and never prints sharing keys or reads file contents.

Investigate missing folders as potentially broken maps. For folders without records, repeat the check after the next daily cleanup. Confirm the deployment's database and storage mounts belong together and rule out generation, migration, restoration, or older references before considering removal. The 48-hour count measures directory modification times. Neither age nor a missing row establishes that a folder can be deleted.

The save handler checks the database insert before moving the folder and commits after the move. Failed inserts leave files under the temporary cleanup policy. A failed transfer, interruption, or uncertain commit can still leave files without a row. Preserve those files for review.

## Check backup coverage

The [viewer](../internal/routes/cartogram_routes.py) looks up a shared link's key in the PostgreSQL `cartogram_entry` table. The row supplies the title, map type, display settings, and access dates. The same key identifies a folder under `data/userdata` on the host. The [generator](../internal/carto/project.py) saves processed regional values in `data.csv`, reference geometry in `Geographic Area.json`, and cartogram geometries in JSON files. [Storage](../internal/carto/storage.py) also retains `Input.json` for custom boundaries. A link needs both the row and its corresponding files.

1. Check the Droplet's backup policy, recent backup images, and snapshots. Also check the deployment workflows and any external backup service used by the team.
2. Review [the read-only backup check](../tools/backup_review.sh). From the local checkout on macOS, run `pbcopy < tools/backup_review.sh`. Paste into the Web Console as `cartogram` and press Return. It uses Python 3 on the host and requires no `sudo`. Share just the lines from `Backup indicators` to `Backup review complete`.
3. Treat each match as a lead. The report checks readable cron jobs, timer names, container names and images, likely local archives, and PostgreSQL's log archiving setting. Cron hints describe matched keywords. For up to ten archive candidates the script reports extensions, sizes, and UTC modification dates without opening the archives. A local copy on the same Droplet would be lost with it. [PostgreSQL log archiving](https://www.postgresql.org/docs/current/continuous-archiving.html) also requires a base backup and continuous archived logs for recovery.
4. An unavailable check or zero matches cannot rule out a job with an unrelated name, another account's private schedule, or an external server pulling data. Ask the administrator to confirm the destination, schedule, retention, and latest successful copy of **both** PostgreSQL and the corresponding `data/userdata` files. Verify the copy at the destination.
5. Test a restore into an isolated environment with analytics and scheduled cleanup disabled. Verify that representative shared links retrieve the expected data and geometry. Apply any required expiry and withdrawal deletions before making the restored data available. Avoid [ordinary copies of a live PostgreSQL data directory](https://www.postgresql.org/docs/current/backup-file.html).

## Configure and verify GA4

1. Confirm the web stream for go-cart.io in the intended GA4 property. Record its reporting time zone, internal and developer traffic filters, country reporting, reporting identity, and retention setting. Review [enhanced measurement](https://support.google.com/analytics/answer/9216061?hl=en) and connected destinations. Verify that Scrolls and Form interactions remain off. The small analytics frame can trigger scroll events while the main page stays at the top. Review automatic history, outbound, download, and search collection before deployment. Check for duplicate tags or event creation rules.
2. Use the stream's `G-…` measurement ID in the deployment's `CARTOGRAM_GA_TRACKING_ID`. Empty, legacy, and malformed IDs leave the tag off. Keep the ID out of source control. The web service reads it at startup. Recreate that service with the approved release and environment when ready to deploy.
3. Start in staging with synthetic data. Follow the network checks below with the real tag. After deployment, confirm one consented visit in the intended property's Realtime report. Check page, event, and country reports again after processing. Record the deployment time in UTC and the property's local time. If private values appear, disable collection by clearing the ID and recreating the web service.
4. For a full-year exploration, consider 14 months of event-level retention if available and justified. Keep the shorter two-month setting if detailed exploration is unnecessary. Document the choice and whether activity resets retention. [Google's retention controls](https://support.google.com/analytics/answer/7667196?hl=en) are separate from local study deletion.

### Deploy the regional analytics policy

[Google's regional guidance](https://support.google.com/analytics/answer/12017362?hl=en) calls for `https://*.google-analytics.com` and `https://*.analytics.google.com` in both `connect-src` and `img-src`. The tag chooses its destination. The [Flask frame](../internal/views/tracking.py) allows these sources only after consent, with a valid measurement ID, a known page category, and no query string. A fresh nonce authorizes the frame's inline startup script. Only `https://www.googletagmanager.com` may supply external scripts.

Browsers enforce [every Content Security Policy they receive](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy#multiple_content_security_policies). The host's Nginx policy can still block a destination that Flask allows. The web container release does not install the following host configuration. Test both pieces in staging before an approved rollout.

1. Compare the active HTTPS header with the [header template](../deploy/nginx/go-cart-csp-header.conf). Its default matches the public policy observed on 28 December 2026. If the site policy has changed, preserve those changes and replace only `https://www.google-analytics.com` in `connect-src` and `img-src` with `$go_cart_ga_sources`. Leave `script-src` and the other security headers intact.
2. Include [go-cart-analytics.conf](../deploy/nginx/go-cart-analytics.conf) once in the Nginx `http` block. In the site's HTTPS `server` block **replace** the existing CSP header directive with the header template at the same level. Leaving the original header active will still restrict regional collection.
3. Run `nginx -t` before reloading. Check the headers on an ordinary page, a rejected frame, and a consented frame. The [Nginx map](https://nginx.org/en/docs/http/ngx_http_map_module.html) selects the wildcards only for a successful `/analytics/<page>` response with the frame policy beginning `default-src 'none';`. Other responses retain the ordinary policy, including when the old application is running. Keep the upstream CSP header visible to the browser.
4. Repeat the network checks below. To roll back the proxy change, restore the previous header and remove the map, then validate the configuration before reloading.

### Inspect the network

Compare the site's [Content Security Policy](https://developers.google.com/tag-platform/security/guides/csp) with browser violations on the affected routes. Check each blocked destination and resource type in a controlled test. Do not relax the site policy solely in response to a tag diagnostic.

#### Repeat the controlled browser test

Run the [GA4 review](../tools/ga4_review.py) from the repository root with the [local Python, Playwright, and frontend dependencies](../tools/study/README.md#reproduce-the-demonstration) and curl. Set `CHROMIUM_PATH` if using an existing Chromium executable. Rebuild the frontend after any Vue changes.

Start with the [offline browser tests](../tools/test_tracking.py). A simulated tag tries to send queued events by beacon and fetch as its frame closes. The tests cover withdrawal during a failed save, a late acceptance response, browsers without local storage or BroadcastChannel, and a consented preview.

A local server also checks that a queued download arrives when Chromium saves a page in its back/forward cache. On return, the page must replace the old analytics frame if consent still applies or leave the frame absent if the visitor withdrew consent.

```sh
npm run build:js
PYTHONPATH=internal python -m pytest -q tools/test_tracking.py
```

Then test the actual tag with collection intercepted.

```sh
python tools/ga4_review.py fetch
python tools/ga4_review.py check
python tools/ga4_review.py check --regional
```

1. Only `fetch` accesses the public site and Google. It downloads the homepage, response policies, tracking code, and tag scripts to the ignored file `.scratch/ga4-public.json` without executing them. It can identify a single GA4 destination in the legacy script. If necessary, supply the verified stream ID in `CARTOGRAM_GA_TRACKING_ID`. Refresh the snapshot after any site or Google configuration change.
2. Both checks use fresh Chromium profiles. The browser sees the site address, while [Playwright handles requests locally](https://playwright.dev/python/docs/network). The Flask app uses in-memory SQLite, test map identifiers, sample geometry, and synthetic CSV values. Map generation and external responses are simulated. The Google script runs from the saved copy. Collection attempts receive local responses. Service workers are blocked and a closed proxy and disabled DNS prevent direct fallback.
3. Run `check` with the captured policy first. Even if it reports failures, run `check --regional` separately. The second test verifies that the Nginx template's default matches the capture and simulates its regional header for successful analytics frames only. Both checks retain the Flask policy, and the legacy homepage keeps its original header. Neither command changes any deployment or Google setting.
4. The legacy homepage comparison is informational. Findings for the proposed build produce a nonzero exit status. Check the event counts and names, consent transitions, cookies, policy violations, and any synthetic markers in URLs, headers, or batched request bodies. Compare immediate navigation to the preview against a result with a warning that leaves the editor open. Test withdrawal with a queued page view, after delivery to the local handler, and with the consent response held open during a second tab's reload. A blocked request cannot establish that its contents are safe.

The review counts attempts when the browser starts a request and reports cancellations separately. An intercepted attempt can appear even when navigating away would cancel the request. Before rollout, repeat automatic preview with a local HTTPS receiver or a separate staging property. Verify receipt of one request and one outcome, including on a slow connection. Keep any final Realtime verification separate.

#### Cookie removal and queued events

On withdrawal, the server expires the [GA4 cookies](https://support.google.com/analytics/answer/11397207) for the configured stream (`_ga` and `_ga_<container-id>`) and the legacy `_gid` and `_gat` cookies if present. It derives the stream suffix from its validated measurement ID. On go-cart.io and www.go-cart.io it covers both host and parent-domain cookies. If you replace a stream, account for its old cookie name explicitly. Other streams' cookies are left alone.

**Opt Out** stops measurement in the current tab before saving the choice. Other open tabs receive the change through BroadcastChannel or a storage event. Where available, local storage holds an opt-out expiry (`go-cart:analytics-off`) for up to one year, so a reload during a slow or failed save also stays silent. The expiry can only block measurement. Accepting again requires a successful save, and the server still checks the HttpOnly preference cookie before it serves the tag.

The [analytics frame](../internal/templates/analytics.html) sets Google's [disable flag](https://developers.google.com/tag-platform/security/guides/privacy) and adds a restrictive Content Security Policy before closing. This prevents a queued batch from leaving when the frame closes. Requests already sent cannot be recalled. The server response clears Analytics cookies. Retry a failed save on the cookie page. If the browser blocks both communication methods, other tabs cannot receive an immediate update. Without local storage, new pages depend on the saved cookie.

**Automatic preview** with consent signals `pagehide` to the analytics frame while it is still attached. Chromium can cancel requests started during frame removal. The editor allows up to 250 ms for the tag to finish, including a 25 ms pause after the last observed collection response so a second request can complete. The editor then closes the frame and opens the preview. With measurement off, the preview opens without waiting. Opting out still closes the frame immediately. A blocked or slow tag can miss an event, and a completed browser request cannot establish that Google processed it.

#### Manual checks on an isolated staging site

Use a clean browser profile with the network log preserved through navigation. Inspect request URLs, headers, query strings, and bodies, including batched hits. Look for `gtag/js`, `g/collect`, other Analytics or advertising requests, and `_ga*` cookies. Existing font and library requests are separate from measurement.

| Action | Expected result |
| --- | --- |
| First visit, no choice | No Analytics tag, hits, cookieless pings, or Analytics cookies |
| Opt Out, then return | No measurement. The site remembers the preference |
| Accept on the banner or cookie page | One tag load and one explicit page view. No backlog of earlier actions |
| Return after accepting | One configured tag on each measured page, with the preference already applied |
| Change to Opt Out with another tab open | Both frames close before the save completes. No queued hits leave during withdrawal. Analytics cookies clear on a successful response |
| Accept again | One new tag and page view, with advertising storage and personalization denied |
| Load an embed | Retention refreshes without an Analytics tag |

Use a separate test property or block all outgoing collection. Open a preview, a shared link, an edit link, and an outbound link with distinctive synthetic markers in the key, title, query, column name, and data. Try all three downloads, a successful request, and a failed request. Check that the markers, raw paths, link text, filenames, and errors never occur in Google traffic, including the HTTP Referer, page location, title, and page referrer. The tag runs in an empty same-origin frame with a fixed page category, no referrer, and no download or social links. This limits automatic DOM collection. The frame shares the origin and cannot isolate a malicious script.

### Interpret reports

- Use the published [v4.6.0 release](https://github.com/go-cart-io/cartogram-web/releases/tag/v4.6.0) on 30 May 2026 as a lead. Confirm the actual deployment and rollback times from deployment records. Compare daily views, sessions, users, countries, and events before and after deployment against aggregate server totals where available. Distinguish missing measurement from zero demand. The old identifier and consent changes may also affect coverage. Do not infer the size of the gap from the typo alone.
- Fixed page categories cover home, cookies, contact, create, edit, example, preview, and shared. Register event-scoped dimensions for `map_type` and `outcome`. Count `map_generation` with `outcome=requested` for requests. Success and failure stages are separate events. Counting all of them as requests double-counts completed attempts. The map field is a public sample name or `custom`. The stage distinguishes validation, preparation, generation, storage, throttling, network, timeout, and other request failures. It does not expose detailed exceptions.
- `file_download` records SVG, JSON, or CSV format only. Compare one click with one hit to check for duplication. No event records suitability flags, answers, opt-in, or withdrawal.
- Users and returning users estimate the consenting browser audience. Shared browsers can combine people. Multiple devices, cleared cookies, and private browsing can split one person. Blocking and refusal reduce coverage. Countries are approximate. Engagement time depends on foreground activity, frame behavior, and event delivery. Validate it against timed visits. A missing outcome can also reflect navigation or loss of connectivity. Do not infer abandonment or extrapolate distinct people from these counts.

See Google's [consent overview](https://developers.google.com/tag-platform/security/concepts/consent-mode) and [tag configuration reference](https://developers.google.com/analytics/devguides/collection/ga4/reference/config) for the controls used here.

## After the analytics project

- [ ] Assign an owner and target date for a separate recovery project. Verify [backup coverage](#check-backup-coverage) for PostgreSQL and the corresponding map files. Plan consistent, encrypted copies away from the production server, monitor failures, define expiry and withdrawal rules, and demonstrate a restore with working shared links in isolation.
- [ ] Keep files and directories left by previous upgrades until recovery of both PostgreSQL and the corresponding map files has been verified. Then review each copy for rollback and retention needs and obtain separate approval for removal.
