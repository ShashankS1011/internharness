#!/usr/bin/env bash
set -euo pipefail

shopt -s nullglob
workday_shards=(shards/workday-[0-7].json)
test -s shards/fast.json
merge_args=(--state data/state.json --feed-dir site/feed --workday-boards shards/advanced-workday.json
    --workday-details shards/workday-details.json)
if [ -s data/seed_history.json ]; then
    merge_args+=(--seed-history data/seed_history.json)
fi

if [ "${#workday_shards[@]}" -eq 0 ]; then
    python -m internharness merge shards/fast.json "${merge_args[@]}"
elif ! python -m internharness merge shards/fast.json "${workday_shards[@]}" "${merge_args[@]}"; then
    echo "::warning::Merge with Workday shards failed. Retrying with the fast shard only."
    python -m internharness merge shards/fast.json "${merge_args[@]}"
fi
