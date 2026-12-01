"""A source counts only if search_docs returned it in the same question.
The LLM and the tools are replaced by scripted fakes. Run: python -m pytest tests/test_agent_citations.py -v"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent
import config
import llm
import tools

RULE = "01-05_Attendance_And_Withdrawal.txt#3"


@pytest.fixture
def run(monkeypatch, tmp_path):
    """run(replies) -> (result, messages the model saw). Each reply is what the 'model' says next."""
    monkeypatch.setattr(config, "LOG_FILE", tmp_path / "log.jsonl")
    monkeypatch.setattr(config, "VERBOSE", False)
    monkeypatch.setattr(tools, "run_tool", lambda action: (
        f"[{RULE}]\nMore than 20% unexcused absences gives DN." if action["tool"] == "search_docs"
        else {"ok": True, "absences": 7, "percent": 16.7, "left": 1}))

    def go(replies):
        seen = []

        def fake_chat(messages, log=None):
            seen.append([m["content"] for m in messages])
            return json.dumps(replies[len(seen) - 1])
        monkeypatch.setattr(llm, "chat_with_retries", fake_chat)
        return agent.run_agent("I missed 7 classes in MATH101-01, how many are left?"), seen
    return go


ABSENCE = {"tool": "absence_rate", "args": {"course_id": "MATH101-01", "absences": 7}}
SEARCH = {"tool": "search_docs", "args": {"query": "absence limit"}}


def test_citation_after_a_search_is_kept(run):
    result, _ = run([ABSENCE, SEARCH, {"answer": f"You have 1 absence left [{RULE}]."}])
    assert result["answer"] == f"You have 1 absence left [{RULE}]."
    assert result["sources"] == [RULE]


def test_citation_without_a_search_is_sent_back_once(run):
    result, seen = run([ABSENCE,
                        {"answer": f"You have 1 absence left [{RULE}]."},   # cited from memory
                        SEARCH,
                        {"answer": f"You have 1 absence left [{RULE}]."}])
    assert "search_docs did not return it" in seen[2][-1]   # the model was told why
    assert result["sources"] == [RULE] and result["stopped"] == "answer"


def test_a_second_unsearched_citation_is_removed_not_looped(run):
    result, _ = run([ABSENCE,
                     {"answer": f"You have 1 absence left [{RULE}]."},
                     {"answer": f"You have 1 absence left [{RULE}]."}])
    assert result["answer"] == "You have 1 absence left."
    assert result["sources"] == [] and result["steps"] == 3
    # the history the next question sees has the cleaned answer too
    assert RULE not in result["history"][-1]["content"]


def test_answer_without_citations_is_untouched(run):
    result, seen = run([ABSENCE, {"answer": "You have 1 absence left."}])
    assert result["answer"] == "You have 1 absence left." and len(seen) == 2
