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

# ---------- validate_course_policy ----------
import copy

from advisor_tools import validate_course_policy


def good_policy():
    """A fresh copy of the sample course, so each test can break it safely."""
    return copy.deepcopy(load_course("MATH101-01"))


def test_sample_course_is_valid():
    assert validate_course_policy(good_policy()) == []

def test_missing_field_is_reported():
    policy = good_policy()
    del policy["assessments"]
    assert validate_course_policy(policy) == ["missing field: assessments"]

def test_unknown_status_is_refused():
    policy = good_policy()
    policy["status"] = "open"
    assert any("status" in e for e in validate_course_policy(policy))

def test_unknown_rounding_in_policy_is_refused():
    policy = good_policy()
    policy["grading"]["rounding"] = "round"
    assert any("rounding" in e for e in validate_course_policy(policy))

def test_zero_lectures_is_refused():
    policy = good_policy()
    policy["attendance"]["total_lectures"] = 0
    assert any("total_lectures" in e for e in validate_course_policy(policy))

def test_instructor_cannot_change_attendance_limit():
    policy = good_policy()
    policy["attendance"]["attendance_limit"] = 30
    assert any("university rule" in e for e in validate_course_policy(policy))

def test_duplicate_id_is_refused():
    policy = good_policy()
    policy["assessments"][1]["id"] = "Hw1"            # same as the first one
    assert any("duplicate" in e for e in validate_course_policy(policy))

def test_negative_weight_is_refused():
    policy = good_policy()
    policy["assessments"][0]["weight"] = -5
    assert any("weight must be a positive" in e for e in validate_course_policy(policy))

def test_bad_date_format_is_refused():
    policy = good_policy()
    policy["assessments"][1]["date"] = "17/9/2026"    # Q1 has a single date
    assert any("date must be YYYY-MM-DD" in e for e in validate_course_policy(policy))

def test_due_before_opens_is_refused():
    policy = good_policy()
    policy["assessments"][0]["due"] = "2026-09-01"    # Hw1 opens 2026-09-07
    assert any("before opens" in e for e in validate_course_policy(policy))

def test_assessment_without_any_date_is_refused():
    policy = good_policy()
    del policy["assessments"][1]["date"]              # Q1 now has no date at all
    assert any("needs a date" in e for e in validate_course_policy(policy))

def test_weights_must_add_to_100():
    policy = good_policy()
    policy["assessments"][0]["weight"] = 10          # Hw1: 5 -> 10, so the total is 105
    assert any("add up to 105" in e for e in validate_course_policy(policy))

def test_decimal_weights_that_add_to_100_are_fine():
    policy = good_policy()
    policy["assessments"][0]["weight"] = 2.5         # Hw1: 5 -> 2.5
    policy["assessments"][2]["weight"] = 7.5         # Hw2: 5 -> 7.5, total still 100
    assert validate_course_policy(policy) == []  

# ---------- course_standing ----------
from advisor_tools import course_standing


def test_standing_example_from_class():
    r = course_standing("MATH101-01", {"Hw1": 90, "Q1": 80, "Mid": 70})
    assert r["earned"] == 26.0
    assert r["graded_weight"] == 35
    assert r["remaining_weight"] == 65
    assert r["current_percent"] == 74.3
    assert r["max_possible"] == 91.0

def test_standing_with_full_marks():
    r = course_standing("MATH101-01", {"Hw1": 100, "Q1": 100, "Mid": 100})
    assert r["current_percent"] == 100.0
    assert r["max_possible"] == 100.0

def test_standing_with_no_marks_yet():
    r = course_standing("MATH101-01", {})
    assert r["earned"] == 0
    assert r["current_percent"] is None
    assert r["remaining_weight"] == 100

def test_standing_unknown_assessment_is_refused():
    r = course_standing("MATH101-01", {"mid": 70})        # small m: not an id
    assert r["ok"] is False
    assert "unknown assessment" in r["error"]

def test_standing_mark_above_100_is_refused():
    r = course_standing("MATH101-01", {"Mid": 120})
    assert r["ok"] is False

def test_standing_unknown_course_is_refused():
    assert course_standing("NOPE000-00", {"Mid": 70})["ok"] is False

    # ---------- needed_for_grade ----------
from advisor_tools import needed_for_grade

SCORES = {"Hw1": 90, "Q1": 80, "Mid": 70}          # earned 26 of 35, 65 left


def test_needed_for_b_plus_with_ceil():
    r = needed_for_grade("MATH101-01", SCORES, "B+")
    assert r["needed_percent"] == 89.2              # (84 - 26) / 65
    assert r["compare"] == "more than"
    assert r["possible"] is True

def test_a_plus_is_impossible():
    r = needed_for_grade("MATH101-01", SCORES, "A+")
    assert r["needed_percent"] == 104.6             # (94 - 26) / 65
    assert r["possible"] is False

