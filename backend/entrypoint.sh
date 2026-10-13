#!/bin/sh
set -e
# Dev compose bind-mounts the source and installs deps on start; the prod image has
# them baked in (docker-compose.prod.yml sets SKIP_PIP_INSTALL=1).
if [ "${SKIP_PIP_INSTALL:-0}" != "1" ]; then
  pip install -q -r requirements.txt
fi
python manage.py collectstatic --noinput
exec "$@"
