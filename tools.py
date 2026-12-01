"""
tools.py - Session 1: the tool registry.

A tool is a normal Python function that the agent may ask us to run. The LLM cannot run
code; it can only write a request such as

    {"tool": "calculator", "args": {"expression": "50 * 3"}}

The registry (TOOLS) lists every tool with a description and its arguments, so we can
  1. tell the LLM which tools exist   -> describe_tools()
  2. check each request before running it -> validate_call()
  3. run it                           -> run_tool()

Tools here: search_docs (Session 3 as a tool), calculator and get_deadline. The shared
conversation loop lives in agent.py and calls the registry helpers defined here.
"""
import ast
import csv
import operator
from datetime import date, datetime

import answer
import config
import rag


# ---------------------------------------------------------------- tool 1: document search
def search_docs(query):
    """Search the documents (the index from Session 3) and return the best chunks, labelled."""
    hits = [hit for hit in rag.search(rag.get_store(), query) if hit["score"] >= config.MIN_SCORE]
    if not hits:
        return "No matching documents."
    return answer.format_sources(hits)


# ---------------------------------------------------------------- tool 2: calculator
OPERATORS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def calculator(expression):
    """Work out an arithmetic expression such as '12 * (3 + 4)'.
    We never use eval(): it would let the LLM run any Python code it likes."""

    def evaluate(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            left, right = evaluate(node.left), evaluate(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too large")
            return OPERATORS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](evaluate(node.operand))
        raise ValueError(f"'{ast.unparse(node)}' is not allowed; use numbers and + - * / ** ( )")

    result = evaluate(ast.parse(expression, mode="eval").body)
    return round(result, 6) if isinstance(result, float) else result


# ---------------------------------------------------------------- tool 3: deadline lookup
def load_deadlines():
    """Read data/deadlines.csv (config.DEADLINES_FILE): {name: row}, each row with 'date' and 'note'."""
    with open(config.DEADLINES_FILE, encoding="utf-8") as f:
        return {row["name"]: row for row in csv.DictReader(f)}


def find_deadline(name, deadlines):
    """The deadline called `name`, ignoring upper/lower case ("final exams begin" finds
    "Final exams begin"), or None if there is none."""
    for known in deadlines:
        if known.lower() == name.strip().lower():
            return known
    return None


def parse_date(text):
    """Read a date written as YYYY-MM-DD, e.g. 2026-11-26."""
    return datetime.strptime(text, "%Y-%m-%d").date()


def get_deadline(name):
    """Find a deadline by name and say how many days are left."""
    deadlines = load_deadlines()
    found = find_deadline(name, deadlines)
    if found is None:
        return f"No deadline called '{name}'."
    row = deadlines[found]
    try:
        day = parse_date(row["date"])
    except ValueError:
        return f"The date of '{found}' in deadlines.csv is not a valid YYYY-MM-DD date."
    days_left = (day - date.today()).days
    note = f" {row['note']}." if row.get("note") else ""
    return f"{row['name']}: {day:%A %d %B %Y} ({days_left} days from today).{note}"


# ---------------------------------------------------------------- the registry
TOOLS = {
    "search_docs": {
        "function": search_docs,
        "description": "Search the documents. Returns the most relevant passages, each labelled with its source.",
        "args": {"query": str},
    },
    "calculator": {
        "function": calculator,
        "description": "Work out an arithmetic expression, e.g. '12 * (3 + 4)'.",
        "args": {"expression": str},
    },
    "get_deadline": {
        "function": get_deadline,
        "description": "Look up the date of a named deadline or event, and how many days are left.",
        "args": {"name": str},
    },
}


def describe_registry(registry):
    """Describe any registry with the standard tool metadata shape."""
    lines = []
    for name, tool in registry.items():
        args = ", ".join(f"{arg}: {kind.__name__}" for arg, kind in tool["args"].items())
        lines.append(f"- {name}({args}): {tool['description']}")
    return "\n".join(lines)


def describe_tools():
    """Describe the Q&A agent's tools for its system prompt."""
    return describe_registry(TOOLS)


def validate_call(call):
    """Check a tool call from the LLM before we run it.
    Returns None when it is fine, or an error message the LLM can read and fix."""
    # 1. Is it even a dict?
    if not isinstance(call, dict):
        return "a tool call must be a JSON object"

    # 2. Does the tool exist?
    name = call.get("tool")
    if name not in TOOLS:
        return f"unknown tool {name!r}; use one of: {', '.join(TOOLS)}"

    # 3. Are the args a dict?
    args = call.get("args", {})
    if not isinstance(args, dict):
        return '"args" must be a JSON object'

    # 4. Are the right args there, no more, no less?
    expected = TOOLS[name]["args"]          # e.g. {"expression": str}
    missing = [a for a in expected if a not in args]
    extra = [a for a in args if a not in expected]
    if missing:
        return f"missing argument(s): {', '.join(missing)}"
    if extra:
        return f"unknown argument(s): {', '.join(extra)}"

    # 5. Is each arg the right type?
    for arg, kind in expected.items():
        if not isinstance(args[arg], kind):
            return f'"{arg}" must be a {kind.__name__}'

    # All good
    return None

def run_tool(call):
    """Run one (already validated) tool call. Errors inside the tool come back as text,
    so the agent can read them instead of crashing."""
    tool = TOOLS[call["tool"]]
    try:
        return str(tool["function"](**call["args"]))
    except Exception as e:
        return f"Error from {call['tool']}: {e}"

        # ---------------------------------------------------------------- academic advisor tools
import advisor_tools

COURSE_HINT = 'course_id is the course and section, e.g. "MATH101-01". '

TOOLS.update({
    "percent_to_grade": {
        "function": advisor_tools.percent_to_grade,
        "description": "Letter grade and grade points for a course percentage (0-100), using the standard scale and its usual rounding up.",
        "args": {"percent": float},
    },
    "course_standing": {
        "function": advisor_tools.course_standing,
        "description": COURSE_HINT + "Where a student stands now: points earned, current percent, weight left, best possible total. "
                       'scores maps assessment ids to the student\'s percent, e.g. {"Hw1": 90, "Mid": 70}.',
        "args": {"course_id": str, "scores": dict},
    },
    "needed_for_grade": {
        "function": advisor_tools.needed_for_grade,
        "description": COURSE_HINT + "The average a student needs on everything left to reach target_grade (e.g. \"B+\"), "
                       "using the course's own rounding rule. Says when it is impossible or already reached.",
        "args": {"course_id": str, "scores": dict, "target_grade": str},
    },
    "absence_rate": {
        "function": advisor_tools.absence_rate,
        "description": COURSE_HINT + "Absence percentage, how many absences are left before the 20% limit, and whether the student is over it.",
        "args": {"course_id": str, "absences": int},
    },
    "upcoming_deadlines": {
        "function": advisor_tools.upcoming_deadlines,
        "description": COURSE_HINT + "Homework, quizzes, exams and projects due in the next 30 days, soonest first.",
        "args": {"course_id": str},
    },

        "makeup_eligibility": {
        "function": advisor_tools.makeup_eligibility,
        "description": COURSE_HINT + "Whether a student may request a make-up for an assessment (e.g. \"Q1\") "
                       "given their score (0-100), under the instructor's make-up rule, with the reason.",
        "args": {"course_id": str, "assessment_id": str, "score": float},
    },
    "makeup_rule": {
        "function": advisor_tools.makeup_rule,
        "description": COURSE_HINT + "Whether an assessment (e.g. \"Mid\", \"Q1\") allows a make-up at all, and the score limit. "
                       "No score needed. Call this FIRST for any make-up question; ask for the score only if has_makeup is true.",
        "args": {"course_id": str, "assessment_id": str},
    },
    })
# one make-up tool with an optional score, so the agent never asks for a score it does not need
del TOOLS["makeup_eligibility"]
del TOOLS["makeup_rule"]
TOOLS["makeup_check"] = {
    "function": advisor_tools.makeup_check,
    "description": COURSE_HINT + "Use for ANY make-up question; call it right away. If the student names no course, use \"MATH101-01\". "
                   "assessment_id e.g. \"Mid\", \"Q1\". score is the student's percent as text, or \"\" if they did not give one. "
                   "If the result has need_score true, then ask the student for their score.",
    "args": {"course_id": str, "assessment_id": str, "score": str},
}