def test_grade_already_reached():
    everything_but_final = {"Hw1": 100, "Q1": 100, "Hw2": 100, "Mid": 100, "Q2": 100, "Proj": 100}
    r = needed_for_grade("MATH101-01", everything_but_final, "D")
    assert r["already_reached"] is True
    assert r["needed_percent"] == 0

def test_nothing_left_and_not_reached():
    all_marks = {"Hw1": 50, "Q1": 50, "Hw2": 50, "Mid": 50, "Q2": 50, "Proj": 50, "Final": 50}
    r = needed_for_grade("MATH101-01", all_marks, "A")
    assert r["possible"] is False
    assert r["needed_percent"] is None

def test_unknown_target_grade_is_refused():
    assert needed_for_grade("MATH101-01", SCORES, "Z")["ok"] is False
    # ---------- absence_rate ----------
from advisor_tools import absence_rate, upcoming_deadlines


def test_absence_well_below_limit():
    r = absence_rate("MATH101-01", 3)
    assert r["allowed_absences"] == 8          # 42 * 20% = 8.4 -> 8
    assert r["absences_left"] == 5
    assert r["over_limit"] is False
    assert r["warning"] is False

def test_absence_warning_near_limit():
    r = absence_rate("MATH101-01", 7)
    assert r["absences_left"] == 1
    assert r["warning"] is True

def test_absence_over_limit():
    r = absence_rate("MATH101-01", 9)
    assert r["over_limit"] is True
    assert r["absences_left"] == 0

def test_absence_negative_is_refused():
    assert absence_rate("MATH101-01", -1)["ok"] is False


# ---------- upcoming_deadlines ----------
def test_deadlines_soonest_first():
    r = upcoming_deadlines("MATH101-01", today="2026-10-10", days=30)
    assert [d["id"] for d in r["deadlines"]] == ["Hw2", "Mid", "Q2"]
    assert r["deadlines"][0]["days_left"] == 2     # Hw2 due 2026-10-12

def test_deadlines_past_ones_are_left_out():
    r = upcoming_deadlines("MATH101-01", today="2026-12-21")
    assert r["deadlines"] == []                    # the Final was on 2026-12-20

def test_deadlines_bad_today_is_refused():
    assert upcoming_deadlines("MATH101-01", today="10/10/2026")["ok"] is False

# ---------- makeup_eligibility ----------
from advisor_tools import makeup_eligibility


def test_makeup_allowed_at_or_below_limit():
    assert makeup_eligibility("MATH101-01", "Q1", 40)["eligible"] is True
    assert makeup_eligibility("MATH101-01", "Q1", 50)["eligible"] is True     # exactly the limit

def test_makeup_refused_above_limit():
    assert makeup_eligibility("MATH101-01", "Q1", 51)["eligible"] is False

def test_makeup_refused_for_assessment_without_makeup():
    r = makeup_eligibility("MATH101-01", "Mid", 30)
    assert r["eligible"] is False
    assert "only for" in r["reason"]

def test_makeup_unknown_assessment_is_an_error():
    assert makeup_eligibility("MATH101-01", "Q9", 30)["ok"] is False

# ---------- make-up rule in the policy ----------
def test_makeup_rule_is_valid():
    assert validate_course_policy(good_policy()) == []

def test_makeup_unknown_assessment_is_refused():
    policy = good_policy()
    policy["makeup"]["assessments"] = ["Q3"]
    assert any("unknown assessment 'Q3'" in e for e in validate_course_policy(policy))

def test_makeup_threshold_above_100_is_refused():
    policy = good_policy()
    policy["makeup"]["max_score_percent"] = 150
    assert any("max_score_percent" in e for e in validate_course_policy(policy))

def test_course_without_makeup_rule_is_fine():
    policy = good_policy()
    del policy["makeup"]
    assert validate_course_policy(policy) == []

# ---------- makeup_rule ----------
from advisor_tools import makeup_rule


def test_midterm_has_no_makeup():
    r = makeup_rule("MATH101-01", "Mid")
    assert r["has_makeup"] is False
    assert r["makeup_only_for"] == ["Q1", "Q2"]

def test_quiz_has_makeup_with_limit():
    r = makeup_rule("MATH101-01", "Q1")
    assert r["has_makeup"] is True
    assert r["max_score_percent"] == 50

# ---------- makeup_check ----------
from advisor_tools import makeup_check


def test_check_midterm_without_score():
    assert makeup_check("MATH101-01", "Mid", "")["has_makeup"] is False

def test_check_quiz_without_score_asks_for_it():
    assert makeup_check("MATH101-01", "Q1", "")["need_score"] is True

def test_check_quiz_with_score():
    assert makeup_check("MATH101-01", "Q1", "40")["eligible"] is True
    assert makeup_check("MATH101-01", "Q1", "70%")["eligible"] is False

def test_check_bad_score_text():
    assert makeup_check("MATH101-01", "Q1", "abc")["ok"] is False