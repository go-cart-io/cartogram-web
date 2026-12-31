#!/bin/sh
# Read-only hints for a cartogram deployment. Paste into the Droplet console.
# Never print raw commands, filenames, container details, or destinations.
python3 -B - <<'BACKUP_REVIEW'
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

project = Path.home() / "cartogram-docker"
if not project.is_dir():
    raise SystemExit("Open the console as the owner of ~/cartogram-docker.")

patterns = {
    "backup keyword": r"back[-_]?up",
    "PostgreSQL dump": r"pg_dump",
    "PostgreSQL backup tool": r"pg_basebackup|pgbackrest|barman|wal[-_][eg]\b",
    "backup utility": r"restic|borg|duplicity|duplicati|kopia",
    "transfer utility": r"rclone|rsync|s3cmd|aws\s+s3\b",
}


def output(*args):
    try:
        result = subprocess.run(
            args, cwd=project, env=dict(os.environ, LC_ALL="C"), timeout=15,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode == 0:
        return result.stdout.strip()
    if args[0] == "crontab" and result.stderr.startswith("no crontab for "):
        return ""
    return None


def active_lines(text):
    # Ubuntu's package database backup does not cover the application.
    return [line for line in text.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
            and "dpkg-db-backup" not in line]


def hints(text):
    return [name for name, regex in patterns.items() if re.search(regex, text, re.I)]


print("Backup indicators (possible matches only)")
for label, text in [
    ("Account cron entries", output("crontab", "-l")),
    ("System timers", output("systemctl", "list-timers", "--all", "--no-legend", "--no-pager")),
    ("Account timers", output("systemctl", "--user", "list-timers", "--all", "--no-legend", "--no-pager")),
    ("Containers including stopped", output("docker", "ps", "-a", "--format", "{{.Names}} {{.Image}}")),
]:
    if text is None:
        print(label, "unavailable")
    else:
        print(label, "matching lines", sum(bool(hints(line)) for line in active_lines(text)))

cron_files = [Path("/etc/crontab")]
missed = 0
for period in ("d", "hourly", "daily", "weekly", "monthly"):
    try:
        cron_files.extend((Path("/etc") / ("cron." + period)).iterdir())
    except FileNotFoundError:
        pass
    except OSError:
        missed += 1
hits = 0
for path in cron_files:
    if path.name.startswith(".") or path.name in ("dpkg", "dpkg-db-backup"):
        continue
    try:
        if not path.is_file():
            continue
        commands = "\n".join(active_lines(path.read_text(errors="replace")))
        markers = hints(path.name + "\n" + commands)
        if markers:
            hits += 1
            if re.search(r"cartogram|go-cart[.-]io", commands, re.I):
                markers.append("project reference")
            if "userdata" in commands.lower():
                markers.append("userdata reference")
            if not hints(commands):
                markers.append("name only")
            print("Cron hint", path.parent.name, ", ".join(markers))
    except OSError:
        missed += 1
print("System cron files matching", hits, "unreadable items", missed)

# Only check names and metadata. Never read an archive or walk map data.
archives = re.compile(r"\.(sql|dump|backup|tar|tgz|zip)(\.(gz|xz|bz2|zst|gpg|enc))*$", re.I)
copies = missed = 0
for folder in (project, project / "data", project / "backup", project / "backups",
               Path.home() / "backup", Path.home() / "backups"):
    try:
        for path in sorted(folder.iterdir()):
            suffix = archives.search(path.name)
            if not suffix or not path.is_file():
                continue
            meta = path.stat()
            copies += 1
            if copies <= 10:
                date = datetime.fromtimestamp(meta.st_mtime, timezone.utc).date()
                kind = suffix.group().lower()
                if re.fullmatch(r"postgres\d+_backup\.sql", path.name, re.I):
                    kind += " (possible PostgreSQL migration copy)"
                print("Archive hint", kind, meta.st_size, "bytes, modified", date, "UTC")
    except FileNotFoundError:
        pass
    except OSError:
        missed += 1
print("Possible local archives", copies, "unreadable locations", missed)

mode = output("docker", "compose", "exec", "-T", "postgres", "psql",
              "-X", "-w", "-At", "-U", "cartogram", "-d", "cartogram",
              "-c", "SHOW archive_mode")
print("PostgreSQL WAL archiving", mode if mode in ("on", "off", "always") else "unavailable")
print("Root's private cron, other accounts, and external services are outside this check.")
print("Backup review complete")
BACKUP_REVIEW
