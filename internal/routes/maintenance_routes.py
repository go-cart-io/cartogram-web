import datetime
import os
import shutil

import handlers
import settings
from carto.retention import RETENTION
from database import db
from flask import Blueprint, Response, redirect, render_template
from utils import file_utils

maintenance_bp = Blueprint("maintenance", __name__)


@maintenance_bp.route("/cleanup", methods=["GET"])
def cleanup():
    # Keep cleaning temporary files even if removing an expired map fails.
    map_cleanup_failed = False
    num_records = 0
    year_ago = datetime.datetime.now(datetime.UTC) - RETENTION
    if settings.USE_DATABASE:
        try:
            from models import CartogramEntry

            records = (
                CartogramEntry.query.filter(CartogramEntry.date_accessed < year_ago)
                .with_for_update()
                .all()
            )
            root = file_utils.get_safepath("static/userdata")
            for record in records:
                folder_path = file_utils.get_safepath(root, record.string_key)
                if os.path.dirname(folder_path) != root:
                    continue
                if os.path.exists(folder_path):
                    shutil.rmtree(folder_path)
                db.session.delete(record)
                num_records += 1

            db.session.commit()

        except Exception:
            db.session.rollback()
            map_cleanup_failed = True

    # Remove temporary files and folders last modified more than a day ago.
    num_files = 0
    num_folders = 0
    tmp_folder_list = os.listdir(file_utils.get_safepath("tmp"))
    for file in tmp_folder_list:
        if file == ".gitignore":
            continue

        file_path = file_utils.get_safepath("tmp", file)
        days_ago = datetime.datetime.now(datetime.UTC) - datetime.timedelta(days=1)
        try:
            mod_time = os.stat(file_path).st_mtime
            if mod_time < days_ago.timestamp():
                if os.path.isfile(file_path):
                    os.unlink(file_path)
                    num_files = num_files + 1
                else:
                    shutil.rmtree(file_path)
                    num_folders = num_folders + 1

        except Exception as e:
            print(e)

    if map_cleanup_failed:
        return "Cartogram cleanup failed", 500
    return f"Removed records older than {year_ago.strftime('%d %B %Y - %H:%M:%S')} ({num_records} records). Removed {num_files} files and {num_folders} folders that are older than 1 day."


@maintenance_bp.route(
    "/embed/map/<map_name>", methods=["GET"], defaults={"mode": "embed"}
)
@maintenance_bp.route("/cartogram/<map_name>", methods=["GET"], defaults={"mode": None})
def map_old(map_name, mode):
    if not handlers.has_handler(map_name):
        return Response("Not found", status=404)

    if mode == "embed":
        return redirect(f"/view/map/{map_name}/embed", code=301)
    else:
        return redirect(f"/view/map/{map_name}", code=301)


@maintenance_bp.route("/cart/<key>", methods=["GET"])
@maintenance_bp.route("/embed/cart/<key>", methods=["GET"])
def cartogram_old(key):
    return (
        render_template("404_code_expired.html", title="Outdated share/embed code"),
        404,
    )
