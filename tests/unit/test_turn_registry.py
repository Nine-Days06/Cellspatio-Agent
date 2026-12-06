"""回合注册表：游标、去重、有界缓冲与停止语义。"""

from __future__ import annotations

import asyncio

import pytest

from src.api import turn_registry as registry_module
from src.api.turn_registry import TurnGone, TurnRegistry


@pytest.fixture
def registry() -> TurnRegistry:
    return TurnRegistry()


def test_cursor_is_monotonic_and_trimming_expires_old_cursors(registry, monkeypatch):
    monkeypatch.setattr(registry_module, "MAX_EVENTS", 2)
    turn = registry.create("s1", "sub", "key")
    for index in range(3):
        registry.append(turn, {"type": "delta", "text": str(index)})

    events, _ = registry.read(turn, 2)
    assert [event["cursor"] for event in events] == [3]
    with pytest.raises(TurnGone):
        registry.read(turn, 0)


def test_submission_identity_finds_existing_turn(registry):
    turn = registry.create("s1", "sub", "key")
    assert registry.find("s1", "sub") is turn
    assert registry.find("s2", "sub") is None


def test_evicted_submission_is_remembered_as_tombstone(registry, monkeypatch):
    monkeypatch.setattr(registry_module, "MAX_FINISHED_TURNS", 1)
    first = registry.create("s1", "sub", "key")
    registry.finish(first)
    registry.create("s1", "next", "key")

    assert registry.find("s1", "sub") is None
    assert registry.is_evicted("s1", "sub") is True
    assert registry.is_evicted("s1", "next") is False


def test_tombstones_are_bounded_and_cleared(registry, monkeypatch):
    monkeypatch.setattr(registry_module, "MAX_FINISHED_TURNS", 1)
    monkeypatch.setattr(registry_module, "MAX_EVICTED_SUBMISSIONS", 1)
    for submission in ("old", "new"):
        turn = registry.create("s1", submission, "key")
        registry.finish(turn)
    registry.create("s1", "live", "key")

    assert registry.is_evicted("s1", "new") is True
    assert registry.is_evicted("s1", "old") is False

    registry.clear()
    assert registry.is_evicted("s1", "new") is False


def test_stop_only_lets_terminal_events_through(registry):
    turn = registry.create("s1", None, "key")
    registry.stop(turn)
    assert registry.append(turn, {"type": "delta", "text": "x"}) is None
    assert registry.append(turn, {"type": "done", "message_id": 1}) is not None


def test_unknown_turn_is_gone(registry):
    with pytest.raises(TurnGone):
        registry.get("missing")


async def test_follow_replays_then_finishes(registry):
    turn = registry.create("s1", None, "key")
    registry.append(turn, {"type": "delta", "text": "a"})
    registry.append(turn, {"type": "done", "message_id": 1})
    registry.finish(turn)

    frames = [frame async for frame in registry.follow(turn, 0)]

    assert len(frames) == 2
    assert '"cursor": 1' in frames[0] and '"cursor": 2' in frames[1]


async def test_follow_waits_for_late_events(registry):
    turn = registry.create("s1", None, "key")

    async def produce():
        await asyncio.sleep(0.05)
        registry.append(turn, {"type": "delta", "text": "late"})
        registry.finish(turn)

    task = asyncio.create_task(produce())
    frames = [frame async for frame in registry.follow(turn, 0)]
    await task

    assert len(frames) == 1 and '"late"' in frames[0]
