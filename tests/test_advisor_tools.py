"""Tests for advisor_tools.py. Run: python -m pytest tests/test_advisor_tools.py -v"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import advisor_tools
from advisor_tools import percent_to_grade


# ---------- normal grades ----------

def test_middle_of_a_range():
    assert percent_to_grade(92)["grade"] == "A"

def test_exact_lower_edge():
    assert percent_to_grade(85)["grade"] == "B+"

def test_full_mark():
    result = percent_to_grade(100)
    assert result["grade"] == "A+"
    assert result["points"] == 4.0

def test_zero_is_f():
    assert percent_to_grade(0)["grade"] == "F"


# ---------- rounding ----------

def test_ceil_rounds_up():
    assert percent_to_grade(89.4, "ceil")["grade"] == "A"

def test_ceil_rounds_up_even_a_tiny_fraction():
    assert percent_to_grade(89.01, "ceil")["grade"] == "A"

def test_none_keeps_the_percentage():
    assert percent_to_grade(89.4, "none")["grade"] == "B+"

def test_fail_line_with_ceil():
    assert percent_to_grade(59.5, "ceil")["grade"] == "D"

def test_fail_line_without_rounding():
    assert percent_to_grade(59.5, "none")["grade"] == "F"

def test_default_rounding_comes_from_the_json():
    assert percent_to_grade(89.4)["rounding"] == advisor_tools.grade_scale()["rounding"]


# ---------- bad input gives an error, never a crash ----------

def test_above_100_is_refused():
    result = percent_to_grade(150)
    assert result["ok"] is False
    assert "between 0 and 100" in result["error"]

def test_negative_is_refused():
    assert percent_to_grade(-5)["ok"] is False

def test_text_is_refused():
    assert percent_to_grade("90")["ok"] is False

def test_unknown_rounding_is_refused():
    assert percent_to_grade(90, "round")["ok"] is False

# ---------- course policy ----------
from advisor_tools import load_course


def test_sample_course_loads():
    course = load_course("MATH101-01")
    assert course["course"] == "MATH101"
    assert course["term"] == "261"
    assert len(course["assessments"]) == 7

def test_unknown_course_is_none():
    assert load_course("NOPE000-00") is None