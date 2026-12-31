#!/bin/sh
# Run on the Droplet as cartogram. Only totals leave the web container.
cd "$HOME/cartogram-docker" && docker compose exec -T web python -B - <<'MAP_REVIEW'
import os
import stat
import time
from contextlib import closing
from datetime import datetime, timezone


def snapshot(connection):
    folders = {}
    links = 0
    with os.scandir("static/userdata") as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                links += 1
            elif stat.S_ISDIR(info.st_mode):
                folders[entry.name] = (info.st_ino, info.st_mtime_ns)

    with connection.cursor() as cursor:
        cursor.execute("SELECT string_key FROM cartogram_entry")
        rows = {key for (key,) in cursor}
    connection.rollback()
    return folders, rows, links


def file_totals(unmatched):
    """Only direct regular files. Never read a file or follow a folder link."""
    names = {"data.csv": 0, "Input.json": 0, "Geographic Area.json": 0}
    files = size = 0
    earliest = latest = None
    for key in unmatched:
        path = os.path.join("static/userdata", key)
        folder = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    if entry.name in names:
                        names[entry.name] += 1
                    files += 1
                    size += info.st_size
                    if earliest is None or info.st_mtime < earliest:
                        earliest = info.st_mtime
                    if latest is None or info.st_mtime > latest:
                        latest = info.st_mtime
        finally:
            os.close(folder)
    dates = [datetime.fromtimestamp(t, timezone.utc).date().isoformat()
             for t in (earliest, latest) if t is not None]
    return files, size, names, dates


def review():
    import psycopg2
    import settings

    with closing(psycopg2.connect(
        settings.DATABASE_URI, connect_timeout=5,
        options="-c default_transaction_read_only=on -c lock_timeout=2000 -c statement_timeout=15000",
    )) as connection:
        first = snapshot(connection)
        folders, rows, links = first
        unmatched = folders.keys() - rows
        files, size, names, dates = file_totals(unmatched)
        time.sleep(2)
        second = snapshot(connection)
    if first != second:
        raise SystemExit("Map storage changed during the check. Repeat when quiet.")

    cutoff = time.time_ns() - 48 * 3600 * 10**9
    print("Map folder review (two consistent scans)")
    print("Database rows", len(rows))
    print("Map directories", len(folders))
    print("Matched", len(rows & folders.keys()))
    print("Directories without rows", len(unmatched))
    print("Of those, directory modified over 48h ago", sum(folders[k][1] < cutoff for k in unmatched))
    print("Rows without directories", len(rows - folders.keys()))
    print("Symbolic links skipped", links)
    print("Direct regular files in unmatched directories", files, "bytes", size)
    print("Unmatched directories by file", names)
    if dates:
        print("File modification range (UTC)", *dates)
    print("Map folder review complete")


try:
    review()
except Exception:
    # File and database exceptions can include private paths or connection details.
    raise SystemExit("Map folder review unavailable. No counts verified.") from None
MAP_REVIEW
