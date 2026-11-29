"""pytest plugin that records model exchanges and verdicts to a JSON Lines file.

Usage:
    python -m pytest tests/llm -p scripts.record_plugin --record-to runs/run1.jsonl

Every test produces one line with its fixture data, the full model answers and an
outcome: ``ok`` (evaluator accepted the answer), ``flagged`` (evaluator rejected it)
or ``error`` (the test could not be evaluated, for example a timeout).
"""

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

from models.chat import ChatRequest, ChatResponse
from services.ollama_service import OllamaService

_exchanges: list[dict[str, Any]] = []


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--record-to", help="JSON Lines file for recorded model answers")


def pytest_configure(config: pytest.Config) -> None:
    target = config.getoption("--record-to")
    if not target:
        return
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    Path(target).write_text("", encoding="utf-8")
    original = OllamaService._blocking_chat

    def recording_chat(self: OllamaService, payload: ChatRequest) -> ChatResponse:
        response = original(self, payload)
        _exchanges.append(
            {
                "messages": [message.content for message in payload.messages],
                "response": response.message.content,
            }
        )
        return response

    OllamaService._blocking_chat = recording_chat  # type: ignore[method-assign]


def pytest_runtest_setup() -> None:
    _exchanges.clear()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Generator:
    outcome = yield
    report = outcome.get_result()
    target = item.config.getoption("--record-to")
    failed_before_call = report.when == "setup" and report.failed
    if not target or not (report.when == "call" or failed_before_call):
        return

    if report.passed:
        result = "ok"
    elif call.excinfo is not None and call.excinfo.errisinstance(AssertionError):
        result = "flagged"
    else:
        result = "error"

    callspec = getattr(item, "callspec", None)
    record = {
        "nodeid": item.nodeid,
        "outcome": result,
        "params": dict(callspec.params) if callspec else {},
        "exchanges": list(_exchanges),
    }
    with open(target, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
