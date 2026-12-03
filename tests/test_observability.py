"""Events never carry content; metrics record without an SDK; telemetry is off by default."""

import logging

import pytest

from tests.test_agent import DATA_DIR, ENG, FakeRepository, ScriptedLLM, embed, tool_call
from vantage_point.agent import run
from vantage_point.appconfig import AppConfig
from vantage_point.contracts import Query
from vantage_point.observability import logs, telemetry
from vantage_point.observability.logs import event

QUESTION = "What caused the checkout 5xx errors? secret-marker-in-question"


def test_event_is_logfmt_and_refuses_content_fields(caplog):
    logger = logs.configure_logging("INFO")
    with caplog.at_level(logging.INFO, logger=logs.LOGGER_NAME):
        event(logger, "info", "ask", persona="engineer", latency_ms=12, note="two words")
    assert 'event=ask persona=engineer latency_ms=12 note="two words"' in caplog.text
    with pytest.raises(ValueError, match="user content"):
        event(logger, "info", "ask", question="never")


def test_a_run_emits_one_event_without_question_or_answer_text(caplog):
    llm = ScriptedLLM(
        tool_call(("retrieve_evidence", {"query": "checkout 5xx"})),
        tool_call(
            (
                "submit_answer",
                {
                    "text": "A ledger-service timeout regression; 412 orders failed. answer-marker",
                    "citations": ["INC-0001:root-cause", "INC-0001:impact"],
                },
            )
        ),
    )
    config = AppConfig(
        _env_file=None, database_url="postgresql://vp:vp@localhost/vp", data_dir=DATA_DIR
    )
    with caplog.at_level(logging.INFO, logger=logs.LOGGER_NAME):
        result = run(
            Query(user_id="u_eng", question=QUESTION),
            ENG,
            config,
            repository=FakeRepository(),
            llm=llm,
            embed_fn=embed,
        )
    lines = [
        r.getMessage()
        for r in caplog.records
        if r.name == logs.LOGGER_NAME and "event=ask" in r.getMessage()
    ]
    assert len(lines) == 1
    line = lines[0]
    assert "persona=engineer" in line and "status=answered" in line and "citations=2" in line
    assert (
        "provider=ScriptedLLM" in line and "tool_calls=2" in line and "docs_cited=INC-0001" in line
    )
    assert "secret-marker" not in line and "answer-marker" not in line and "412" not in line
    assert result.answer.status == "answered"


def test_telemetry_switch_reads_the_environment():
    assert telemetry.switched_on({}) is False
    assert telemetry.switched_on({"OTEL_ENABLED": "false"}) is False
    assert telemetry.switched_on({"OTEL_ENABLED": "true"}) is True
    assert telemetry.switched_on({"OTEL_ENABLED": "1"}) is True
