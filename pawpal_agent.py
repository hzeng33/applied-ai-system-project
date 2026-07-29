"""PawPal AI agent.

Turns a pet owner's plain-English request into scheduled tasks, then checks the
resulting schedule for time conflicts and reschedules tasks to resolve them.

The agent runs a four-stage loop:
    1. PLAN  - understand the request and produce a structured list of tasks.
               Uses Google Gemini when an API key is available, and falls back
               to a local rule-based parser otherwise.
    2. ACT   - create the pets/tasks on the Owner.
    3. CHECK - look for overlapping tasks with the Scheduler.
    4. FIX   - move the lower-priority task in each clash to the next free slot,
               then check again (repeats until clear or a safety cap is hit).

Everything the agent does is written to pawpal_agent.log.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, time, timedelta

from dotenv import load_dotenv

from pawpal_system import Owner, Pet, Scheduler, Task, _priority_rank, _minutes_to_time

load_dotenv()

DEFAULT_MODEL = "gemini-flash-latest"

logger = logging.getLogger("pawpal_agent")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    _handler = logging.FileHandler("pawpal_agent.log", encoding="utf-8")
    _handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    )
    logger.addHandler(_handler)


def parse_time_text(text: str) -> time | None:
    """Read a clock time out of free text and return it as a datetime.time.

    Understands forms like "8:00", "08:30", "8am", "2 pm", and "7:30pm".
    Returns None when no time can be found.
    """
    match = re.search(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", text, re.IGNORECASE)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        meridiem = (match.group(3) or "").lower()
    else:
        match = re.search(r"\b(\d{1,2})\s*(am|pm)\b", text, re.IGNORECASE)
        if not match:
            return None
        hour, minute, meridiem = int(match.group(1)), 0, match.group(2).lower()

    if meridiem == "pm" and hour != 12:
        hour += 12
    elif meridiem == "am" and hour == 12:
        hour = 0

    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return time(hour, minute)
    return None


@dataclass
class AgentResult:
    """What the agent says back after handling one chat message.

    Attributes:
        reply: the assistant's chat reply describing what it created.
        created: the Task objects the agent added.
        used_llm: True if Gemini produced the plan, False if the fallback did.
    """

    reply: str
    created: list[Task] = field(default_factory=list)
    used_llm: bool = False


@dataclass
class PendingConflict:
    """A time clash the agent found and needs the owner to resolve.

    The agent proposes moving ``mover`` (the lower-priority task) and offers
    ``options`` free start times for the owner to pick; ``keeper`` stays put.
    """

    mover: Task
    keeper: Task
    options: list[time] = field(default_factory=list)

    def question(self) -> str:
        """Return the chat message that asks the owner which slot to use."""
        mover_pet = self.mover.pet.name if self.mover.pet else "?"
        keeper_pet = self.keeper.pet.name if self.keeper.pet else "?"
        return (
            f"⚠️ **Time conflict.** {mover_pet}'s **{self.mover.description}** "
            f"({self.mover.time.strftime('%H:%M')}) overlaps {keeper_pet}'s "
            f"**{self.keeper.description}** ({self.keeper.time.strftime('%H:%M')}).\n\n"
            f"I'll keep **{self.keeper.description}** where it is — "
            f"when should I move **{self.mover.description}** to?"
        )


class PawPalAgent:
    """Plans, creates, and de-conflicts pet-care tasks for one Owner."""

    def __init__(
        self,
        owner: Owner,
        model: str | None = None,
        api_key: str | None = None,
    ):
        self.owner = owner
        self.scheduler = Scheduler(owner)
        self.model = model or os.getenv("GEMINI_MODEL", DEFAULT_MODEL)
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.client = self._build_client()

    def _build_client(self):
        """Create a Gemini client, or return None so the agent uses the fallback."""
        if not self.api_key:
            logger.info("No GEMINI_API_KEY found; agent will use the rule-based fallback.")
            return None
        try:
            from google import genai

            return genai.Client(api_key=self.api_key)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not start Gemini client (%s); using fallback.", exc)
            return None

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def handle(self, request: str, base_day: date | None = None) -> AgentResult:
        """Plan the request and create the tasks, then report back in chat.

        The agent does not auto-resolve conflicts here; it only creates tasks
        and tells the owner what it did. Conflicts are surfaced separately via
        ``next_conflict`` so the owner decides how to fix them.
        """
        base_day = base_day or date.today()
        logger.info("=== New request: %r (base_day=%s) ===", request, base_day)

        specs, used_llm = self._plan(request, base_day)
        source = "Gemini" if used_llm else "rule-based fallback"
        logger.info("Planned %d task(s) via %s.", len(specs), source)

        created = self._act(specs, base_day)
        reply = self._build_reply(created)
        logger.info("Created %d task(s).", len(created))

        return AgentResult(reply=reply, created=created, used_llm=used_llm)

    def _build_reply(self, created: list[Task]) -> str:
        """Compose the assistant's chat reply listing the tasks it created."""
        if not created:
            return (
                "I couldn't find any tasks to create in that message. Try naming a "
                "task, a pet, and a time — e.g. 'Walk Rex at 8am for 30 min.'"
            )

        lines = ["Done! I added these tasks:"]
        for task in created:
            pet_name = task.pet.name if task.pet else "?"
            when = task.time.strftime("%H:%M")
            day_note = "" if task.due_date == date.today() else f" on {task.due_date.isoformat()}"
            lines.append(
                f"- **{task.description}** for {pet_name} at {when}{day_note} "
                f"({task.priority} priority)"
            )
        if self._first_overlap() is not None:
            lines.append(
                "\n⚠️ I spotted a time conflict. See the options below to tell me how to fix it."
            )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # 1. PLAN
    # ------------------------------------------------------------------
    def _plan(self, request: str, base_day: date) -> tuple[list[dict], bool]:
        """Turn the request into a list of task-spec dicts.

        Tries Gemini first and returns (specs, True); on any failure it returns
        the rule-based parser's result as (specs, False).
        """
        if self.client is not None:
            try:
                specs = self._plan_with_llm(request, base_day)
                if specs:
                    return specs, True
                logger.info("Gemini returned no tasks; falling back to rules.")
            except Exception as exc:  # noqa: BLE001
                logger.warning("Gemini planning failed (%s); falling back to rules.", exc)
        return self._plan_with_rules(request, base_day), False

    def _plan_with_llm(self, request: str, base_day: date) -> list[dict]:
        """Ask Gemini to convert the request into structured task specs."""
        from google.genai import types

        known_pets = ", ".join(p.name for p in self.owner.pets) or "(none yet)"
        system_instruction = (
            "You are PawPal, a scheduling assistant for a pet owner. Convert the "
            "owner's request into JSON describing the pet-care tasks to create.\n"
            "Return ONLY a JSON object of this exact shape:\n"
            '{"tasks": [{"pet": "<name>", "species": "<dog|cat|other>", '
            '"description": "<short task name>", "time": "<HH:MM 24-hour>", '
            '"duration": <minutes int>, "priority": "<low|medium|high>", '
            '"frequency": "<daily|weekly|once>", "day_offset": <0=today,1=tomorrow>}]}\n'
            "Rules:\n"
            "- Use 24-hour HH:MM. If no time is given, pick a sensible one.\n"
            "- duration defaults to 30; priority defaults to medium unless the owner signals urgency.\n"
            "- frequency: 'once' for one-off events (e.g. a vet visit), 'weekly' for weekly tasks, else 'daily'.\n"
            "- If a pet is not in the known list, still include it with a best-guess species.\n"
            f"- Known pets: {known_pets}. Today is {base_day.isoformat()} ({base_day.strftime('%A')}).\n"
            "Output no text outside the JSON."
        )

        response = self.client.models.generate_content(
            model=self.model,
            contents=request,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
        data = json.loads(response.text)
        tasks = data.get("tasks", []) if isinstance(data, dict) else []
        logger.info("Gemini raw plan: %s", tasks)
        return tasks

    def _plan_with_rules(self, request: str, base_day: date) -> list[dict]:
        """Best-effort parser used when Gemini is unavailable.

        Splits the request on commas / the word 'and', then pulls a time,
        duration, priority, frequency, and (if it matches a known pet) a pet
        name out of each clause.
        """
        specs: list[dict] = []
        clauses = re.split(r",|\band\b", request, flags=re.IGNORECASE)
        known = {p.name.lower(): p.name for p in self.owner.pets}

        for clause in clauses:
            clause = clause.strip()
            if not clause:
                continue

            parsed_time = parse_time_text(clause)
            time_str = parsed_time.strftime("%H:%M") if parsed_time else "09:00"

            duration_match = re.search(r"(\d+)\s*(?:min|minute|mins|minutes)", clause, re.IGNORECASE)
            duration = int(duration_match.group(1)) if duration_match else 30

            lowered = clause.lower()
            if any(word in lowered for word in ("urgent", "important", "asap", "critical", "high priority")):
                priority = "high"
            elif any(word in lowered for word in ("low priority", "whenever", "sometime")):
                priority = "low"
            else:
                priority = "medium"

            if "week" in lowered:
                frequency, offset = "weekly", 0
            elif "tomorrow" in lowered:
                frequency, offset = "once", 1
            elif "once" in lowered or "vet" in lowered:
                frequency, offset = "once", 0
            else:
                frequency, offset = "daily", 0

            pet_name = next((original for low, original in known.items() if low in lowered), None)

            description = clause
            if duration_match:
                description = description.replace(duration_match.group(0), "")
            description = re.sub(r"\b(\d{1,2}):(\d{2})\s*(am|pm)?\b", "", description, flags=re.IGNORECASE)
            description = re.sub(r"\b\d{1,2}\s*(am|pm)\b", "", description, flags=re.IGNORECASE)
            if pet_name:
                description = re.sub(re.escape(pet_name), "", description, flags=re.IGNORECASE)
            description = re.sub(r"\b(at|for|to|the|a|every|day|tomorrow|today|please)\b", " ", description, flags=re.IGNORECASE)
            description = re.sub(r"\s+", " ", description).strip(" .,-").title() or "Task"

            specs.append({
                "pet": pet_name,
                "species": None,
                "description": description,
                "time": time_str,
                "duration": duration,
                "priority": priority,
                "frequency": frequency,
                "day_offset": offset,
            })
        return specs

    # ------------------------------------------------------------------
    # 2. ACT
    # ------------------------------------------------------------------
    def _act(self, specs: list[dict], base_day: date) -> list[Task]:
        """Create a Task for each valid spec and attach it to a pet."""
        created: list[Task] = []
        for spec in specs:
            try:
                task, pet_name, species = self._spec_to_task(spec, base_day)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Skipping unparseable spec %s (%s).", spec, exc)
                continue
            pet = self._get_or_create_pet(pet_name, species)
            pet.add_task(task)
            created.append(task)
            logger.info("Created '%s' for %s at %s (%s, %s min).",
                        task.description, pet.name, task.time.strftime("%H:%M"),
                        task.priority, task.duration)
        return created

    def _spec_to_task(self, spec: dict, base_day: date) -> tuple[Task, str | None, str | None]:
        """Validate and clamp one spec, returning (task, pet_name, species).

        Bad or missing fields are corrected to safe defaults so a malformed
        plan never crashes the agent.
        """
        description = str(spec.get("description") or "Task").strip() or "Task"

        raw_time = str(spec.get("time") or "").strip()
        task_time = parse_time_text(raw_time) or time(9, 0)

        try:
            duration = int(spec.get("duration", 30))
        except (TypeError, ValueError):
            duration = 30
        duration = max(1, min(duration, 240))

        priority = str(spec.get("priority", "medium")).lower()
        if priority not in {"low", "medium", "high"}:
            priority = "medium"

        frequency = str(spec.get("frequency", "daily")).lower()
        if frequency not in {"daily", "weekly", "once"}:
            frequency = "daily"

        try:
            offset = int(spec.get("day_offset", 0))
        except (TypeError, ValueError):
            offset = 0
        offset = max(0, min(offset, 365))

        task = Task(
            description=description,
            time=task_time,
            duration=duration,
            priority=priority,
            frequency=frequency,
            due_date=base_day + timedelta(days=offset),
        )
        return task, spec.get("pet"), spec.get("species")

    def _get_or_create_pet(self, name: str | None, species: str | None) -> Pet:
        """Return the named pet, matching case-insensitively, creating it if needed.

        With no name, reuse the owner's first pet, or create a default pet if
        the owner has none yet.
        """
        if name:
            for pet in self.owner.pets:
                if pet.name.lower() == name.lower():
                    return pet
            pet = Pet(name=name, species=species or "other")
            self.owner.add_pet(pet)
            logger.info("Created new pet '%s' (%s).", pet.name, pet.species)
            return pet

        if self.owner.pets:
            return self.owner.pets[0]

        pet = Pet(name="Buddy", species=species or "other")
        self.owner.add_pet(pet)
        logger.info("No pet specified; created default pet 'Buddy'.")
        return pet

    # ------------------------------------------------------------------
    # CHECK + propose options (the owner decides how to fix)
    # ------------------------------------------------------------------
    def next_conflict(self) -> PendingConflict | None:
        """Return the first unresolved time conflict with slot options, or None.

        Picks the lower-priority task in the clash as the one to move and asks
        the Scheduler for up to three free slots on that task's day for the
        owner to choose from.
        """
        pair = self._first_overlap()
        if pair is None:
            return None
        mover, keeper = self._choose_mover(*pair)

        # Offer slots starting one hour after the kept task ends, spaced 30 minutes
        # apart (e.g. a task ending 14:30 yields 15:30, 16:00, 16:30). Any slot that
        # would still overlap another task is skipped by find_available_slots.
        keeper_end = keeper.time.hour * 60 + keeper.time.minute + keeper.duration
        earliest_minutes = min(keeper_end + 60, 22 * 60)
        options = self.scheduler.find_available_slots(
            mover.duration,
            mover.due_date,
            count=3,
            earliest=_minutes_to_time(earliest_minutes),
            step_minutes=30,
            ignore=mover,
        )
        return PendingConflict(mover=mover, keeper=keeper, options=options)

    def _first_overlap(self) -> tuple[Task, Task] | None:
        """Return the first pair of tasks whose time windows overlap, or None."""
        tasks = self.scheduler.sort_by_time()
        for i, a in enumerate(tasks):
            a_end = a.time.hour * 60 + a.time.minute + a.duration
            for b in tasks[i + 1:]:
                if b.due_date != a.due_date:
                    break
                b_start = b.time.hour * 60 + b.time.minute
                if b_start < a_end:
                    return a, b
        return None

    def _choose_mover(self, a: Task, b: Task) -> tuple[Task, Task]:
        """Decide which clashing task should move: the lower-priority one.

        Returns (mover, keeper); ties are broken by moving the later-starting task.
        """
        if _priority_rank(a.priority) < _priority_rank(b.priority):
            return b, a
        if _priority_rank(a.priority) > _priority_rank(b.priority):
            return a, b
        return b, a  # equal priority: move the later one

    def apply_reschedule(self, task: Task, new_time: time) -> str:
        """Move ``task`` to ``new_time`` (the owner's choice) and confirm.

        Returns a short message describing the move.
        """
        old_time = task.time.strftime("%H:%M")
        task.time = new_time
        pet_name = task.pet.name if task.pet else "?"
        message = (
            f"Moved {pet_name}'s '{task.description}' "
            f"from {old_time} to {new_time.strftime('%H:%M')}."
        )
        logger.info(message)
        return message
