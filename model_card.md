# Model Card: AI Pawpal

This card documents the AI agent inside AI Pawpal: what it is, how it is meant to be used, and a critical reflection on its limits, its risks, and how I built it with AI. The project overview and setup live in [README.md](README.md).

## Model details

AI Pawpal's agent turns a plain English request from a pet owner into scheduled care tasks, then checks the result for time conflicts. It runs a four stage loop: **plan** the request into structured tasks, **act** by creating the pets and tasks, **check** the schedule for overlaps, and hand any conflict to the owner to fix.

- **Planner:** Google Gemini (`gemini-flash-latest` by default) when an API key is present. It is prompted to return only JSON describing each task, at temperature 0 for steadier output.
- **Fallback:** a local parser built on regular expressions runs when no key is available or a Gemini call fails, so the app works fully offline.
- **Inputs:** free text such as "Walk Rex at 8am for 30 min and take Milo to the vet tomorrow at 2pm."
- **Outputs:** structured `Task` objects (description, time, duration, priority, frequency, due date) plus plain language messages, including a conflict prompt that offers open time slots.
- **Safety layer:** every task the planner returns is validated and clamped (durations pulled into range, unknown priorities defaulted to medium, bad items skipped) before it becomes a real task.

## Intended use

AI Pawpal is meant for a single pet owner planning care for their own animals a day or a week at a time. It is a planning aid, not veterinary advice, and it does not send reminders or notifications on its own. A missed walk or medication is still the owner's responsibility. It is not built for shared household calendars, many users at once, or long histories of past care.

## Reflection and ethics

### Limitations and biases in the system

The system has real limits, and being honest about them matters more than making it sound finished.

- **The offline parser is shallow.** It splits a request on the word "and", so "Walk Rex and Milo" reads as two separate items rather than one walk for each pet. This is the one failing case in the reliability check (5 of 6). The Gemini path handles it, which is why the agent prefers Gemini when a key is present.
- **The language model is not deterministic.** The same request can produce slightly different task names or times from one run to the next, which is why the automated evaluation targets the reproducible offline path and the Gemini path is checked by human review.
- **Conflict detection only knows about clock time.** It compares start times and durations, but it does not account for travel time between places or whether a stated duration is realistic, so a plan can be technically clear yet still tight in real life.
- **Storage is single owner and local.** Everything lives in one `data.json` file with no accounts, no authentication, and no record of past days, so it does not fit a shared household or a long care history.
- **Recurrence can double count.** Because `expand_recurring` projects a stored task across a window while `mark_complete` also spawns the next dated instance, the same activity can appear twice on one day if both paths are used together. I accepted this for a single owner planning a week at a time.

The biases are just as important. The parser and the prompt both assume English and Western clock formats, so a request in another language or a different time notation is understood poorly or not at all. The vocabulary of care leans toward common pets, walks, feeding, grooming, and vet visits, which fits a dog or cat far better than a bird, reptile, or farm animal. The defaults carry assumptions too: unset times land in daytime hours and unset priority becomes medium, so the system quietly encodes a typical Western daily routine as the norm. On the Gemini path, the model brings its own training biases, for example guessing that "breakfast" means around 8am, which will not match every household.

### Could this AI be misused, and how I prevent it

The most likely misuse is not malice but over reliance. A pet owner could treat the plan as authoritative and lean on it for something serious, like the exact timing of medication, when the app has no reminders and can produce a confidently wrong schedule from a misread request. A quieter risk is a leaked API key if the `.env` file were committed, and a plan built on a hallucinated or misparsed task that the owner never checks.

I prevent these in a few concrete ways. The agent keeps a human in the loop: it never moves a task on its own, and every conflict fix waits for the owner to pick a time. The validation and clamping layer stops malformed model output from ever becoming a nonsense task, and an unparseable item is skipped and logged rather than guessed at. The offline fallback means a network or model failure degrades into a simpler tool instead of a crash. The key stays in `.env`, which is listed in `.gitignore` and never committed. And the framing is explicit throughout: this is a planning aid, not veterinary advice, so timing that actually matters to an animal's health should be confirmed with a vet.

### What surprised me while testing reliability

The surprise was that the fragile part of the system was not the AI. I expected the language model to be the unpredictable piece and the plain Python to be solid, and the opposite was closer to the truth. The deterministic scheduler passed every unit test, while the simple rule based fallback I thought of as the safe path was the one that broke on the word "and". 

The sharper surprise came from the evaluation harness itself. A test I had labeled "offline" was quietly calling the live model, and nothing errored to tell me. It only showed up because one case returned a time the offline parser would never produce. It taught me that a test can pass, or look like it passed, while measuring the wrong thing entirely, and that checking the measurement is part of checking the system.

### My collaboration with AI

I used AI across the whole project, but in different ways for each phase. Early on it helped me brainstorm the class design and turn my UML into clean Python stubs. Later I leaned on it more for wiring the scheduler logic into the Streamlit interface, building the agent, and keeping the documentation honest. The prompts that worked best were specific and file based, like "here is my final `pawpal_system.py`, update the UML to match." The habit that mattered most was verification: rather than trusting generated code by reading it, I ran `main.py`, the test suite, and the evaluation harness, then sent follow up prompts to fix whatever the output revealed.

**A helpful suggestion.** The strongest idea I took was the greedy interval gap scan that finds open time slots. When I wanted the agent to resolve a conflict without guessing, the AI proposed collecting every task already on that day as a busy window, walking those windows in order, and returning the first gap wide enough for the task being moved. That became `find_next_available_slot` and `find_available_slots`, and it is what lets the agent offer the owner two or three real open times instead of a blind guess. The test suite confirmed a moved task always lands in a gap and never back on top of another task.

**A flawed suggestion.** While building the evaluation harness, the AI wrote code meant to force offline mode by passing an empty API key:

```python
agent = PawPalAgent(owner, api_key="")
```

It looked correct but was quietly wrong. The constructor resolves its key with `self.api_key = api_key or os.getenv("GEMINI_API_KEY")`, and because an empty string is falsy, that `or` fell through to my real key in `.env`. The "offline" test was actually calling the live model, so the run was neither offline nor reproducible. I caught it only because a case with no time given returned 08:00, a guess the live model made, instead of the fixed 09:00 default the offline parser uses. The fix was to null the client after construction (`agent.client = None`) so the rule based path always runs. It was a clear reminder that AI code can be confidently wrong in a way that reading it does not reveal, and that running it and checking the output does. An earlier, smaller example was over design: my first UML had extra `Placement` and `Schedule` helper classes the AI was happy to build, and I dropped them for plain lists because they added structure I never needed.

### Future improvements

If I kept working on this, a few changes would address the limits above directly.

- **Replace the shallow fallback.** The rule based parser splits on "and", so I would either give it real clause handling or treat Gemini as the primary path with a small cached model for offline use, so "Rex and Milo" is never misread.
- **Store dated task instances.** Moving away from on the fly recurrence expansion toward one record per day would remove the double counting risk and let the app keep a real history of past care.
- **Add reminders.** Right now the app plans and warns but never acts. A notification when a task is due would make it useful for something as serious as medication timing.
- **Teach conflict detection about the real world.** Accounting for travel time and buffers between tasks would stop a plan that is technically clear from still being impossible in practice.
- **Broaden reach.** Supporting more than one owner with accounts, a wider care vocabulary beyond dogs and cats, and input in languages other than English would reduce the biases the system carries today.
