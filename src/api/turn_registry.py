"""内存回合注册表：稳定回合身份、有界事件缓冲、游标补发与显式停止。

只保存已经发给客户端的用户可见事件，不持久化；进程重启后一律视为不可恢复。
"""

from __future__ import annotations

import asyncio
import threading
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from src.api.events import sse_frame

# shortcut: 单回合只保留最近 MAX_EVENTS 条事件，更早游标的续接返回 410；知识问答远达不到。
MAX_EVENTS = 20000
MAX_FINISHED_TURNS = 20
# 墓碑只回答「这个提交身份早已发生」，不需要保留内容；上限防止内存随历史增长。
MAX_EVICTED_SUBMISSIONS = 200
TERMINAL_TYPES = ("done", "error")
# 等待新事件的兜底轮询间隔；事件到达会立即唤醒，不依赖该值。
WAIT_TIMEOUT = 30


class TurnGone(Exception):
    """回合不可续接：缓冲溢出、被淘汰或进程已重启。"""


@dataclass
class Turn:
    """一轮对话的可续接状态；cursor 从 1 单调递增。"""

    turn_id: str
    session_id: str
    submission_id: str | None
    request_key: str
    abort: threading.Event = field(default_factory=threading.Event)
    events: list[dict[str, Any]] = field(default_factory=list)
    trimmed_before: int = 0
    next_cursor: int = 1
    finished: bool = False
    waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = field(default_factory=list)


class TurnRegistry:
    """单进程内存注册表；锁只保护短临界区，唤醒在锁外投递到事件循环。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._by_id: dict[str, Turn] = {}
        self._by_submission: dict[tuple[str, str], Turn] = {}
        self._session_turns: dict[str, list[Turn]] = {}
        self._evicted: OrderedDict[tuple[str, str], None] = OrderedDict()

    def clear(self) -> None:
        """测试与进程重启用：丢弃全部回合。"""
        with self._lock:
            self._by_id.clear()
            self._by_submission.clear()
            self._session_turns.clear()
            self._evicted.clear()

    def find(self, session_id: str, submission_id: str) -> Turn | None:
        """按客户端提交身份查回合；用于响应丢失后的重试去重。"""
        with self._lock:
            return self._by_submission.get((session_id, submission_id))

    def is_evicted(self, session_id: str, submission_id: str) -> bool:
        """该提交身份对应的回合已超出保留窗口：重试应判 410，而不是再跑一次。"""
        with self._lock:
            return (session_id, submission_id) in self._evicted

    def create(
        self,
        session_id: str,
        submission_id: str | None,
        request_key: str,
    ) -> Turn:
        """新建回合并按会话淘汰最老的已完成回合。"""
        turn = Turn(uuid.uuid4().hex, session_id, submission_id, request_key)
        with self._lock:
            self._by_id[turn.turn_id] = turn
            if submission_id:
                self._by_submission[(session_id, submission_id)] = turn
            turns = self._session_turns.setdefault(session_id, [])
            turns.append(turn)
            while len(turns) > MAX_FINISHED_TURNS and turns[0].finished:
                self._forget(turns.pop(0))
        return turn

    def _forget(self, turn: Turn) -> None:
        """调用方已持锁。"""
        self._by_id.pop(turn.turn_id, None)
        if turn.submission_id:
            key = (turn.session_id, turn.submission_id)
            self._by_submission.pop(key, None)
            self._evicted[key] = None
            self._evicted.move_to_end(key)
            while len(self._evicted) > MAX_EVICTED_SUBMISSIONS:
                self._evicted.popitem(last=False)

    def get(self, turn_id: str) -> Turn:
        """按 turn_id 取回合；未知（含重启后）抛 TurnGone。"""
        with self._lock:
            turn = self._by_id.get(turn_id)
        if turn is None:
            raise TurnGone(turn_id)
        return turn

    def append(self, turn: Turn, event: dict[str, Any]) -> dict[str, Any] | None:
        """追加事件并分配游标；显式停止后只放行终态事件。返回带游标的事件或 None。"""
        waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []
        with self._lock:
            if turn.abort.is_set() and event.get("type") not in TERMINAL_TYPES:
                return None
            stamped = {**event, "cursor": turn.next_cursor}
            turn.next_cursor += 1
            turn.events.append(stamped)
            overflow = len(turn.events) - MAX_EVENTS
            if overflow > 0:
                turn.trimmed_before = turn.events[overflow - 1]["cursor"]
                del turn.events[:overflow]
            waiters = list(turn.waiters)
        for loop, waiter in waiters:
            try:
                loop.call_soon_threadsafe(waiter.set)
            except RuntimeError:  # pragma: no cover - 订阅方循环已关闭
                continue
        return stamped

    def finish(self, turn: Turn) -> None:
        """标记回合收尾并唤醒全部订阅者。"""
        with self._lock:
            turn.finished = True
            waiters = list(turn.waiters)
            turn.waiters.clear()
        for loop, waiter in waiters:
            try:
                loop.call_soon_threadsafe(waiter.set)
            except RuntimeError:  # pragma: no cover - 订阅方循环已关闭
                continue

    def stop(self, turn: Turn) -> None:
        """请求协作式停止；终态事件仍会放行。"""
        turn.abort.set()

    def check_replayable(self, turn: Turn, after: int) -> None:
        """起流前校验；不可续接直接抛 TurnGone。"""
        with self._lock:
            if after < turn.trimmed_before or after > turn.next_cursor - 1:
                raise TurnGone(turn.turn_id)

    def read(self, turn: Turn, after: int) -> tuple[list[dict[str, Any]], bool]:
        """返回游标大于 after 的事件与是否已收尾。"""
        with self._lock:
            if after < turn.trimmed_before:
                raise TurnGone(turn.turn_id)
            events = [event for event in turn.events if event["cursor"] > after]
            return events, turn.finished

    async def wait(self, turn: Turn, after: int) -> None:
        """等待新事件或收尾；超时只用于兜底重查，不改变语义。"""
        loop = asyncio.get_running_loop()
        waiter = asyncio.Event()
        with self._lock:
            if turn.finished or turn.next_cursor - 1 > after:
                return
            turn.waiters.append((loop, waiter))
        try:
            await asyncio.wait_for(waiter.wait(), timeout=WAIT_TIMEOUT)
        except asyncio.TimeoutError:
            return
        finally:
            with self._lock:
                turn.waiters = [entry for entry in turn.waiters if entry[1] is not waiter]

    async def follow(self, turn: Turn, after: int) -> AsyncIterator[str]:
        """按游标补发并持续跟随，直到回合收尾；溢出抛 TurnGone。"""
        cursor = after
        while True:
            events, finished = self.read(turn, cursor)
            for event in events:
                cursor = event["cursor"]
                yield sse_frame(event)
            if finished:
                return
            await self.wait(turn, cursor)


turn_registry = TurnRegistry()
