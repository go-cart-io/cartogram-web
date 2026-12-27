# Map retention and audience reporting

## Check storage before changing it

The production image schedules `/cleanup` at midnight in the container. A new preview's access timestamp is deliberately backdated by 365 days. The cleanup query removes rows and map directories when the timestamp is **older than 366 days**. With daily runs, this gives preview-only maps about 24–48 hours. A preview visit does not reset the clock. Share sends a small POST for stored user maps. A shared view or embedded load also refreshes access. Any of these gives about a year from the latest action. Temporary files have a separate one-day modification-time cutoff.

From this checkout, an operator with a configured SSH alias for the deployment account can run the aggregate report without copying the repository onto the host.

```sh
ssh "$CARTOGRAM_SSH_ALIAS" 'cd ~/cartogram-docker && sh -s' < tools/storage_review.sh
```

An operator already signed into the Droplet Web Console can use the same [report](../tools/storage_review.sh). In the console, run `cd ~/cartogram-docker`. On a Mac, review the script and run `pbcopy < tools/storage_review.sh` from the local cartogram-web checkout. Paste the entire block into the Bash console and press Return. The block runs in a subshell and prints `Storage review complete` after both container checks succeed. Share only the summary at the end.

The [release workflow](../.github/workflows/docker-publish.yml#L132) sets `TAG` when deploying the web image. An interactive session may show a [Compose warning](https://docs.docker.com/reference/compose-file/interpolation/) about a missing `TAG`. The report uses `exec` on running containers. It does not pull an image or recreate containers.

The report only reads disk capacity, map and temporary file totals, the last container cleanup report, the tracking ID type and PostgreSQL aggregates. The surviving rows created in a given week are a lower bound on generation volume. Preview deletion removes many rows. Compare at least two reports across typical busy weeks before deciding on compression or a schema change. Check the last cleanup report after each container replacement. Inspect the cron service and application logs if runs are missing, stale or unsuccessful. **Do not call the cleanup URL to check its status** because it deletes eligible files and records.

Compare `eligible_for_cleanup` with `eligible_over_24h`. A row that just crossed the cutoff can wait for the next daily run. Rows still eligible after a full day warrant a closer look, even if the latest cleanup reported completion. In v4.6.0 the handler can roll back a database error and still return a completion message.

For each expired record, [cleanup](../internal/routes/maintenance_routes.py) removes its whole map directory, including the processed CSV and custom boundaries, then deletes the database row. It does not discover directories without a matching row. The count of expired records cannot establish whether such directories exist. Backup copies have their own retention schedules.

### Compare map folders with database records

Run the [read-only comparison](../tools/map_folder_review.sh) on a database-backed installation. On a Mac, use `pbcopy < tools/map_folder_review.sh` and paste it into the Droplet Web Console as `cartogram`. The script compares the active web container's `static/userdata` directories with PostgreSQL twice. If the results change, repeat when the service is quiet. It prints aggregate counts and metadata for direct regular files in unmatched directories. It skips symbolic links and never prints sharing keys or reads file contents.

Investigate missing folders as potentially broken maps. For folders without records, repeat the check after the next daily cleanup. Confirm the deployment's database and storage mounts belong together and rule out generation, migration, restoration or older references before considering removal. The 48-hour count measures directory modification times. Neither age nor a missing row establishes that a folder can be deleted.

The save handler checks the database insert before moving the folder and commits after the move. Failed inserts leave files under the temporary cleanup policy. A failed transfer, interruption or uncertain commit can still leave files without a row. Preserve those files for review.

## Check backup coverage

The [viewer](../internal/routes/cartogram_routes.py) looks up a shared link's key in the PostgreSQL `cartogram_entry` table. The row supplies the title, map type, display settings and access dates. The same key identifies a folder under `data/userdata` on the host. The [generator](../internal/carto/project.py) saves processed regional values in `data.csv`, reference geometry in `Geographic Area.json` and cartogram geometries in JSON files. [Storage](../internal/carto/storage.py) also retains `Input.json` for custom boundaries. A link needs both the row and its corresponding files.

1. Check the Droplet's backup policy, recent backup images and snapshots. Also check the deployment workflows and any external backup service used by the team.
2. Review [the read-only backup check](../tools/backup_review.sh). From the local checkout on macOS, run `pbcopy < tools/backup_review.sh`. Paste into the Web Console as `cartogram` and press Return. It uses Python 3 on the host and requires no `sudo`. Share just the lines from `Backup indicators` to `Backup review complete`.
3. Treat each match as a lead. The report checks readable cron jobs, timer names, container names and images, likely local archives and PostgreSQL's log archiving setting. Cron hints describe matched keywords. For up to ten archive candidates the script reports extensions, sizes and UTC modification dates without opening the archives. A local copy on the same Droplet would be lost with it. [PostgreSQL log archiving](https://www.postgresql.org/docs/current/continuous-archiving.html) also requires a base backup and continuous archived logs for recovery.
4. An unavailable check or zero matches cannot rule out a job with an unrelated name, another account's private schedule or an external server pulling data. Ask the administrator to confirm the destination, schedule, retention and latest successful copy of **both** PostgreSQL and the corresponding `data/userdata` files. Verify the copy at the destination.
5. Test a restore into an isolated environment with analytics and scheduled cleanup disabled. Verify that representative shared links retrieve the expected data and geometry. Apply any required expiry and withdrawal deletions before making the restored data available. Avoid [ordinary copies of a live PostgreSQL data directory](https://www.postgresql.org/docs/current/backup-file.html).

## After the analytics project

- [ ] Assign an owner and target date for a separate recovery project. Verify [backup coverage](#check-backup-coverage) for PostgreSQL and the corresponding map files. Plan consistent, encrypted copies away from the production server, monitor failures, define expiry and withdrawal rules, and demonstrate a restore with working shared links in isolation.
- [ ] Keep files and directories left by previous upgrades until recovery of both PostgreSQL and the corresponding map files has been verified. Then review each copy for rollback and retention needs and obtain separate approval for removal.
