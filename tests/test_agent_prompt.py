"""Checks on the advisor's system prompt. Run: python -m pytest tests/test_agent_prompt.py -v"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent
import tools


def test_every_tool_the_prompt_names_exists():
    # A prompt that names a deleted tool makes the model waste a step on a call that is always refused.
    named = set(re.findall(r"call ([a-z]+_[a-z_]+)", agent.SYSTEM_PROMPT))  # tool names have an underscore
    assert named, "expected the prompt to name some tools"
    assert named <= set(tools.TOOLS), f"prompt names unknown tools: {named - set(tools.TOOLS)}"


def test_saved_scores_are_added_to_the_prompt():
    prompt = agent.system_prompt({"MATH101-01": {"Mid": 70.0}})
    assert '"MATH101-01": {"Mid": 70.0}' in prompt
    assert "saved scores" not in agent.system_prompt()  # nothing added for a guest
