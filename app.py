import streamlit as st
from datetime import time

from pawpal_system import (
    Pet,
    Owner,
    Task,
    Scheduler,
    DATA_FILE,
    _priority_rank,
    load_owners,
)
from pawpal_agent import PawPalAgent

# Common care tasks offered as quick picks; "Custom…" lets the user type their own.
COMMON_TASKS = [
    "Morning walk",
    "Evening walk",
    "Feed breakfast",
    "Feed dinner",
    "Fresh water",
    "Medication",
    "Brush / groom",
    "Litter box cleaning",
    "Playtime",
    "Training",
    "Bath",
    "Vet visit",
]
PRIORITIES = ["low", "medium", "high"]

st.set_page_config(page_title="PawPal+", page_icon="🐾", layout="centered")


def save_data() -> None:
    """Write the owner (with pets and tasks) to disk so nothing is lost on reload."""
    st.session_state.owner.save_to_json(DATA_FILE)


# Load the saved owner on first run; accept either save format; else start fresh.
if "owner" not in st.session_state:
    try:
        owners = load_owners(DATA_FILE)
        st.session_state.owner = owners[0] if owners else Owner(name="Jordan")
    except (FileNotFoundError, ValueError):
        st.session_state.owner = Owner(name="Jordan")

owner = st.session_state.owner

st.title("🐾 AI PawPal")
st.caption("A smart pet care planning assistant — plan the day, spot conflicts, care with confidence.")

tab_manual, tab_agent = st.tabs(["🐾 PawPal", "🤖 AI Agent"])

