"""Reliability check for the PawPal AI agent.

Runs the agent over a fixed set of inputs, including edge cases, and checks
each result against a plain expectation (did it create the right number of
tasks, pick the right priority, handle empty input without crashing, and so
on). Prints a per-case table and a final "X of N checks passed" line.

This targets the agent's offline rule-based path so the run is deterministic
and reproducible: no API key and no network call. The Gemini path is smarter
but non-deterministic, so it is checked by human review instead (see the
sample interactions in the README).

Run from the project root:
    python evaluate_agent.py
"""

from __future__ import annotations

from datetime import date

from pawpal_system import Owner, Pet
from pawpal_agent import PawPalAgent

# A fixed "today" so due dates in the checks never depend on the calendar.
BASE_DAY = date(2026, 8, 2)


def run_case(text: str):
    """Run one request through a fresh offline agent and return (result, conflict).

    Each case gets its own owner with two known pets (Rex and Milo) so the
    cases never leak tasks into one another. The agent's client is forced to
    None so planning always uses the rule-based parser, even if a real API key
    is present in the environment.
    """
    owner = Owner("Tester")
    owner.add_pet(Pet("Rex", "dog"))
    owner.add_pet(Pet("Milo", "cat"))
    agent = PawPalAgent(owner)
    agent.client = None  # force the deterministic offline rule-based path
    result = agent.handle(text, base_day=BASE_DAY)
    conflict = agent.next_conflict()
    return result, conflict


# Each case pairs an input with a criterion and a check function. The check
# receives (result, conflict) and returns True when the behavior is acceptable.
CASES = [
    {
        "input": "Walk Rex at 8am for 30 min, feed Rex at 8:10",
        "criterion": "Creates 2 tasks and flags the same-pet time conflict",
        "check": lambda r, c: len(r.created) == 2 and c is not None,
    },
    {
        "input": "Groom Milo at 2pm and walk Rex at 2:15pm",
        "criterion": "Creates 2 tasks and flags the cross-pet double booking",
        "check": lambda r, c: len(r.created) == 2 and c is not None,
    },
    {
        "input": "Feed Rex",
        "criterion": "No time given, so it defaults to 09:00 without crashing",
        "check": lambda r, c: len(r.created) == 1 and r.created[0].time.strftime("%H:%M") == "09:00",
    },
    {
        "input": "Give Rex medication at 8pm urgent",
        "criterion": "Urgency word raises the task to high priority",
        "check": lambda r, c: len(r.created) == 1 and r.created[0].priority == "high",
    },
    {
        "input": "",
        "criterion": "Empty input creates no tasks and returns a helpful message",
        "check": lambda r, c: len(r.created) == 0 and "couldn't find any tasks" in r.reply,
    },
    {
        "input": "Walk Rex and Milo at 8am",
        "criterion": "Ideally one 08:00 walk per pet (known limitation of the parser)",
        "check": lambda r, c: len(r.created) == 2
        and all(t.description.lower().startswith("walk") for t in r.created)
        and all(t.time.strftime("%H:%M") == "08:00" for t in r.created),
    },
]


def describe(result) -> str:
    """Summarize the tasks an agent created, for the result table's note column."""
    if not result.created:
        return "0 tasks"
    parts = []
    for t in result.created:
        pet = t.pet.name if t.pet else "?"
        parts.append(f"{t.description}/{pet}/{t.time.strftime('%H:%M')}/{t.priority}")
    return "; ".join(parts)


def main() -> None:
    """Run every case, print a result table, and report the pass rate."""
    rows = []
    passed = 0
    for case in CASES:
        try:
            result, conflict = run_case(case["input"])
            ok = bool(case["check"](result, conflict))
            note = f"conflict={conflict is not None} | {describe(result)}"
        except Exception as exc:  # a crash is itself a failed reliability check
            ok = False
            note = f"crashed: {exc}"
        passed += ok
        rows.append((case["input"], case["criterion"], ok, note))

    show = lambda s: repr(s) if s == "" else s
    width = max(len(show(r[0])) for r in rows)
    print(f"\n{'INPUT':<{width}}  RESULT  NOTE")
    print("-" * (width + 50))
    for text, criterion, ok, note in rows:
        verdict = "PASS" if ok else "FAIL"
        print(f"{show(text):<{width}}  {verdict:<6}  {note}")
        print(f"{'':<{width}}          criterion: {criterion}")

    print(f"\n{passed} of {len(CASES)} checks passed.")


if __name__ == "__main__":
    main()
