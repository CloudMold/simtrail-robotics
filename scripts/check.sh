#!/bin/sh
set -eu
uv sync --locked --extra dev
uv run --no-sync python -m pytest
record_dir=$(mktemp -d)
trap 'rm -f "$record_dir/mission.json"; rmdir "$record_dir"' EXIT
uv run --no-sync simtrail run "Visit blue, then amber, and return home" --seed 7 --robot rover --planner astar --out "$record_dir/mission.json"
uv run --no-sync simtrail verify "$record_dir/mission.json"
