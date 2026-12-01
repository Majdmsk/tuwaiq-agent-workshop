"""advisor_tools.py - calculator tools for the academic advisor.

Every number comes from Python, never from the LLM.
Every result carries a "source" so the agent can cite it.
"""
import json
import math 
from datetime import date
from functools import lru_cache

import config

DATA = config.ROOT / "data" / "advisor"


@lru_cache
def grade_scale():
    """Read grade_scale.json once and keep it in memory."""
    return json.loads((DATA / "grade_scale.json").read_text(encoding="utf-8"))


def percent_to_grade(percent, rounding=None):
    """Letter grade for a course percentage.

    percent: a number from 0 to 100.
    rounding: "ceil" (round up, the usual rule) or "none" (use the percentage as is).
              None = the default written in grade_scale.json.
    Returns a dict with "ok": True and the grade, or "ok": False and an error.
    """
    scale = grade_scale()
    rounding = rounding or scale["rounding"]

    if rounding not in ("ceil", "none"):
        return {"ok": False, "error": 'rounding must be "ceil" or "none"'}
    if not isinstance(percent, (int, float)) or not 0 <= percent <= 100:
        return {"ok": False, "error": "percent must be a number between 0 and 100"}

    used = math.ceil(percent) if rounding == "ceil" else percent

    for g in scale["grades"]:          # best grade first
        if used >= g["min"]:
            return {
                "ok": True,
                "percent": percent,
                "used_percent": used,
                "rounding": rounding,
                "grade": g["grade"],
                "points": g["points"],
                "description": g["en"],
                "source": scale["source"],
            }


# ---------------------------------------------------------------- course policy
COURSES = config.ROOT / "data" / "courses"


def load_course(course_id):
    """Read data/courses/<course_id>.json, e.g. load_course("MATH101-01").
    Returns the policy as a dict, or None when there is no such course."""
    path = COURSES / f"{course_id}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))

STATUSES = ("draft", "published", "locked")
UNIVERSITY_RULES = ("attendance_limit",)


def _parse_date(text):
    """'2026-09-14' -> a date, or None when the text is not YYYY-MM-DD."""
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def validate_course_policy(policy):
    """Check a course policy before it is published.
    Returns a list of error messages; an empty list means the policy is fine."""
    errors = []

    # 1. required fields
    for field in ("course", "section", "term", "status", "grading", "attendance", "assessments"):
        if field not in policy:
            errors.append(f"missing field: {field}")
    if errors:
        return errors          # the checks below need these fields

    # 2. simple values
    if policy["status"] not in STATUSES:
        errors.append(f"status must be one of {STATUSES}")
    if policy["grading"].get("rounding") not in ("ceil", "none"):
        errors.append('rounding must be "ceil" or "none"')
    lectures = policy["attendance"].get("total_lectures")
    if not isinstance(lectures, int) or lectures <= 0:
        errors.append("total_lectures must be a positive whole number")


    # 3. the instructor may not override a university rule
    for rule in UNIVERSITY_RULES:
        if rule in policy["attendance"] or rule in policy["grading"]:
            errors.append(f"{rule} is a university rule; a course cannot change it")
    
    # 4. each assessment
    seen = set()
    for a in policy["assessments"]:
        name = a.get("id", "?")
        if name in seen:
            errors.append(f"{name}: duplicate id")
        seen.add(name)
        if not isinstance(a.get("weight"), (int, float)) or a["weight"] <= 0:
            errors.append(f"{name}: weight must be a positive number")
        if "date" in a:
            if _parse_date(a["date"]) is None:
                errors.append(f"{name}: date must be YYYY-MM-DD")
        elif "opens" in a and "due" in a:
            opens, due = _parse_date(a["opens"]), _parse_date(a["due"])
            if opens is None or due is None:
                errors.append(f"{name}: opens and due must be YYYY-MM-DD")
            elif due < opens:
                errors.append(f"{name}: due ({a['due']}) is before opens ({a['opens']})")
        else:
            errors.append(f"{name}: needs a date, or both opens and due")
    # 6. make-up rule (optional): only known assessments, threshold from 0 to 100
    makeup = policy.get("makeup")
    if makeup is not None:
        ids = {a.get("id") for a in policy["assessments"]}
        for name in makeup.get("assessments", []):
            if name not in ids:
                errors.append(f"makeup: unknown assessment {name!r}")
        limit = makeup.get("max_score_percent")
        if not isinstance(limit, (int, float)) or not 0 <= limit <= 100:
            errors.append("makeup: max_score_percent must be a number from 0 to 100")

    # 5. weights add up to 100
    total = sum(a["weight"] for a in policy["assessments"] if isinstance(a.get("weight"), (int, float)))
    if abs(total - 100) > 1e-9:
        errors.append(f"weights add up to {total}, not 100")
    return errors
