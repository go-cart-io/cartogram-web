"""Operator-only synthetic suitability demo. Run from the repository root."""

import argparse
import getpass
import os
import sys
import threading
import time
from pathlib import Path

from study.export import export
from study.store import Store

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / ".scratch" / "study-demo"


def serve(store):
    # No production database, Google tag, public binding, or debug console.
    sys.path.insert(0, str(ROOT / "internal"))
    os.environ["CARTOGRAM_DATABASE_URI"] = "sqlite:///" + str(PRIVATE / "maps.sqlite")
    os.environ["CARTOGRAM_GA_TRACKING_ID"] = ""
    os.environ.pop("POSTGRES_PASSWORD_FILE", None)
    os.environ.pop("FLASK_DEBUG", None)
    from web import create_app, db
    from study.record import install

    app = create_app({"RATELIMIT_ENABLED": False})
    with app.app_context():
        db.create_all()
    install(app, store)
    store.purge()

    def remove_expired():
        while True:
            time.sleep(86400)
            store.purge()

    threading.Thread(target=remove_expired, daemon=True).start()
    app.run(host="127.0.0.1", port=5055, debug=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["serve", "export", "withdraw", "purge", "replay"]
    )
    parser.add_argument("folder", nargs="?", help="New private export directory name")
    args = parser.parse_args()
    os.umask(0o077)
    store = Store(PRIVATE)
    if args.command == "serve":
        serve(store)
    elif args.command in ("export", "replay"):
        if (
            not args.folder
            or Path(args.folder).name != args.folder
            or args.folder == ".."
        ):
            parser.error("Provide a new folder name under .scratch/study-demo")
        if args.command == "replay":
            sys.path.insert(0, str(ROOT / "internal"))
            from study.replay import replay

            replay(PRIVATE / args.folder)
        else:
            print(export(store, PRIVATE / args.folder))
    elif args.command == "withdraw":
        print(
            "Sessions removed",
            store.withdraw(getpass.getpass("Private withdrawal code: ")),
        )
    else:
        print("Expired sessions removed", store.purge())


if __name__ == "__main__":
    main()
