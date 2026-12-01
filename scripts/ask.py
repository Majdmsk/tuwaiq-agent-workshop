"""Ask the academic advisor one question.  Usage: python scripts/ask.py "your question" """
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent

question = " ".join(sys.argv[1:]) or "What do I need on the rest of MATH101-01 to get a B+? I got 90 in Hw1, 80 in Q1 and 70 in the midterm."
result = agent.run_agent(question)

print("\nQUESTION:", question)
print("ANSWER:  ", result["answer"])
print("TOOLS:   ", result["tools_used"])
print("SOURCES: ", result["sources"])