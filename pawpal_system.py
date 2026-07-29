"""PawPal logic layer: core backend classes.
Owner manages Pets, each Pet holds Tasks, and the Scheduler retrieves and
organizes tasks across all of an owner's pets.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import date, time, timedelta

# File where the owner's pets and tasks are saved so they survive between runs.
DATA_FILE = "data.json"

# Sort rank for each priority label: lower number = more urgent, so it sorts first.
# Unknown values fall back to just-below-low so they never crash the sort.
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2}


def _priority_rank(priority: str) -> int:
    """Map a priority label to a sort rank (high=0 sorts first)."""
    return PRIORITY_RANK.get(priority, len(PRIORITY_RANK))


def _minutes_to_time(minutes: int) -> time:
    """Convert minutes-since-midnight back into a datetime.time."""
    return time(hour=minutes // 60, minute=minutes % 60)


@dataclass
class Task:
    """A single care activity for a pet."""

    description: str
    time: time                  # when the task should happen
    duration: int = 30          # how long it takes, in minutes      
    priority: str = "medium"    # "low", "medium", or "high"    
    frequency: str = "daily"    # how often, e.g. "daily", "weekly", "once"
    completed: bool = False     # completion status
    due_date: date = field(default_factory=date.today)
    pet: "Pet | None" = field(default=None, repr=False, compare=False)

    def mark_complete(self) -> None:
        """Mark this task as done and, for recurring tasks, enqueue the next occurrence.

        Daily tasks spawn a copy of themselves with due_date advanced by one day.
        Weekly tasks advance by seven days. "Once" tasks are simply marked done.
        The new instance is appended to the same pet's task list via the pet
        backreference set by Pet.add_task, so no external caller has to know
        the task got rescheduled.

        Completing an already-completed task is a no-op: it never spawns a
        second future instance, so callers can safely re-invoke this.
        """
        if self.completed:
            return  # already done — don't reschedule a duplicate

        self.completed = True

        if self.frequency == "daily":
            step = timedelta(days=1)
        elif self.frequency == "weekly":
            step = timedelta(weeks=1)
        else:
            return  # "once" — nothing to reschedule

        if self.pet is None:
            return  # not attached to any pet yet, so no list to add to

        next_instance = replace(
            self,
            completed=False,
            due_date=self.due_date + step,
        )
        self.pet.add_task(next_instance)

   
    def to_dict(self) -> dict:
        """Serialize this task to a JSON-friendly dict.

        The ``pet`` back-reference is intentionally omitted: Pet -> Task ->
        Pet would be an infinite loop that ``json.dump`` cannot serialize.
        The link is restored on load by ``Pet.from_dict``, which re-attaches every task through ``add_task``. ``time`` and ``due_date`` are stored as ISO strings because JSON has no native date/time type.
        """
        return {
            "description": self.description,
            "time": self.time.strftime("%H:%M"),
            "duration": self.duration,
            "priority": self.priority,
            "frequency": self.frequency,
            "completed": self.completed,
            "due_date": self.due_date.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        """Rebuild a Task from a dict produced by ``to_dict``.

        ``.get(...)`` defaults keep old save files loadable even if they were written before a field existed.
        """
        return cls(
            description=data["description"],
            time=time.fromisoformat(data["time"]),
            duration=data.get("duration", 30),
            priority=data.get("priority", "medium"),
            frequency=data.get("frequency", "daily"),
            completed=data.get("completed", False),
            due_date=date.fromisoformat(data["due_date"]),
        )



@dataclass
class Pet:
    """Stores pet details and its list of tasks."""

    name: str
    species: str
    tasks: list[Task] = field(default_factory=list)

    def add_task(self, task: Task) -> None:
        """Add a task to this pet."""
        task.pet = self
        self.tasks.append(task)

    def get_tasks(self) -> list[Task]:
        """Return this pet's tasks."""
        return list(self.tasks)

    
    def to_dict(self) -> dict:
        """Serialize this pet and all of its tasks to a JSON-friendly dict."""
        return {
            "name": self.name,
            "species": self.species,
            "tasks": [task.to_dict() for task in self.tasks],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Pet":
        """Rebuild a Pet from a dict, re-attaching each task's back-reference."""
        pet = cls(name=data["name"], species=data["species"])
        for task_data in data.get("tasks", []):
            pet.add_task(Task.from_dict(task_data))  # add_task restores task.pet
        return pet


@dataclass
class Owner:
    """Manages multiple pets and provides access to all their tasks."""

    name: str
    pets: list[Pet] = field(default_factory=list)

    def add_pet(self, pet: Pet) -> None:
        """Add a pet under this owner."""
        self.pets.append(pet)

    def get_all_tasks(self) -> list[Task]:
        """Flatten and return tasks across all pets."""
        return [task for pet in self.pets for task in pet.tasks]

    
    def to_dict(self) -> dict:
        """Serialize the whole owner -> pets -> tasks tree to a dict."""
        return {
            "name": self.name,
            "pets": [pet.to_dict() for pet in self.pets],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Owner":
        """Rebuild an Owner (and its pets and tasks) from a dict."""
        owner = cls(name=data["name"])
        for pet_data in data.get("pets", []):
            owner.add_pet(Pet.from_dict(pet_data))
        return owner

    def save_to_json(self, path: str = DATA_FILE) -> None:
        """Write this owner and everything under it to a JSON file.

        Overwrites the file each time so it always mirrors current state.
        """
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load_from_json(cls, path: str = DATA_FILE) -> "Owner":
        """Load an owner previously written by ``save_to_json``.

        Raises ``FileNotFoundError`` if no save file exists yet, so the caller
        can decide to start fresh (the Streamlit app catches this on first run
        and creates a new empty owner).
        """
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))


