from collections import Counter
from dataclasses import replace

from internharness.registry import load_registry, select_boards, shard_index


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
