import multiprocessing
import os
import threading
from collections import Counter
from queue import Empty, Queue

import pytest

from internharness.agent.store import Store


def _append_event(root, event_id, started, proceed, finished):
    started.put(event_id)
    if not proceed.wait(timeout=10):
        return
    try:
        result = Store(root).append_event(event_id, "posting-1", "saved")
    except Exception as exc:
        finished.put(exc)
    else:
        finished.put(result)


@pytest.mark.parametrize("worker_kind", ["threads", "processes"])
def test_tracker_serializes_contenders_and_deduplicates_racing_retries(tmp_path, worker_kind):
    private = Store(tmp_path / "student")
    use_processes = worker_kind == "processes"
    if use_processes:
        context = multiprocessing.get_context("spawn")
        worker_class = context.Process
        started, finished = context.Queue(), context.Queue()
        proceed = context.Event()
    else:
        worker_class = threading.Thread
        started, finished = Queue(), Queue()
        proceed = threading.Event()

    event_ids = ["retry", "distinct-1", "retry", "distinct-2"]
    workers = []
    try:
        with private._write():
            for event_id in event_ids:
                worker = worker_class(
                    target=_append_event, args=(private.root, event_id, started, proceed, finished),
                )
                worker.start()
                workers.append(worker)
            assert Counter(started.get(timeout=10) for _ in workers) == Counter(event_ids)
            proceed.set()
            # A non-waiting writer would fail while the parent holds this lock.
            with pytest.raises(Empty):
                finished.get(timeout=0.1)
        results = [finished.get(timeout=10) for _ in workers]
    finally:
        proceed.set()
        for worker in workers:
            worker.join(timeout=5)
            if use_processes and worker.is_alive():
                worker.terminate()
                worker.join(timeout=5)

    for worker in workers:
        assert not worker.is_alive()
        if use_processes:
            assert worker.exitcode == 0
    for result in results:
        if isinstance(result, Exception):
            raise result
    assert Counter((result["event_id"], result["deduplicated"]) for result in results) == {
        ("retry", False): 1, ("retry", True): 1, ("distinct-1", False): 1, ("distinct-2", False): 1,
    }
    assert Counter(event["event_id"] for event in private.read("tracker")["events"]) == {
        "retry": 1, "distinct-1": 1, "distinct-2": 1,
    }


def test_store_searches_unreadable_ancestor_and_refuses_symlink(tmp_path):
    ancestor = tmp_path / "traverse-only"
    ancestor.mkdir(mode=0o700)
    target = tmp_path / "outside"
    target.mkdir(mode=0o700)
    (ancestor / "link").symlink_to(target, target_is_directory=True)
    ancestor.chmod(0o311)
    try:
        if os.geteuid() != 0:
            with pytest.raises(PermissionError):
                os.listdir(ancestor)
        private = Store(ancestor / "student")
        profile = private.update("profile", {"target_family": "data"})
        assert private.read("profile") == profile

        linked = Store(ancestor / "link" / "student")
        with pytest.raises(OSError):
            linked.read("profile")
        with pytest.raises(OSError):
            linked.update("profile", {"target_family": "swe"})
        assert not (target / "student").exists()
    finally:
        ancestor.chmod(0o700)
