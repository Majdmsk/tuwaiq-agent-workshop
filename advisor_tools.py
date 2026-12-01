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