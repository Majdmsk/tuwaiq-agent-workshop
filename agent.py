import json
import re
import time
from datetime import datetime

import answer
import config
import llm
import rag
import tools

# TODO 1-3: add these rules to the prompt below.
# 1. Call search_docs before answering a document question.
# 2. Cite sources like [01-05_Attendance_And_Withdrawal.txt#3].
# 3. Answer "{i_dont_know}" when the tools cannot help.
SYSTEM_PROMPT = """You are an academic advisor for KFUPM students. Use the tools to answer.

Rules:
1. For any university rule, call search_docs first and cite every rule like [01-05_Attendance_And_Withdrawal.txt#3].
2. For any number (a grade, a needed mark, absences left, days left), call a calculator tool. Never compute it yourself.
3. The available course is "MATH101-01". Its assessment ids are exactly: Hw1, Q1, Hw2, Mid, Q2, Proj, Final.
4. Answer in short sentences: first the student's numbers, then the rule that applies, then what to do next.
5. Answer "{i_dont_know}" when the documents and tools cannot help.
6. For withdrawal or dismissal, end with: "Confirm with your academic advisor."
7. Reply in the language the student used.
8. If the student does not name a course, use "MATH101-01". For any make-up question, call makeup_check right away (the score is optional); ask for the score only if the result has need_score true.

{tools}

Reply with ONE JSON object and nothing else:
- tool call: {"tool": "<tool name>", "args": {...}}
- answer:    {"answer": "<your answer>"}
"""


def system_prompt(student_scores=None):
    # .replace() is safer than .format(): the prompt is full of { } brackets
    prompt = SYSTEM_PROMPT.replace("{tools}", tools.describe_tools()).replace("{i_dont_know}", answer.I_DONT_KNOW)
    if student_scores:
        # Saved scores come from the database, not from old chat messages, so a long chat cannot mix them up.
        prompt += ("\nThe signed-in student's saved scores (percent), by course and assessment id: "
                   + json.dumps(student_scores, ensure_ascii=False)
                   + "\nUse them in tool calls when the student asks about their own standing. "
                     "If the student gives a different score in this question, use the new one.\n")
    return prompt


