# 🐾 AI Pawpal

A smart pet care planning assistant. You describe what your pets need in plain English, and AI Pawpal turns that into a real daily schedule, watches for time clashes, and asks you how to fix them before it changes anything.

## The original project

This project began as **PawPal+**, a Streamlit app for planning pet care. Its original goal was to help a busy pet owner stay consistent with care by tracking tasks (walks, feeding, medication, grooming, and so on) for every pet, then producing a clear daily plan that respected time and priority. That version already had a clean object model of `Owner`, `Pet`, and `Task`, a `Scheduler` that could sort, filter, expand recurring tasks, and flag conflicts, plus a test suite covering the core scheduling behavior.

AI Pawpal is the final evolution of that project. It keeps everything PawPal+ could do and adds an AI agent on top that reads plain English, plans the work, and resolves scheduling conflicts with the owner in the loop.

## Title and summary

**AI Pawpal** is a pet care scheduler with two ways to work:

* **Manual planner.** Add an owner, pets, and tasks through simple forms. Order the day by time or by priority, filter by pet or status, and see conflicts called out in plain language.
* **AI agent.** Type a request like "Walk Rex at 8am for 30 min and take Milo to the vet tomorrow at 2pm," and the agent creates the tasks for you, then checks the result for overlaps.

It matters because pet care is easy to plan badly. Two dogs need walks at the same time, a vet visit collides with grooming, and a busy owner does not notice until the day falls apart. AI Pawpal catches those problems up front and, just as importantly, never silently rearranges your day. When it finds a clash it explains it and lets you decide.

## Architecture overview

The system diagram lives at [diagrams/system_architecture.mmd](diagrams/system_architecture.mmd) and the class model at [diagrams/uml_final.png](diagrams/uml_final.png). Here is how the pieces fit together.

Input arrives two ways: a plain English message to the agent, or the Streamlit forms in the manual planner. From there the flow splits into four layers.

1. **The agent (agentic workflow).** The agent runs a four stage loop. It **plans** by turning the request into structured task specs, it **acts** by creating the pets and tasks, it **checks** the schedule for overlaps, and it surfaces any conflict for the owner to fix. For planning it uses Google Gemini when an API key is present, and it falls back to a local parser built on regular expressions when no key is available, so the app still works fully offline.

2. **The scheduler and data model.** Underneath the agent sits the same core that powered PawPal+. `Owner` holds `Pet` objects, each `Pet` holds its `Task` objects, and a `Scheduler` plans over one owner's whole task set. The scheduler is where the real logic lives: sorting by time or priority, filtering, expanding recurring tasks across a date window, finding conflicts, and finding open slots to move a task into.

3. **Persistence.** Everything is written to `data.json`, so pets and tasks survive a restart. The loader accepts both the current multi owner format and the older single owner format, so older save files keep working.

4. **Output and review.** The plan renders as a Streamlit table or a CLI table, and every action the agent takes is written to `pawpal_agent.log`. A human reviews the plan, approves any moves, and ticks tasks as done. The pytest suite validates both the scheduler and the agent.

The key design point in the diagram is the loop between **check** and the owner. The agent detects a conflict, proposes a few open time slots, and waits. The owner picks one, and only then does the task move. The AI never changes your schedule on its own.

## Setup instructions

You need Python 3.10 or newer.

1. **Create and activate a virtual environment.**

   ```bash
   python -m venv .venv
   .venv\Scripts\activate        # Windows
   # source .venv/bin/activate    # macOS or Linux
   ```

2. **Install the dependencies.**

   ```bash
   pip install -r requirements.txt
   ```

3. **(Optional) Add a Gemini API key for smarter language understanding.** Create a file named `.env` in the project root:

   ```
   GEMINI_API_KEY=your_key_here
   # GEMINI_MODEL=gemini-flash-latest   # optional, this is the default
   ```

   If you skip this step the agent runs in offline mode using its built in parser. Everything still works; the language understanding is just simpler.

4. **Run the app.**

   ```bash
   streamlit run app.py
   ```

   The browser opens with two tabs: **PawPal** (the manual planner) and **AI Agent** (the chat assistant).

5. **(Optional) Run the headless demo.** This exercises every scheduler feature with a sample owner and two pets, no browser needed:

   ```bash
   python main.py
   ```

6. **(Optional) Run the tests.**

   ```bash
   python -m pytest
   ```

## Sample interactions

These examples use the AI Agent tab. Assume today is 2026-08-02.

### Example 1: a request with a hidden conflict

**You type:**

> Walk Rex at 8am for 30 min, feed Rex at 8:10, and take Milo to the vet tomorrow at 2pm.

**AI Pawpal replies:**

```
Done! I added these tasks:
- **Morning walk** for Rex at 08:00 (medium priority)
- **Feed** for Rex at 08:10 (medium priority)
- **Vet visit** for Milo at 14:00 on 2026-08-03 (medium priority)

⚠️ I spotted a time conflict. See the options below to tell me how to fix it.
```

The agent then shows a conflict card:

```
⚠️ Time conflict. Rex's Feed (08:10) overlaps Rex's Morning walk (08:00).
I'll keep Morning walk where it is. When should I move Feed to?

Choose a new time:   [ 09:30 ]   [ 10:00 ]   [ 10:30 ]   [ Custom time… ]
```

Rex cannot be walked and fed in the same window, so the agent flags it and offers open slots instead of guessing.

### Example 2: you resolve the conflict

**You click:** `09:30`, then **Move it to this time.**

**AI Pawpal replies:**

```
✅ Moved Rex's 'Feed' from 08:10 to 09:30.
```

