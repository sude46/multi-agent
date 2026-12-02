"""单进程后台队列：一次推进一场，同一场只允许一个执行者。"""

from __future__ import annotations

import queue as stdlib_queue
import threading
import time
from pathlib import Path

from helix import logs, persistence
from helix.engine import Engine

TERMINAL = ("accepted", "failed")


class RunQueue:
    def __init__(self) -> None:
        self._queue: stdlib_queue.Queue = stdlib_queue.Queue()
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()
        self._thread: threading.Thread | None = None
        self._active = 0
        self._idle = threading.Condition(self._guard)

    def lock_for(self, run_id: str) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(run_id, threading.Lock())

    def submit(self, engine: Engine, requeue: bool = False) -> bool:
        """把一场排进队列；已在队列、正在推进或已结束就返回 False。"""
        if engine.status in TERMINAL:
            return False
        if engine.status == "queued" and not requeue:
            return False
        lock = self.lock_for(engine.id)
        if not lock.acquire(blocking=False):
            return False
        lock.release()
        engine.status = "queued"
        engine.reason = ""
        engine.save()
        logs.event("queue.submit", run=engine.id, status=engine.status)
        self._start()
        with self._guard:
            self._active += 1
        self._queue.put(engine)
        return True

    def _start(self) -> None:
        with self._guard:
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, name="helix-worker", daemon=True)
            self._thread.start()

    def _loop(self) -> None:
        while True:
            engine = self._queue.get()
            if engine is None:
                self._queue.task_done()
                return
            try:
                self._run(engine)
            finally:
                with self._guard:
                    self._active -= 1
                    self._idle.notify_all()
                self._queue.task_done()

    def _run(self, engine: Engine) -> None:
        lock = self.lock_for(engine.id)
        with lock:
            if engine.status in TERMINAL:
                return
            engine.status = "running"
            engine.reason = ""
            engine.save()
            logs.event("queue.start", run=engine.id)
            try:
                engine.play()
            except Exception as exc:  # 后台异常不能带走整个 worker
                engine.status = "failed"
                engine.reason = f"后台推进失败：{exc}"
                engine.save()
                logs.event("queue.error", run=engine.id, error=str(exc))
            else:
                logs.event("queue.finish", run=engine.id, status=engine.status, beats=engine.beat_no)

    def wait_idle(self, timeout: float = 60.0) -> bool:
        deadline = time.monotonic() + timeout
        with self._guard:
            while self._active > 0 or not self._queue.empty():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._idle.wait(remaining)
            return True

    def stats(self) -> dict:
        with self._guard:
            return {
                "active": self._active,
                "queued": self._queue.qsize(),
                "worker": bool(self._thread and self._thread.is_alive()),
            }

    def recover(self, workspace: Path) -> list[Engine]:
        """服务启动时把 queued / running 的残留运行重新排进队列。"""
        engines = []
        for item in persistence.list_summaries(workspace):
            if item.get("status") not in ("queued", "running"):
                continue
            try:
                engine = Engine.resume(item["id"], workdir=Path(item["workdir"]))
            except (FileNotFoundError, RuntimeError):
                continue
            if self.submit(engine, requeue=True):
                engines.append(engine)
        return engines


queue = RunQueue()
