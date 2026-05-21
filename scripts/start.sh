#!/bin/sh
# Container entrypoint: idempotently init the DB on the persistent volume,
# then hand off to honcho which supervises web + scheduler.
set -e

mkdir -p /data

python -m outbound.cli init

exec honcho start