def save_owners(owners: list[Owner], path: str = DATA_FILE) -> None:
    """Write a list of owners (each with their pets and tasks) to a JSON file."""
    data = {"owners": [owner.to_dict() for owner in owners]}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def load_owners(path: str = DATA_FILE) -> list[Owner]:
    """Load a list of owners from a JSON file.

    Accepts the multi-user format ``{"owners": [...]}`` and also the older
    single-owner format ``{"name": ..., "pets": [...]}`` so existing save files
    keep working. Raises ``FileNotFoundError`` if the file does not exist yet.
    """
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and "owners" in data:
        return [Owner.from_dict(item) for item in data["owners"]]
    if isinstance(data, dict) and "name" in data:
        return [Owner.from_dict(data)]  # migrate a legacy single-owner file
    if isinstance(data, list):
        return [Owner.from_dict(item) for item in data]
    return []


class Scheduler:
    """The brain: retrieves, organizes, and manages tasks across pets."""

    def __init__(self, owner: Owner):
        self.owner = owner

    def get_all_tasks(self) -> list[Task]:
        """Retrieve every task from the owner's pets."""
        return self.owner.get_all_tasks()

    def sort_by_time(self) -> list[Task]:
        """Return all tasks ordered by due date, then scheduled time (earliest first).

        Sorting on ``due_date`` before ``time`` keeps tasks in true calendar
        order, so a task due tomorrow at 06:00 comes after one due today at
        18:00 rather than being reordered by clock time alone.
        """
        return sorted(
            self.owner.get_all_tasks(), key=lambda t: (t.due_date, t.time)
        )

    def sort_by_priority(self) -> list[Task]:
        """Return all tasks ordered by day, then priority, then time.

        Within a single day, high-priority tasks come first, then medium, then
        low; ties inside a priority level fall back to clock time. Days are kept
        in calendar order first so the result still reads as a real daily plan
        (a high-priority task next week never jumps ahead of today's tasks).
        """
        return sorted(
            self.owner.get_all_tasks(),
            key=lambda t: (t.due_date, _priority_rank(t.priority), t.time),
        )

    def find_next_available_slot(
        self,
        duration: int,
        day: date,
        earliest: time = time(6, 0),
        latest: time = time(22, 0),
        ignore: Task | None = None,
    ) -> time | None:
        """Find the earliest start time on ``day`` that fits a ``duration``-minute
        task without overlapping any existing task.

        Greedy interval-gap scan: collect every task already scheduled that day
        as a busy window, walk them in start order, and return the first gap
        wide enough to hold ``duration`` minutes between ``earliest`` and
        ``latest``. Returns ``None`` if the day is too full.

        ``ignore`` excludes one task from the busy set — used when *rescheduling*
        a task so it doesn't count itself as a conflict. This is the method the
        AI agent calls to resolve conflicts it detects.
        """
        day_start = earliest.hour * 60 + earliest.minute
        day_end = latest.hour * 60 + latest.minute

        busy: list[tuple[int, int]] = []
        for task in self.owner.get_all_tasks():
            if task.due_date != day or task is ignore:
                continue
            start = task.time.hour * 60 + task.time.minute
            busy.append((start, start + task.duration))
        busy.sort()

        cursor = day_start
        for start, end in busy:
            if start - cursor >= duration:
                return _minutes_to_time(cursor)  # gap before this task is big enough
            cursor = max(cursor, end)            # otherwise jump past it

        if day_end - cursor >= duration:
            return _minutes_to_time(cursor)      # room after the last task
        return None                              # day is full

    def find_available_slots(
        self,
        duration: int,
        day: date,
        count: int = 3,
        earliest: time = time(6, 0),
        latest: time = time(22, 0),
        ignore: Task | None = None,
        step_minutes: int = 60,
    ) -> list[time]:
        """Return up to ``count`` start times on ``day`` that each fit a
        ``duration``-minute task without overlapping any existing task.

        Works out the free gaps around the day's existing tasks, then offers
        candidate start times inside those gaps spaced ``step_minutes`` apart.
        Used to give the owner a few options to choose from when resolving a
        conflict. Returns an empty list if the day has no room.
        """
        day_start = earliest.hour * 60 + earliest.minute
        day_end = latest.hour * 60 + latest.minute

        busy: list[tuple[int, int]] = []
        for task in self.owner.get_all_tasks():
            if task.due_date != day or task is ignore:
                continue
            start = task.time.hour * 60 + task.time.minute
            busy.append((start, start + task.duration))
        busy.sort()

        # Build the list of free (start, end) windows between the busy blocks.
        free: list[tuple[int, int]] = []
        cursor = day_start
        for start, end in busy:
            if start > cursor:
                free.append((cursor, start))
            cursor = max(cursor, end)
        if cursor < day_end:
            free.append((cursor, day_end))

        slots: list[time] = []
        for window_start, window_end in free:
            offer = window_start
            while offer + duration <= window_end and len(slots) < count:
                slots.append(_minutes_to_time(offer))
                offer += step_minutes
            if len(slots) >= count:
                break
        return slots

    def filter_tasks(
        self,
        pet_name: str | None = None,
        completed: bool | None = None,
    ) -> list[Task]:
        """Return tasks matching the given filters.

        pet_name: only tasks belonging to the pet with this name.
        completed: True for done, False for pending, None for both.
        """
        results: list[Task] = []
        for pet in self.owner.pets:
            if pet_name is not None and pet.name != pet_name:
                continue
            for task in pet.tasks:
                if completed is not None and task.completed != completed:
                    continue
                results.append(task)
        return results

    def expand_recurring(
        self, start_date: date, horizon_days: int = 7
    ) -> list[tuple[date, Task]]:
        """Expand each task across a date range based on its frequency.

        daily  → every day in the window
        weekly → same weekday as start_date only
        once   → only on start_date

        Each emitted occurrence is an independent copy dated to its day, so
        mutating one day's task (e.g. marking it complete) never affects the
        others or the original stored task.
        """
        results: list[tuple[date, Task]] = []
        for offset in range(horizon_days):
            day = start_date + timedelta(days=offset)
            for task in self.owner.get_all_tasks():
                if task.frequency == "daily":
                    pass
                elif task.frequency == "weekly" and day.weekday() == start_date.weekday():
                    pass
                elif task.frequency == "once" and day == start_date:
                    pass
                else:
                    continue
                results.append((day, replace(task, due_date=day)))
        return results

    def find_conflicts(self) -> list[str]:
        """Return warning messages for tasks whose time windows overlap.

        Compares every pair of tasks in start-time order and checks whether
        one starts before the other ends. Duration is treated as minutes,
        so start times are converted to minutes-since-midnight for the check.

        Only tasks that fall on the same due_date are compared, so recurring
        tasks scheduled for different days never register as conflicts.

        Same-pet overlap  → hard conflict (one pet cannot do two things at once).
        Cross-pet overlap → soft conflict (the owner is double-booked).

        Always returns a list (possibly empty). Never raises, so callers can
        print, log, or ignore the warnings without wrapping in try/except.
        """
        tasks = self.sort_by_time()
        warnings: list[str] = []
        for i, a in enumerate(tasks):
            a_end = a.time.hour * 60 + a.time.minute + a.duration
            for b in tasks[i + 1:]:
                if b.due_date != a.due_date:
                    break  # sorted by (due_date, time): no later task shares a's day

                b_start = b.time.hour * 60 + b.time.minute
                if b_start >= a_end:
                    continue

                a_time = a.time.strftime("%H:%M")
                b_time = b.time.strftime("%H:%M")
                if a.pet is not None and a.pet is b.pet:
                    warnings.append(
                        f"WARNING: {a.pet.name} has overlapping tasks — "
                        f"{a.description} at {a_time} and {b.description} at {b_time}."
                    )
                else:
                    a_pet = a.pet.name if a.pet else "unknown"
                    b_pet = b.pet.name if b.pet else "unknown"
                    warnings.append(
                        f"WARNING: owner double-booked — {a_pet}'s {a.description} "
                        f"at {a_time} overlaps with {b_pet}'s {b.description} at {b_time}."
                    )
        return warnings


