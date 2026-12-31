#!/bin/sh
# Run in cartogram-docker on the host. Keep shell options local when pasted.
(
set -eu

df -h .
docker compose exec -T web python -B - <<'PY'
import os
import shutil
import time
from pathlib import Path


def scan_error(error):
    # Do not expose map keys in filesystem error messages.
    if not isinstance(error, FileNotFoundError):
        raise SystemExit("Cannot read all storage directories")


for root in (Path("static/userdata"), Path("tmp")):
    if not root.is_dir():
        raise SystemExit(f"Storage directory missing: {root}")
    files = size = 0
    for folder, _, names in os.walk(root, onerror=scan_error):
        for name in names:
            if name == ".gitignore":
                continue
            try:
                size += (Path(folder) / name).lstat().st_size
                files += 1
            except OSError as error:
                scan_error(error)  # Files may disappear during concurrent cleanup.
    free = shutil.disk_usage(root).free
    print(root, "files", files, "bytes", size, "available MiB", free // 2**20)

report = Path("/root/cron.txt")
if report.exists():
    print("Cleanup report age in hours", round((time.time() - report.stat().st_mtime) / 3600, 1))
    with report.open("rb") as stream:
        print("Cleanup reported completion", stream.read(64).startswith(b"Removed records older than"))
else:
    print("No cleanup report found")
tag = os.getenv("CARTOGRAM_GA_TRACKING_ID", "")
print("Analytics configuration", "GA4" if tag.startswith("G-") else
      "legacy" if tag.startswith("UA-") else "missing or invalid")
PY

docker compose exec -T postgres psql -X -w -q -x -U cartogram -d cartogram -v ON_ERROR_STOP=1 <<'SQL'
BEGIN READ ONLY;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '15s';
SELECT pg_size_pretty(pg_database_size(current_database())) AS db_size,
       pg_size_pretty(pg_total_relation_size('cartogram_entry')) AS maps_table,
       count(*) AS stored,
       count(*) FILTER (WHERE date_accessed < (now() AT TIME ZONE 'UTC') - interval '366 days') AS eligible_for_cleanup,
       count(*) FILTER (WHERE date_accessed < (now() AT TIME ZONE 'UTC') - interval '367 days') AS eligible_over_24h,
       count(*) FILTER (WHERE date_accessed < date_created) AS backdated_previews,
       count(*) FILTER (WHERE date_created >= (now() AT TIME ZONE 'UTC') - interval '7 days') AS created_last_week_still_stored,
       count(*) FILTER (WHERE date_created >= (now() AT TIME ZONE 'UTC') - interval '30 days') AS created_last_month_still_stored
FROM cartogram_entry;
COMMIT;
SQL
echo 'Storage review complete'
)