# ======================================================================
# TAB 1 — PawPal: manual planner
# ======================================================================
with tab_manual:
    with st.expander("What PawPal+ does", expanded=False):
        st.markdown(
            """
**PawPal+** helps a pet owner plan care tasks across all of their pets. It:
- Tracks care tasks (what, when, how long, and how important)
- Lets you edit the owner's name, a pet's name, and any task's time and priority
- Orders the day by time or by priority, and flags scheduling conflicts
- Remembers everything between runs, and can plan from plain English on the **AI Agent** tab
"""
        )

    st.subheader(f"👤 {owner.name}")

    with st.expander("✏️ Rename owner"):
        renamed_owner = st.text_input("Owner name", value=owner.name, key="owner_rename")
        if st.button("Save owner name"):
            if renamed_owner.strip():
                owner.name = renamed_owner.strip()
                save_data()
                st.rerun()

    st.markdown("### Add a pet")
    pcol1, pcol2, pcol3 = st.columns([3, 2, 2])
    with pcol1:
        new_pet_name = st.text_input("Pet name", value="", placeholder="e.g. Mochi")
    with pcol2:
        new_species = st.selectbox("Species", ["dog", "cat", "other"])
    with pcol3:
        st.markdown("<div style='height: 1.7em'></div>", unsafe_allow_html=True)
        if st.button("➕ Add pet"):
            if new_pet_name.strip():
                owner.add_pet(Pet(new_pet_name.strip(), new_species))
                save_data()
                st.rerun()
            else:
                st.warning("Please enter a pet name.")

    st.markdown("### Add a task")
    pet_names = [pet.name for pet in owner.pets]
    if pet_names:
        selected_pet_name = st.selectbox("Which pet?", pet_names)

        col1, col2, col3, col4 = st.columns(4)
        with col1:
            task_choice = st.selectbox("Task", COMMON_TASKS + ["Custom…"])
            if task_choice == "Custom…":
                task_title = st.text_input("Custom task name", value="", placeholder="e.g. Nail trim")
            else:
                task_title = task_choice
        with col2:
            task_time = st.time_input("Time", value=time(8, 0))
        with col3:
            duration = st.number_input("Duration (minutes)", min_value=1, max_value=240, value=20)
        with col4:
            priority = st.selectbox("Priority", PRIORITIES, index=2)

        if st.button("Add task"):
            if not task_title.strip():
                st.warning("Please enter a task name before adding.")
            else:
                target_pet = next(p for p in owner.pets if p.name == selected_pet_name)
                target_pet.add_task(
                    Task(task_title.strip(), task_time, duration=int(duration), priority=priority)
                )
                save_data()
                st.rerun()
    else:
        st.info("Add a pet first before adding tasks.")

    st.markdown("### Your pets & tasks")
    st.caption("Rename a pet, or edit any task's time and priority — changes save automatically.")
    if owner.pets:
        for pet in owner.pets:
            with st.expander(f"🐾 {pet.name} ({pet.species}) — {len(pet.tasks)} task(s)"):
                rc1, rc2 = st.columns([3, 1])
                edited_name = rc1.text_input("Pet name", value=pet.name, key=f"petname_{id(pet)}")
                if rc2.button("Rename", key=f"petrename_{id(pet)}"):
                    if edited_name.strip():
                        pet.name = edited_name.strip()
                        save_data()
                        st.rerun()

                if not pet.tasks:
                    st.caption("No tasks yet for this pet.")
                else:
                    ewidths = [3, 1.8, 1.8, 1.8, 0.8]
                    head = st.columns(ewidths)
                    for c, label in zip(head, ["Task", "Date", "Time", "Priority", ""]):
                        c.markdown(f"**{label}**")

                    for t in pet.tasks:
                        r = st.columns(ewidths)
                        r[0].write(t.description)
                        r[1].write(t.due_date.strftime("%m-%d-%Y"))
                        new_time = r[2].time_input(
                            "time", value=t.time, key=f"time_{id(t)}", label_visibility="collapsed"
                        )
                        pri_index = PRIORITIES.index(t.priority) if t.priority in PRIORITIES else 1
                        new_priority = r[3].selectbox(
                            "priority",
                            PRIORITIES,
                            index=pri_index,
                            key=f"pri_{id(t)}",
                            label_visibility="collapsed",
                        )
                        if r[4].button("🗑️", key=f"petdel_{id(t)}", help="Delete this task"):
                            pet.tasks.remove(t)
                            save_data()
                            st.rerun()
                        # Auto-save any inline edit to the task's time or priority.
                        if new_time != t.time or new_priority != t.priority:
                            t.time = new_time
                            t.priority = new_priority
                            save_data()
                            st.rerun()
    else:
        st.info("No pets yet. Add one above.")

    st.divider()

    st.subheader("Build Schedule")
    st.caption("Generate a plan and let PawPal+ check it for conflicts.")

    scheduler = Scheduler(owner)

    filter_pets = ["All pets"] + [pet.name for pet in owner.pets]
    fcol1, fcol2, fcol3 = st.columns(3)
    with fcol1:
        which_pet = st.selectbox("Show tasks for", filter_pets)
    with fcol2:
        status_filter = st.selectbox("Status", ["All", "Pending", "Completed"])
    with fcol3:
        order_by = st.selectbox("Order by", ["Time", "Priority"])

    if st.button("Generate schedule"):
        st.session_state.schedule_built = True

    if st.session_state.get("schedule_built"):
        pet_name = None if which_pet == "All pets" else which_pet
        completed = {"All": None, "Pending": False, "Completed": True}[status_filter]

        matching = scheduler.filter_tasks(pet_name=pet_name, completed=completed)
        if order_by == "Priority":
            ordered_tasks = sorted(matching, key=lambda t: (t.due_date, _priority_rank(t.priority), t.time))
        else:
            ordered_tasks = sorted(matching, key=lambda t: (t.due_date, t.time))

        if not ordered_tasks:
            st.info("No tasks match these filters. Add tasks above or widen the filters.")
        else:
            conflicts = scheduler.find_conflicts()
            if not conflicts:
                st.success("✅ No scheduling conflicts — this plan is clear to go.")
            else:
                st.markdown("#### ⚠️ Conflicts detected")
                for msg in conflicts:
                    text = msg.replace("WARNING: ", "")
                    if "overlapping tasks" in msg:
                        st.error(f"🔴 **Impossible for one pet:** {text}")
                    else:
                        st.warning(f"🟡 **You're double-booked:** {text}")

            st.markdown("#### 📋 Your plan")
            widths = [1.0, 1.2, 1.4, 2.4, 1.1, 1.1, 0.8, 0.8]
            header = st.columns(widths)
            for col, label in zip(header, ["Time", "Pet", "Date", "Task", "Duration", "Priority", "Done", ""]):
                col.markdown(f"**{label}**")

            for t in ordered_tasks:
                row = st.columns(widths)
                row[0].write(t.time.strftime("%H:%M"))
                row[1].write(t.pet.name if t.pet else "—")
                row[2].write(t.due_date.strftime("%m-%d-%Y"))
                row[3].write(t.description)
                row[4].write(f"{t.duration} min")
                row[5].write(t.priority)
                is_done = row[6].checkbox(
                    "done", value=t.completed, key=f"done_{id(t)}", label_visibility="collapsed"
                )
                if is_done != t.completed:
                    t.completed = is_done
                    save_data()
                    st.rerun()
                # Delete this task and remove it from data.json.
                if row[7].button("🗑️", key=f"del_{id(t)}", help="Delete this task"):
                    if t.pet is not None and t in t.pet.tasks:
                        t.pet.tasks.remove(t)
                    save_data()
                    st.rerun()

            st.caption(f"{len(ordered_tasks)} task(s), ordered by {order_by.lower()}.")

