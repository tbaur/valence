#!/bin/sh
# Copyright (c) 2026 tbaur
#
# Licensed under the Apache License, Version 2.0
# See LICENSE file for full license text
#
# The `valence` command. `make install` copies it to backend/.venv/bin/valence.
#
# It runs Valence from this checkout and keeps the folder it is called from, so a relative
# path in VALENCE_CONFIG_PATH means what it says. It follows links, so a link to it in a
# folder on PATH works too.
set -eu

self=$0
while [ -L "$self" ]; do
  target=$(readlink "$self")
  case $target in
    /*) self=$target ;;
    *) self=$(dirname "$self")/$target ;;
  esac
done
bin=$(CDPATH='' cd "$(dirname "$self")" && pwd)
PYTHONPATH=$(CDPATH='' cd "$bin/../.." && pwd)
export PYTHONPATH
# -P keeps Python from importing out of the folder it is called from.
exec "$bin/python" -P -m app.cli "$@"