# ---------------------------------------------------------------- course standing
def course_standing(course_id, scores):
    """Where a student stands in a course right now.

    scores: the marks the student already has, as a percent of each assessment,
            e.g. {"Hw1": 90, "Q1": 80, "Mid": 70}
    """
    course = load_course(course_id)
    if course is None:
        return {"ok": False, "error": f"unknown course {course_id!r}"}

    weights = {a["id"]: a["weight"] for a in course["assessments"]}

    unknown = [name for name in scores if name not in weights]
    if unknown:
        return {"ok": False, "error": f"unknown assessment(s): {unknown}; use one of {list(weights)}"}
    for name, mark in scores.items():
        if not isinstance(mark, (int, float)) or not 0 <= mark <= 100:
            return {"ok": False, "error": f"{name}: mark must be a number between 0 and 100"}

    earned = sum(weights[name] * mark / 100 for name, mark in scores.items())
    graded = sum(weights[name] for name in scores)
    remaining = 100 - graded

    return {
        "ok": True,
        "course": course_id,
        "earned": round(earned, 2),
        "graded_weight": graded,
        "remaining_weight": remaining,
        "current_percent": round(earned / graded * 100, 1) if graded else None,
        "max_possible": round(earned + remaining, 2),
        "source": f"course:{course_id}",
    }
def needed_for_grade(course_id, scores, target_grade):
    """What average a student needs on everything left to reach target_grade.

    Uses the course's own rounding rule: with "ceil", any total above the line
    below the target rounds up to it; with "none", the total must reach it.
    """
    standing = course_standing(course_id, scores)
    if not standing["ok"]:
        return standing

    minimums = {g["grade"]: g["min"] for g in grade_scale()["grades"]}
    if target_grade not in minimums:
        return {"ok": False, "error": f"unknown grade {target_grade!r}; use one of {list(minimums)}"}

    rounding = load_course(course_id)["grading"]["rounding"]
    earned = standing["earned"]
    remaining = standing["remaining_weight"]

    if rounding == "ceil":
        line = minimums[target_grade] - 1      # any total above this rounds up to the target
        compare = "more than"
        already = earned > line
    else:
        line = minimums[target_grade]          # the total must reach this
        compare = "at least"
        already = earned >= line

    result = {
        "ok": True,
        "course": course_id,
        "target_grade": target_grade,
        "rounding": rounding,
        "earned": earned,
        "remaining_weight": remaining,
        "source": f"course:{course_id}",
    }

    if already:
        return {**result, "already_reached": True, "possible": True, "needed_percent": 0}
    if remaining == 0:
        return {**result, "already_reached": False, "possible": False, "needed_percent": None}

    needed = (line - earned) / remaining * 100
    possible = needed < 100 if rounding == "ceil" else needed <= 100
    return {**result, "already_reached": False, "possible": possible,
            "needed_percent": round(needed, 1), "compare": compare}
    # ---------------------------------------------------------------- attendance
ATTENDANCE_LIMIT_PERCENT = 20   # university rule: more than 20% unexcused absences gives DN


def absence_rate(course_id, absences):
    """How close a student is to the attendance limit in a course."""
    course = load_course(course_id)
    if course is None:
        return {"ok": False, "error": f"unknown course {course_id!r}"}
    total = course["attendance"]["total_lectures"]
    if not isinstance(absences, int) or not 0 <= absences <= total:
        return {"ok": False, "error": f"absences must be a whole number from 0 to {total}"}

    allowed = math.floor(total * ATTENDANCE_LIMIT_PERCENT / 100)
    left = allowed - absences
    return {
        "ok": True,
        "course": course_id,
        "absences": absences,
        "total_lectures": total,
        "rate_percent": round(absences / total * 100, 1),
        "limit_percent": ATTENDANCE_LIMIT_PERCENT,
        "allowed_absences": allowed,
        "absences_left": max(left, 0),
        "over_limit": left < 0,
        "warning": 0 <= left <= 2,
        "source": f"course:{course_id} + university attendance rule (cite it with search_docs)",
    }