The move is saved to `data.json` and logged, and the schedule is now clear.

### Example 3: a clean multi pet plan

**You type:**

> Feed Mochi breakfast at 7am and give Mochi a 15 minute grooming at 9am, high priority.

**AI Pawpal replies:**

```
Done! I added these tasks:
- **Feed breakfast** for Mochi at 07:00 (high priority)
- **Grooming** for Mochi at 09:00 (high priority)
```

No warning appears because the two tasks do not overlap. In the manual planner the same tasks show up under a green banner: "✅ No scheduling conflicts, this plan is clear to go."

## Design decisions

**Keep the proven core, add intelligence on top.** The `Owner`, `Pet`, `Task`, and `Scheduler` classes from PawPal+ were already tested and working, so the agent was built to call them rather than replace them. The agent creates real `Task` objects and asks the same `Scheduler` about conflicts and open slots. This kept the new code small and meant the existing tests still guarded the foundation.

**Human in the loop, not full automation.** The earliest design had the agent auto move the lower priority task whenever it found a clash. That felt wrong: it is the owner's day, and a good move for one person is a bad move for another. The final design has the agent detect the conflict, propose a few open slots, and wait for the owner to choose. The trade off is one extra click, and it is worth it for trust.

**A real fallback, not a hard dependency on the cloud.** Language understanding uses Gemini when a key is available, but the agent also ships with a local parser that reads times, durations, priorities, and recurrence out of the text. If the API key is missing or a call fails, the app quietly switches to the fallback and keeps working. The trade off is that the offline parser is simpler and can misread unusual phrasing, but the app is never fully broken by a network problem.

**Fail safe parsing.** Both the LLM and the fallback can produce messy output, so every task spec is validated and clamped before it becomes a `Task`. Bad durations are pulled back into a sane range, unknown priorities default to medium, and an unparseable item is skipped and logged rather than crashing the run.

**Persist everything, simply.** State is a single `data.json` file rewritten on every change. It is not a database, which means no concurrent multi user support, but for a single owner planning their pets it is easy to reason about, easy to inspect, and durable across restarts.

## Reliability and evaluation

AI Pawpal proves it works in three ways: a deterministic unit test suite, a reproducible reliability check on the agent, and full logging with safe fallbacks.

### Automated unit tests

The suite in [tests/test_pawpal.py](tests/test_pawpal.py) has 18 tests and they all pass:

```
collected 18 items
tests\test_pawpal.py ..................            [100%]
18 passed in 0.03s
```

They cover sorting by date then time, filtering by pet and by completion status, recurrence (a daily task spawns tomorrow's copy, a weekly task advances seven days, a once task never repeats), and conflict detection that tells a same pet clash apart from an owner double booking. Marking a task complete twice is a no op, which the tests pin down so a recurring task never duplicates itself.

### Agent reliability check

The scheduler is deterministic, but the agent's language planning is not, so it gets its own evaluation. [evaluate_agent.py](evaluate_agent.py) runs the agent over a fixed set of inputs, including edge cases, and checks each result against a plain criterion. It forces the offline rule based parser (no API key, no network) so the run is reproducible and gives the same score every time:

```
python evaluate_agent.py
```

Latest results (offline rule based mode):

| Test input | Evaluation criteria | Result |
| --- | --- | --- |
| "Walk Rex at 8am for 30 min, feed Rex at 8:10" | Creates 2 tasks and flags the same pet conflict | Pass |
| "Groom Milo at 2pm and walk Rex at 2:15pm" | Creates 2 tasks and flags the cross pet double booking | Pass |
| "Feed Rex" (no time given) | Defaults to 09:00 and does not crash | Pass |
| "Give Rex medication at 8pm urgent" | Urgency word raises priority to high | Pass |
| "" (empty input) | Creates no tasks and returns a helpful message | Pass |
| "Walk Rex and Milo at 8am" | One 08:00 walk per pet | Fail: the parser splits on the word "and", so Milo becomes a blank task |

**Summary: 5 of 6 offline checks passed.** The one failure is a known limit of the rule based fallback: it splits a request on the word "and", so "Rex and Milo" reads as two separate items instead of one walk for each pet. The Gemini path handles this correctly, which is why the agent prefers it when a key is present. All 18 unit tests pass alongside these checks, and every agent action is recorded to `pawpal_agent.log`.

### Logging and error handling

Every plan, task, pet, and reschedule the agent performs is written to `pawpal_agent.log` with a timestamp, so a failed or surprising run can be read back after the fact. The agent is built to degrade instead of crash: if the Gemini call fails it falls back to the rule based parser and logs why, an unparseable task spec is skipped and logged rather than stopping the run, and out of range values (a negative duration, an unknown priority) are clamped to safe defaults before a task is ever created.

### What I learned

Small, boring safety code around an AI model matters more than the prompt. Clamping values, defaulting unknown fields, skipping bad items, and testing the seams around the model rather than the model itself is what turned an unpredictable stage into a dependable one. The evaluation even caught a bug in my own test harness: passing an empty API key silently fell back to the live model, so an "offline" test was quietly online. Measuring the system honestly meant first making sure the measurement itself was honest.

## Reflection

Building AI Pawpal taught me that the interesting problem in an AI feature is usually not the AI. Getting a model to read "walk Rex at 8am" and produce a task was the quick part. The real work was everything around it: deciding when the AI is allowed to act on its own, what happens when it is wrong, and how the person stays in control. The best version of this app is the one that asks before it changes your day.

A fuller responsible AI reflection, including how I collaborated with AI, one helpful and one flawed AI suggestion, and the system's limitations, is in [model_card.md](model_card.md).
