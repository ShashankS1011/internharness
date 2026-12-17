from collections import Counter
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from internharness.registry import (
    WORKDAY_ROTATION_GROUPS,
    load_registry,
    rotation_group,
    rotation_slot,
    select_boards,
    shard_index,
)


def test_workday_shards_cover_every_tenant_once():
    boards = load_registry()
    workday = [board for board in boards if board.ats == "workday"]
    assert len(workday) == len({board.token.lower() for board in workday}) == 1543
    assert sum(board.priority for board in workday) == 32
    assert Counter(board.ats for board in boards if board.ats != "workday") == {
        "greenhouse": 777, "lever": 339, "ashby": 699, "smartrecruiters": 92, "workable": 79,
    }
    selected = [
        board for index in range(8)
        for board in select_boards(boards, providers=["workday"], shard=index, total=8)
    ]
    assert Counter(board.key for board in selected) == Counter(board.key for board in workday)


def test_workday_hash_is_stable_across_site_changes():
    adobe = next(board for board in load_registry() if board.key == "workday:adobe/wd5/external_experienced")
    assert adobe.priority
    assert shard_index(adobe, 8) == 4
    assert shard_index(replace(adobe, token="ADOBE", wd="wd1", site="new"), 8) == 4


def test_workday_rotation_determinism_and_full_coverage():
    boards = load_registry()
    workday = [board for board in boards if board.ats == "workday"]
    assert WORKDAY_ROTATION_GROUPS == 4

    # Determinism and tenant-level stability across site/cluster changes.
    adobe = next(board for board in workday if board.key == "workday:adobe/wd5/external_experienced")
    g1 = rotation_group(adobe, WORKDAY_ROTATION_GROUPS)
    assert g1 == rotation_group(adobe, WORKDAY_ROTATION_GROUPS)
    assert g1 == rotation_group(replace(adobe, token="ADOBE", wd="wd1", site="new"), WORKDAY_ROTATION_GROUPS)

    # Full coverage: across K runs and 8 shards, every Workday board is polled exactly once,
    # and every (shard, rotation) bucket is non-empty (independent of shard_index).
    seen = []
    for shard in range(8):
        for rot in range(WORKDAY_ROTATION_GROUPS):
            bucket = select_boards(
                boards, providers=["workday"], shard=shard, total=8,
                rotation=rot, rotation_groups=WORKDAY_ROTATION_GROUPS,
            )
            assert bucket, f"empty bucket for shard={shard}, rotation={rot}"
            seen.extend(bucket)
    assert len(seen) == len(workday)
    assert Counter(b.key for b in seen) == Counter(b.key for b in workday)

    # Non-Workday ATS boards are never filtered out by rotation.
    gh_all = select_boards(boards, providers=["greenhouse"])
    gh_rot0 = select_boards(boards, providers=["greenhouse"], rotation=0, rotation_groups=WORKDAY_ROTATION_GROUPS)
    assert gh_rot0 == gh_all

    # 10-minute slot cycles cleanly through 0..K-1.
    base = datetime(2026, 12, 16, 0, 0, tzinfo=timezone.utc)
    slots = [rotation_slot(base + timedelta(minutes=10 * i), groups=WORKDAY_ROTATION_GROUPS) for i in range(8)]
    assert len(set(slots[:WORKDAY_ROTATION_GROUPS])) == WORKDAY_ROTATION_GROUPS
    assert slots[:WORKDAY_ROTATION_GROUPS] == slots[WORKDAY_ROTATION_GROUPS:]
