"""Check data/advisor/grade_scale.json: valid JSON, complete fields, sensible order."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
path = ROOT / "data" / "advisor" / "grade_scale.json"

data = json.loads(path.read_text(encoding="utf-8"))   # fails here if the JSON is broken
grades = data["grades"]
errors = []

# 1. every grade has every field
for g in grades:
    for field in ("grade", "points", "min", "en", "ar"):
        if field not in g:
            errors.append(f"{g.get('grade', '?')}: missing {field}")

# 2. best grade first: min and points go down, never up
for upper, lower in zip(grades, grades[1:]):
    if lower["min"] >= upper["min"]:
        errors.append(f"{lower['grade']} min ({lower['min']}) should be below {upper['grade']} ({upper['min']})")
    if lower["points"] >= upper["points"]:
        errors.append(f"{lower['grade']} points should be below {upper['grade']}")

# 3. the last grade starts at 0, so every percentage gets a grade
if grades[-1]["min"] != 0:
    errors.append("the lowest grade must start at 0")

# 4. rounding is one of the two allowed values
if data.get("rounding") not in ("ceil", "none"):
    errors.append('rounding must be "ceil" or "none"')

if errors:
    print("FAIL")
    for e in errors:
        print("  -", e)
    sys.exit(1)
print(f"PASS: {len(grades)} grades, from {grades[0]['grade']} to {grades[-1]['grade']}")
