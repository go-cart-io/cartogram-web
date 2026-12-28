#!/bin/sh

# settings.py enables database-backed storage whenever the variable is present.
if [ "${CARTOGRAM_DATABASE_URI+set}" = set ]; then
  if [ -z "$CARTOGRAM_DATABASE_URI" ]; then
    echo "CARTOGRAM_DATABASE_URI is empty. Set a URI or unset the variable." >&2
    exit 1
  fi

  echo "Waiting for database..."
  until python3 -c "
from sqlalchemy import text
from web import create_app, db
with create_app().app_context():
    db.session.execute(text('SELECT 1'))
"; do
    sleep 1
  done
  echo "Database ready! Applying migrations..."
  flask --app "${FLASK_APP:-web.py}" db upgrade || {
    echo "Migration failed. Stopping startup." >&2
    exit 1
  }
  echo "Migrations completed!"
fi

# Check the first argument passed to the entrypoint
if [ "$1" = "production" ]; then
  echo "Running in production mode: starting Gunicorn/Cron..."
  exec sh -c "cron & gunicorn --bind $CARTOGRAM_HOST:$CARTOGRAM_PORT -w $CARTOGRAM_GUNICORN_WORKERS $CARTOGRAM_GUNICORN_OPTIONS \"web:create_app()\""
elif [ "$1" = "development" ]; then
  echo "Running in development mode: sleeping indefinitely..."
  exec sleep infinity
else
  echo "No specific mode provided. Executing given command directly: $*"
  exec "$@"
fi
