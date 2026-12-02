#!/bin/sh
set -eu
uv sync --locked --extra dev --extra hardware
uv run --no-sync python -m pytest
record_dir=$(mktemp -d)
trap 'rm -rf "$record_dir"' EXIT
uv run --no-sync simtrail run "Visit blue, then amber, and return home" --seed 7 --robot rover --planner astar --out "$record_dir/mission.json"
uv run --no-sync simtrail verify "$record_dir/mission.json"
uv run --no-sync python examples/custom_planner.py "$record_dir/runs"
for revision in v1 v2; do
    uv run --no-sync simtrail suite capture "$record_dir/runs/suite.json" --from-records "$record_dir/runs/$revision" --out "$record_dir/$revision"
done
uv run --no-sync simtrail suite compare "$record_dir/v1" "$record_dir/v2" --out "$record_dir/forward"
gate_code=0
uv run --no-sync simtrail suite compare "$record_dir/v2" "$record_dir/v1" --out "$record_dir/reverse" || gate_code=$?
test "$gate_code" -eq 1
uv run --no-sync python -m simtrail.fault_bench --from-observations simtrail/web/detective/observations.json --verify simtrail/web/detective/benchmark.json > /dev/null
uv run --no-sync python -m simtrail.slip_study --from-observations simtrail/web/detective/slip-observations.json --verify simtrail/web/detective/slip.json > /dev/null
uv run --no-sync python scripts/refresh_checkup.py --verify
uv run --no-sync python scripts/refresh_reader_demo.py --verify
uv run --no-sync python scripts/refresh_dimensional_demo.py --verify
cmp examples/mesh-repair/example.html simtrail/web/mesh-repair/index.html
cmp examples/servo-receipt/example.html simtrail/web/servo/index.html
cmp examples/assembly-review/relapse.zh.html simtrail/web/dossier/index.html
cmp examples/assembly-review/relapse.en.html simtrail/web/dossier/english.html
cmp examples/endurance/example.html simtrail/web/endurance/index.html
cmp examples/tool-contract/example.html simtrail/web/tool-contract/index.html
cmp examples/static-weighing/example.html simtrail/web/static-weighing/index.html
