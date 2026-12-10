"""Run one stage safely: timeout, bounded retries, timing, and a run-log entry.

A stage that crashes or hangs never crashes the claim: it becomes an ``error`` entry in
the run log, its facts are simply absent, and the arbiter treats them as missing.
"""

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass
from typing import Generic, TypeVar

from vericlaim.schemas import AgentRun, AgentStatus

T = TypeVar("T")


@dataclass(frozen=True)
class StageOutcome(Generic[T]):
    """The stage's value (``None`` on failure) and its run-log entry."""

    value: T | None
    run: AgentRun


class StageRunner:
    """Execute stages with a per-attempt timeout and retries on unexpected errors."""

    def __init__(self, timeout_s: float = 30.0, max_attempts: int = 2) -> None:
        if timeout_s <= 0 or max_attempts < 1:
            raise ValueError("timeout must be positive and max_attempts at least 1")
        self.timeout_s = timeout_s
        self.max_attempts = max_attempts

    def run(self, name: str, stage: Callable[[], T]) -> StageOutcome[T]:
        errors: list[str] = []
        start = time.perf_counter()
        for attempt in range(1, self.max_attempts + 1):
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"stage-{name}")
            future = pool.submit(stage)
            try:
                value = future.result(timeout=self.timeout_s)
            except FutureTimeout:
                errors.append(f"attempt {attempt}: timed out after {self.timeout_s:g}s")
            except Exception as error:
                errors.append(f"attempt {attempt}: {type(error).__name__}: {error}")
            else:
                pool.shutdown(wait=False)
                return StageOutcome(value, self._run(name, AgentStatus.OK, start, attempt, errors))
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
        return StageOutcome(
            None, self._run(name, AgentStatus.ERROR, start, self.max_attempts, errors)
        )

    @staticmethod
    def _run(
        name: str, status: AgentStatus, start: float, attempts: int, errors: list[str]
    ) -> AgentRun:
        return AgentRun(
            agent=name,
            status=status,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            attempts=attempts,
            errors=tuple(errors),
        )