# ---------------------------------------------------------------- deadlines
def upcoming_deadlines(course_id, today=None, days=30):
    """Assessments due in the next `days` days, soonest first.
    today: "YYYY-MM-DD" (for tests), or None for the real today."""
    course = load_course(course_id)
    if course is None:
        return {"ok": False, "error": f"unknown course {course_id!r}"}
    now = _parse_date(today) if today else date.today()
    if now is None:
        return {"ok": False, "error": "today must be YYYY-MM-DD"}

    items = []
    for a in course["assessments"]:
        when = _parse_date(a.get("due") or a.get("date"))
        days_left = (when - now).days
        if 0 <= days_left <= days:
            items.append({"id": a["id"], "title": a["title"], "weight": a["weight"],
                          "date": when.isoformat(), "days_left": days_left})
    items.sort(key=lambda item: item["days_left"])
    return {"ok": True, "course": course_id, "today": now.isoformat(),
            "deadlines": items, "source": f"course:{course_id}"}

# ---------------------------------------------------------------- make-up
def makeup_eligibility(course_id, assessment_id, score):
    """Can the student request a make-up for this assessment, under the instructor's rule?"""
    course = load_course(course_id)
    if course is None:
        return {"ok": False, "error": f"unknown course {course_id!r}"}
    ids = [a["id"] for a in course["assessments"]]
    if assessment_id not in ids:
        return {"ok": False, "error": f"unknown assessment {assessment_id!r}; use one of {ids}"}
    if not isinstance(score, (int, float)) or not 0 <= score <= 100:
        return {"ok": False, "error": "score must be a number from 0 to 100"}

    rule = course.get("makeup")
    result = {"ok": True, "course": course_id, "assessment": assessment_id, "score": score,
              "source": f"course:{course_id} (instructor's make-up rule)"}
    if rule is None:
        return {**result, "eligible": False, "reason": "this course has no make-up rule"}
    if assessment_id not in rule["assessments"]:
        return {**result, "eligible": False,
                "reason": f"no make-up for {assessment_id}; only for {rule['assessments']}"}
    limit = rule["max_score_percent"]
    if score <= limit:
        return {**result, "eligible": True, "limit_percent": limit,
                "reason": f"{score}% is at or below the {limit}% limit"}
    return {**result, "eligible": False, "limit_percent": limit,
            "reason": f"{score}% is above the {limit}% limit"}

def makeup_rule(course_id, assessment_id):
    """Does this assessment allow a make-up at all? No score needed."""
    course = load_course(course_id)
    if course is None:
        return {"ok": False, "error": f"unknown course {course_id!r}"}
    ids = [a["id"] for a in course["assessments"]]
    if assessment_id not in ids:
        return {"ok": False, "error": f"unknown assessment {assessment_id!r}; use one of {ids}"}

    rule = course.get("makeup")
    result = {"ok": True, "course": course_id, "assessment": assessment_id,
              "source": f"course:{course_id} (instructor's make-up rule)"}
    if rule is None or assessment_id not in rule["assessments"]:
        allowed = rule["assessments"] if rule else []
        return {**result, "has_makeup": False, "makeup_only_for": allowed}
    return {**result, "has_makeup": True, "max_score_percent": rule["max_score_percent"]}


def makeup_check(course_id, assessment_id, score=""):
    """One make-up tool. score is the student's percent as text, or "" if not given yet."""
    rule = makeup_rule(course_id, assessment_id)
    if not rule["ok"] or not rule["has_makeup"]:
        return rule                                   # no make-up at all: no score needed
    text = str(score).strip().rstrip("%")
    if text == "":
        return {**rule, "need_score": True}           # has a make-up: now ask for the score
    try:
        value = float(text)
    except ValueError:
        return {"ok": False, "error": 'score must be a number from 0 to 100, or "" if unknown'}
    return makeup_eligibility(course_id, assessment_id, value)
    