def parse_reply(text):
    """Read one JSON object from the model's reply."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ValueError("your reply has no JSON object")
    data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("your JSON must be an object")
    # TODO 4: also require an "answer" or a "tool" key.
    if "answer" not in data and "tool" not in data:
        raise ValueError('your JSON needs an "answer" key or a "tool" key')
    return data


def log_event(event, **details):
    """Print a short line and keep a log file."""
    if config.VERBOSE:
        print(f"  [{event}] " + " | ".join(f"{key}={str(value)[:150]}" for key, value in details.items()))
    config.LOG_FILE.parent.mkdir(exist_ok=True)
    record = {"time": datetime.now().isoformat(timespec="seconds"), "event": event, **details}
    # TODO 5: append json.dumps(record) as one line to config.LOG_FILE.
    with open(config.LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def run_conversation(question, *, system_prompt, history, max_steps, chat, parse_reply,
                     validate_call, run_tool, log_event, should_stop=None,
                     answer_guard=None, on_tool=None, trim_messages=None,
                     pinned_messages=1, unfinished_answer=None, history_for_result=None):
    """Run the shared JSON/tool-call loop with policy supplied by each caller."""
    started = time.monotonic()
    messages = [{"role": "system", "content": system_prompt}]
    messages += history
    messages.append({"role": "user", "content": question})

    result = {"question": question, "answer": None, "sources": [], "steps": 0,
              "tools_used": [], "stopped": None, "seconds": 0, "history": []}

    for step in range(1, max_steps + 1):
        stopped = should_stop(started, result) if should_stop else None
        if stopped:
            result["stopped"] = stopped
            break
        result["steps"] = step
        try:
            reply = chat(messages, log=lambda message: log_event("retry", message=message))
        except Exception as error:
            log_event("llm_error", step=step, error=str(error))
            result["stopped"] = "llm_error"
            break
        messages.append({"role": "assistant", "content": reply})

        try:
            action = parse_reply(reply)
        except ValueError as error:
            log_event("bad_json", step=step, reply=reply, error=str(error))
            messages.append({"role": "user", "content": f"Error: {error}. Reply with ONE JSON object."})
            continue

        if "answer" in action:
            retry_message = answer_guard(action, result, step) if answer_guard else None
            if retry_message:
                if result["stopped"] is not None:
                    break
                messages.append({"role": "user", "content": retry_message})
                continue
            if result["stopped"] is not None:
                break
            result["answer"] = str(action["answer"])
            result["stopped"] = "answer"
            break

        error = validate_call(action)
        if error:
            log_event("bad_tool_call", step=step, call=action, error=error)
            messages.append({"role": "user", "content": f"Error: {error}"})
            continue

        output = run_tool(action)
        result["tools_used"].append(action["tool"])
        if on_tool:
            on_tool(action, output, step, result)
        log_event("tool", step=step, call=action, result=output)
        messages.append({"role": "user", "content": f"Tool result: {output}"})
        if trim_messages:
            messages = trim_messages(messages, pinned_messages)

    if result["stopped"] is None:
        result["stopped"] = "max_steps"
    if result["answer"] is None:
        result["answer"] = (unfinished_answer(result["stopped"]) if unfinished_answer
                            else f"Stopped before finishing ({result['stopped']}).")
    result["seconds"] = round(time.monotonic() - started, 1)
    retained_history = history if history_for_result is None else history_for_result
    result["history"] = retained_history + [
        {"role": "user", "content": question},
        {"role": "assistant", "content": json.dumps({"answer": result["answer"]}, ensure_ascii=False)},
    ]
    log_event("finish", stopped=result["stopped"], steps=result["steps"],
              tools=result["tools_used"], seconds=result["seconds"], answer=result["answer"])
    return result


CITATION = re.compile(r"\[([^\[\]]+?#\d+)\]")  # a chunk id in square brackets, e.g. [01-05_...txt#3]


def run_agent(question, history=None, student_scores=None):
    """Answer one question with the tools. Pass result["history"] to ask a follow-up.
    student_scores: {course_id: {assessment_id: percent}} saved for a signed-in student, or None."""
    recent_history = (history or [])[-2 * config.MAX_HISTORY_TURNS:]

        # TODO 6: return "timeout" when the configured task limit has elapsed.
    def should_stop(started, result):
        if time.monotonic() - started > config.AGENT_TIMEOUT_SECONDS:
            return "timeout"
        return None

        # TODO 7: run the validated tool and return its output to the shared loop.
    def execute_tool(action):
        return tools.run_tool(action)

    # A source counts only if search_docs showed it in THIS question. Citing an id from memory, or
    # from an old answer in the history, is the "citation without searching" mistake.
    seen_ids = set()
    retried = False

    def remember_sources(action, output, step, result):
        if action["tool"] == "search_docs":
            seen_ids.update(CITATION.findall(str(output)))

    def answer_guard(action, result, step):
        nonlocal retried
        unseen = [cid for cid in CITATION.findall(str(action["answer"])) if cid not in seen_ids]
        if not unseen or retried:
            return None
        retried = True  # ask once; a second miss is cleaned below instead of looping
        log_event("unsearched_citation", step=step, cited=unseen)
        return (f"Error: you cited {unseen} but search_docs did not return it in this question. "
                "Call search_docs for the rule and cite only ids it returns, or answer without that citation.")

    result = run_conversation(
        question,
        system_prompt=system_prompt(student_scores),
        history=recent_history,
        max_steps=config.MAX_STEPS,
        chat=lambda messages, log: llm.chat_with_retries(messages, log=log),
        parse_reply=parse_reply,
        validate_call=tools.validate_call,
        run_tool=execute_tool,
        log_event=log_event,
        should_stop=should_stop,
        answer_guard=answer_guard,
        on_tool=remember_sources,
        history_for_result=history or [],
        unfinished_answer=lambda stopped: (
            f"Sorry, I could not finish this question (stopped: {stopped})."
        ),
    )
    # Remove any citation that still did not come from a search, so the student never sees an unchecked source.
    result["answer"] = CITATION.sub(lambda m: m[0] if m[1] in seen_ids else "", result["answer"]).strip()
    result["answer"] = re.sub(r"[ \t]+([.,،؛:])", r"\1", re.sub(r"[ \t]{2,}", " ", result["answer"]))
    result["history"][-1]["content"] = json.dumps({"answer": result["answer"]}, ensure_ascii=False)
    result["sources"] = answer.cited_sources(result["answer"], seen_ids)
    return result
