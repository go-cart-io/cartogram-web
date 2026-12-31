"""Exercise the image entrypoint with a disposable database and no server."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def start(tmp_path, **settings):
    # Do not inherit a developer's database, secret files, or Flask configuration.
    return subprocess.run(
        ["sh", ROOT / "tools/entrypoint.sh", "touch", tmp_path / "started"],
        cwd=ROOT / "internal",
        env={
            "PATH": os.pathsep.join([str(Path(sys.executable).parent), os.defpath]),
            "HOME": str(tmp_path),
            "FLASK_SKIP_DOTENV": "1",
            **settings,
        },
        capture_output=True,
        text=True,
        timeout=90,
    )


def test_default_app_migrates_before_starting(tmp_path):
    db = tmp_path / "maps.sqlite"
    result = start(tmp_path, CARTOGRAM_DATABASE_URI=f"sqlite:///{db}")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "started").exists()
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone()
        connection.execute("SELECT settings FROM cartogram_entry LIMIT 0")


def test_failed_migration_stops_startup(tmp_path):
    result = start(
        tmp_path, CARTOGRAM_DATABASE_URI="sqlite://", FLASK_APP="missing_app"
    )
    assert result.returncode != 0
    assert "Migration failed" in result.stderr
    assert "Migrations completed" not in result.stdout
    assert not (tmp_path / "started").exists()


def test_unset_database_skips_migrations(tmp_path):
    result = start(tmp_path)
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "started").exists()
    assert "migrations" not in result.stdout.lower()


def test_empty_database_setting_stops_startup(tmp_path):
    result = start(tmp_path, CARTOGRAM_DATABASE_URI="")
    assert result.returncode != 0
    assert "CARTOGRAM_DATABASE_URI is empty" in result.stderr
    assert not (tmp_path / "started").exists()
