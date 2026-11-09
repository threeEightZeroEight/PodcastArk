"""Worker 生产运行时：持续轮询 + 空闲等待 + stale 节流回收 + 优雅退出（OP-012）。

- 复用 `WorkerRunner.run_once`（其内部按 phase 管理事务），运行时**不持有长事务**。
- **空闲等待**：`no_task` 时按 `idle_interval_seconds` 等待，等待可被退出信号打断 → **避免忙循环**。
- **异常恢复**：单轮异常记录日志 + 退避等待后继续；退避等待同样可被退出信号打断，持续性故障不会形成高速重试。
- **stale 回收**：按 `stale_scan_interval_seconds` **节流**调用 `requeue_stale_jobs`（沿用既有 CAS 并发保护），
  不在每轮扫描。
- **优雅退出**：`stop_event` 置位后结束当前轮并返回；资源关闭由调用方（`main`）负责，不强中断进行中的事务。
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, Optional

from services.api.app.db import jobs
from services.worker.runner import WorkerRunner, requeue_stale_jobs

logger = logging.getLogger("podcastark.worker")


@dataclass(frozen=True, slots=True)
class RuntimeConfig:
    idle_interval_seconds: float = 2.0
    stale_scan_interval_seconds: float = 60.0
    # 长节目（3 小时以上）在 CPU Whisper 下可能超过 1 小时；1 小时会被
    # stale 回收误判为僵尸任务，导致同一集反复重转。默认放宽到 4 小时。
    staleness_seconds: float = 14400.0
    error_backoff_seconds: float = 5.0
    collect_interval_seconds: float = 900.0
    max_retries: int = jobs.MAX_RETRIES

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "RuntimeConfig":
        source = env if env is not None else os.environ
        # 注意：@dataclass(slots=True) 下 `cls.<field>` 返回 slot 描述符而非默认值，
        # 故用实例属性读取真实默认值（否则缺省环境变量时会传入 member_descriptor）。
        defaults = cls()

        def _num(name: str, default: float) -> float:
            raw = source.get(name)
            if raw is None or raw == "":
                return default
            try:
                return float(raw)
            except ValueError as exc:
                raise ValueError(f"环境变量 {name} 必须是数字：{raw!r}") from exc

        def _int(name: str, default: int) -> int:
            raw = source.get(name)
            if raw is None or raw == "":
                return default
            try:
                return int(raw)
            except ValueError as exc:
                raise ValueError(f"环境变量 {name} 必须是整数：{raw!r}") from exc

        return cls(
            idle_interval_seconds=_num("WORKER_IDLE_INTERVAL_SEC", defaults.idle_interval_seconds),
            stale_scan_interval_seconds=_num(
                "WORKER_STALE_SCAN_INTERVAL_SEC", defaults.stale_scan_interval_seconds
            ),
            staleness_seconds=_num("WORKER_STALENESS_SEC", defaults.staleness_seconds),
            collect_interval_seconds=_num("COLLECTOR_INTERVAL_SEC", defaults.collect_interval_seconds),
            max_retries=_int("WORKER_MAX_RETRIES", defaults.max_retries),
        )


class WorkerRuntime:
    """持续运行循环；`run()` 返回即表示已收到退出请求。"""

    def __init__(
        self,
        runner: WorkerRunner,
        session_factory,
        *,
        config: Optional[RuntimeConfig] = None,
        stop_event: Optional[threading.Event] = None,
        clock: Callable[[], float] = time.monotonic,
        wait: Optional[Callable[[float], bool]] = None,
        on_iteration: Optional[Callable[[object], None]] = None,
        collector: Optional[Callable[[], object]] = None,
        logger_: Optional[logging.Logger] = None,
    ) -> None:
        self._runner = runner
        self._session_factory = session_factory
        self._config = config or RuntimeConfig()
        self._stop = stop_event if stop_event is not None else threading.Event()
        self._clock = clock
        # wait(timeout) 返回 True 表示已请求退出；默认绑定 stop_event.wait（可被打断）
        self._wait = wait if wait is not None else self._stop.wait
        self._on_iteration = on_iteration
        self._collector = collector
        self._logger = logger_ or logger
        # 启动即做一次 stale 扫描，其后按间隔节流
        self._next_stale_at = self._clock()
        # 采集：仅当注入 collector 时启用；启动即首次采集，其后按 COLLECTOR_INTERVAL_SEC 节流
        self._next_collect_at = self._clock() if collector is not None else None

    def run(self) -> None:
        while not self._stop.is_set():
            try:
                outcome = self._runner.run_once(self._session_factory)
            except Exception:  # noqa: BLE001 - 单轮异常不得使进程退出
                self._logger.exception("WorkerRunner.run_once 异常，退避后继续")
                if self._sleep(self._config.error_backoff_seconds):
                    break
                continue

            if self._on_iteration is not None:
                self._on_iteration(outcome)

            if outcome.status == "no_task":
                if self._sleep(self._config.idle_interval_seconds):
                    break

            self._maybe_collect()
            self._maybe_requeue_stale()

    def _maybe_collect(self) -> None:
        """按 `collect_interval_seconds` 节流执行采集调度（非每轮）；未注入 collector 时不做事。

        采集异常记录日志但不影响任务轮询与优雅退出。
        """
        if self._collector is None or self._next_collect_at is None:
            return
        if self._clock() < self._next_collect_at:
            return
        try:
            self._collector()
        except Exception:  # noqa: BLE001 - 采集异常不得破坏任务轮询/退出
            self._logger.exception("采集调度异常")
        self._next_collect_at = self._clock() + self._config.collect_interval_seconds

    def _maybe_requeue_stale(self) -> None:
        if self._clock() < self._next_stale_at:
            return
        try:
            result = requeue_stale_jobs(
                self._session_factory,
                older_than_seconds=self._config.staleness_seconds,
                max_retries=self._config.max_retries,
            )
            if result.reclaimed:
                self._logger.info("stale 任务回收：%d", result.reclaimed)
        except Exception:  # noqa: BLE001
            self._logger.exception("stale 任务回收异常")
        self._next_stale_at = self._clock() + self._config.stale_scan_interval_seconds

    def _sleep(self, timeout: float) -> bool:
        """等待可被退出信号打断；返回 True 表示已请求退出。"""
        return bool(self._wait(timeout))