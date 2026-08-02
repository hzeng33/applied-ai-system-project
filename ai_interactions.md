# AI Interactions and Agent Reasoning Traces

This file documents the agentic workflow inside AI Pawpal and shows the agent's
intermediate reasoning on real runs. The full, timestamped trace is committed in
[pawpal_agent.log](pawpal_agent.log); the annotated excerpts below explain what
each stage was doing.

## The agent is multi step, not a single call

Handling one request is a chain of decisions, not one model call. The agent:

1. **PLAN** the request into structured task specs. It tries Google Gemini first and returns strict JSON; if Gemini is unavailable or returns nothing, it decides to fall back to a local rule based parser.
2. **ACT** by turning each spec into a real `Task`, creating any new pet it needs, after validating and clamping every field.
3. **CHECK** the resulting schedule by calling the `Scheduler` to find overlapping time windows.
4. **FIX** with a human in the loop: the agent finds open slots and proposes them, and the owner chooses when to move a task. (An earlier version moved the task automatically; the log preserves both, see the note below.)

Every one of these steps is written to the log, so the agent's reasoning can be read back after the fact instead of only flashing past in the terminal.

## Trace 1: a multi task request with a conflict

Input: "Walk Rex at 8am for 30 minutes, feed Rex at 8:10, and take Milo to the vet tomorrow at 2pm"

```
[INFO] === New request: 'Walk Rex at 8am ... vet tomorrow at 2pm' (base_day=2026-07-28) ===
[INFO] Gemini raw plan: [{'pet': 'Rex', 'description': 'Walk Rex', 'time': '08:00', 'duration': 30, 'priority': 'medium', 'frequency': 'daily', 'day_offset': 0},
                         {'pet': 'Rex', 'description': 'Feed Rex', 'time': '08:10', 'duration': 30, 'priority': 'medium', 'frequency': 'daily', 'day_offset': 0},
                         {'pet': 'Milo', 'description': 'Take Milo to the vet', 'time': '14:00', 'duration': 30, 'priority': 'high', 'frequency': 'once', 'day_offset': 1}]
[INFO] Planned 3 task(s) via Gemini.
[INFO] Created new pet 'Rex' (dog).
[INFO] Created 'Walk Rex' for Rex at 08:00 (medium, 30 min).
[INFO] Created 'Feed Rex' for Rex at 08:10 (medium, 30 min).
[INFO] Created new pet 'Milo' (cat).
[INFO] Created 'Take Milo to the vet' for Milo at 14:00 (high, 30 min).
[INFO] Resolved conflict: moved Rex's 'Feed Rex' from 08:10 to 06:00 (kept Rex's 'Walk Rex' at 08:00).
[INFO] Done. created=3 reschedules=1 remaining_conflicts=0
```

What the trace shows, stage by stage:

- **PLAN.** The `Gemini raw plan` line is the agent's structured reasoning: it read one plain English sentence and produced three typed tasks, including inferring that a vet visit is a `once` event at `high` priority and that "tomorrow" means `day_offset: 1`.
- **ACT.** It created the two pets it had never seen before and attached each task.
- **CHECK and FIX.** It detected that Rex's 08:00 walk (ending 08:30) overlapped the 08:10 feed and acted on it.

Note on design: this July run used an earlier version that resolved conflicts automatically, which is why the log reads "moved ... to 06:00." I later changed this to a human in the loop step, where the agent proposes open slots and the owner picks one (logged as "Moved Max's 'Feed Max' from 13:45 to 16:00" later in the file). The log keeps both, so it also documents how the design evolved.

## Trace 2: the decision to fall back

Input: "asdfghjkl" (nonsense) and "" (empty)

```
[INFO] === New request: 'asdfghjkl' (base_day=2026-08-02) ===
[INFO] Gemini raw plan: []
[INFO] Gemini returned no tasks; falling back to rules.
[INFO] Planned 1 task(s) via rule-based fallback.
[INFO] Created 'Asdfghjkl' for Rex at 09:00 (medium, 30 min).

[INFO] === New request: '' (base_day=2026-08-02) ===
[INFO] Gemini raw plan: []
[INFO] Gemini returned no tasks; falling back to rules.
[INFO] Planned 0 task(s) via rule-based fallback.
[INFO] Created 0 task(s).
```

This is the agent's decision chain in action. When Gemini returned an empty plan, the agent did not stop; it logged the reason and switched to the rule based parser. Empty input correctly produced zero tasks, and nonsense produced a single best guess task without crashing.

## Trace 3: a documented limitation

Input: "Walk Rex and Milo at 8am" (offline rule based mode)

```
[INFO] === New request: 'Walk Rex and Milo at 8am' (base_day=2026-08-02) ===
[INFO] Planned 2 task(s) via rule-based fallback.
[INFO] Created 'Walk' for Rex at 09:00 (medium, 30 min).
[INFO] Created 'Task' for Milo at 08:00 (medium, 30 min).
```

This trace is the honest counterexample. The rule based parser splits the request on the word "and", so "Rex and Milo" becomes two separate clauses: a walk for Rex and a stray "Task" for Milo at the wrong time. This is the one failing case in the reliability check (5 of 6), and the Gemini path handles it correctly. The trace is kept because a log that only showed the wins would not be a useful record.

## Where to read the raw log

The complete run history is in [pawpal_agent.log](pawpal_agent.log), and the reproducible reliability run that produced several of these traces is [evaluate_agent.py](evaluate_agent.py).
