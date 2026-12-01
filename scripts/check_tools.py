import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import tools

print("Tools:", list(tools.TOOLS))

call = {"tool": "needed_for_grade",
        "args": {"course_id": "MATH101-01",
                 "scores": {"Hw1": 90, "Q1": 80, "Mid": 70},
                 "target_grade": "B+"}}
print("Valid call?", tools.validate_call(call))
print("Result:", tools.run_tool(call))