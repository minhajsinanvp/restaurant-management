#!/bin/sh
set -e
pip install -q -r requirements.txt
python manage.py collectstatic --noinput
exec "$@"