# ======================================================================
# TAB 2 — AI Agent: chat + human-in-the-loop conflict resolution
# ======================================================================
with tab_agent:
    st.subheader("🤖 PawPal Assistant")
    st.caption(
        "Describe what the pets need in plain English — I'll create the tasks and "
        "ask before changing anything to fix a conflict."
    )

    agent = PawPalAgent(owner)
    if agent.client is None:
        st.info(
            "Running in **offline rule-based mode** (no GEMINI_API_KEY found). "
            "Add a key to `.env` for smarter natural-language understanding."
        )
    else:
        st.caption(f"Powered by Gemini · `{agent.model}`")

    # Seed the conversation with a greeting on first visit.
    if "chat" not in st.session_state:
        st.session_state.chat = [
            {
                "role": "assistant",
                "content": (
                    "Hi! Tell me what your pets need and I'll build the schedule. "
                    "For example: *Walk Rex at 8am for 30 min, feed Rex at 8:10, "
                    "and take Milo to the vet tomorrow at 2pm.*"
                ),
            }
        ]

    # Render the running conversation.
    for message in st.session_state.chat:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    # If a conflict is outstanding, ask the owner how to resolve it (one at a time).
    conflict = agent.next_conflict()
    if conflict:
        with st.chat_message("assistant"):
            st.markdown(conflict.question())

            custom_label = "Custom time…"
            labels = [slot.strftime("%H:%M") for slot in conflict.options] + [custom_label]
            if not conflict.options:
                st.caption("I couldn't find an open slot later that day — pick a custom time below.")

            choice = st.radio(
                "Choose a new time:", labels, key="conflict_choice", horizontal=True
            )
            if choice == custom_label:
                new_time = st.time_input("Your time", value=time(15, 30), key="conflict_custom")
            else:
                new_time = conflict.options[labels.index(choice)]

            if st.button("Move it to this time"):
                message = agent.apply_reschedule(conflict.mover, new_time)
                save_data()
                st.session_state.chat.append({"role": "assistant", "content": "✅ " + message})
                st.rerun()

    # Chat input for the next request.
    if prompt := st.chat_input("Message PawPal…"):
        st.session_state.chat.append({"role": "user", "content": prompt})
        with st.spinner("Planning…"):
            result = agent.handle(prompt)
        save_data()
        st.session_state.chat.append({"role": "assistant", "content": result.reply})
        st.rerun()
