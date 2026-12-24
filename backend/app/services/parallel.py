"""Run independent pieces of work in several processes."""

from __future__ import annotations

import multiprocessing
from collections.abc import Callable, Iterable
from typing import Any

_forked_work: Callable[[Any], Any] | None = None


def spread(work: Callable[[Any], Any], items: list, workers: int) -> Iterable[Any]:
    """Run ``work`` over ``items`` in order, in forked processes if there are workers.

    A fork shares the network's arrays without copying them. It is not safe in
    a process that runs other threads, so only command-line runs ask for it.
    """
    if workers <= 1 or len(items) < 2:
        return map(work, items)
    global _forked_work
    _forked_work = work
    try:
        with multiprocessing.get_context("fork").Pool(min(workers, len(items))) as pool:
            return pool.map(_run_forked, items, chunksize=1)
    finally:
        _forked_work = None


def _run_forked(item: Any) -> Any:
    assert _forked_work is not None
    return _forked_work(item)
