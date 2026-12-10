"""The stage runner turns crashes and hangs into run-log entries."""

import time

import pytest

from vericlaim.pipeline import StageRunner
from vericlaim.schemas import AgentStatus


def test_success_is_timed():
    outcome = StageRunner().run("ok", lambda: 42)
    assert outcome.value == 42
    assert outcome.run.status == AgentStatus.OK
    assert outcome.run.attempts == 1


def test_retry_after_an_error():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("transient")
        return "done"

    outcome = StageRunner(max_attempts=2).run("flaky", flaky)
    assert outcome.value == "done"
    assert outcome.run.attempts == 2
    assert "transient" in outcome.run.errors[0]


def test_persistent_error_becomes_an_error_entry():
    def boom():
        raise ValueError("bad")

    outcome = StageRunner(max_attempts=2).run("boom", boom)
    assert outcome.value is None
    assert outcome.run.status == AgentStatus.ERROR
    assert len(outcome.run.errors) == 2


def test_timeout():
    outcome = StageRunner(timeout_s=0.05, max_attempts=1).run("slow", lambda: time.sleep(1))
    assert outcome.run.status == AgentStatus.ERROR
    assert "timed out" in outcome.run.errors[0]


def test_invalid_settings():
    with pytest.raises(ValueError):
        StageRunner(timeout_s=0)
