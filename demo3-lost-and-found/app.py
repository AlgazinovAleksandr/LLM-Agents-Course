"""Streamlit classroom interface for Campus Lost & Found."""

import json
import os
from pathlib import Path

import httpx
import streamlit as st
from dotenv import load_dotenv

from agents import run_found, run_loss
from openrouter import BASE_URL, SEARCH, VISION, OpenRouter, configured_keys
from storage import DATA, REVIEWABLE_RESULTS, Desk

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
st.set_page_config(page_title="Campus Lost & Found", page_icon="🎒", layout="wide")


@st.cache_resource
def live_desk(directory):
    return Desk(directory)


def photo_from_desk(desk, photo_id):
    item = desk.photo(photo_id) if photo_id else None
    return item["body"] if item else None


def render_offer_response(desk, entry):
    with st.container(horizontal=True):
        for label, response in (("Yes, it's mine", "accepted"), ("No, it's not mine", "declined")):
            if st.button(label, key=f'offer-{entry["id"]}-{response}'):
                try:
                    desk.respond_to_offer(entry["owner"], entry["id"], response)
                except ValueError as error:
                    st.warning(str(error))
                else:
                    st.rerun()


def render_chat(messages, student, get_photo, desk=None):
    with st.container(height=420, border=True):
        if not messages:
            st.caption("New conversation")
        for entry in messages:
            is_student = entry["speaker"] == "student"
            with st.chat_message("user" if is_student else "assistant"):
                st.caption(f'{student if is_student else "Campus desk"} · {entry["created_at"][-8:]}')
                st.text(entry["text"])
                photo = get_photo(entry.get("photo_id"))
                if photo:
                    st.image(photo, width=240)
                if desk and entry["event_key"].startswith("offer:") and not entry.get("offer_response"):
                    render_offer_response(desk, entry)


def render_thread_list(conversations, people, seen):
    st.subheader("Conversations")
    for entry in conversations:
        owner = entry["owner"]
        unread = " · New" if entry["id"] > seen.get(owner, 0) else ""
        if st.button(people[owner] + unread, key=f"conversation-{owner}", width="stretch",
                     on_click=select_persona, args=(owner,)):
            st.rerun()
        st.caption(entry["text"][:92])
    if not conversations:
        st.caption("Conversations appear when messages arrive.")


def select_persona(owner):
    st.session_state.persona = owner


def trace_entries(events):
    # Recover useful titles for model calls in saved runs and the recorded walkthrough.
    operations = {"search": "Choose inventory search terms", "photo": "Inspect item photo"}
    for event in events:
        title, role, detail = event["event"], event["role"], event["detail"]
        if title == "Model request" and detail.startswith("Attempt "):
            attempt, _, detail = detail.partition(", ")
            purpose = operations.get(role, "Request model completion")
            title = f"Model call {attempt.removeprefix('Attempt ')} · {purpose}"
        elif title == "Tool call" and detail.startswith(("find_found_reports", "find_lost_reports")):
            operations["search"] = "Compare candidate reports"
        elif title == "Tool call" and detail == "get_photo_crop":
            operations["photo"] = "Inspect photo crop"
        elif title == "Photo schema repair":
            operations["photo"] = "Repair photo observations"
        elif title == "Schema repair":
            operations["search"] = "Repair match assessment"
        elif title == "Observations ready":
            operations["search"] = "Compare reports with photo evidence"
            operations["photo"] = "Inspect item photo"
        yield title, role, detail, event["elapsed"]


def render_events(events, target, *, running=False):
    if not events:
        return
    roles = {"inventory": "Inventory", "search": "Search agent", "photo": "Photo agent",
             "graph": "Workflow", "desk": "Campus desk"}
    with target.container(height=370, border=False, gap="small", autoscroll=running):
        for title, role, detail, elapsed in trace_entries(events):
            with st.container(gap=None):
                st.markdown(f"**{title}** · {elapsed:g} s", width="stretch")
                st.text(f"{roles.get(role, role)} · {detail}", width="stretch")


def render_run(stream, trace):
    events = []
    for kind, value in stream:
        if kind == "result":
            return value
        events.append(value)
        render_events(events, trace, running=True)


def render_staff_review(desk, result, candidate_id):
    thread_id = result["thread_id"]
    found_id = result.get("found_id", candidate_id)
    lost_id = result.get("lost_id", candidate_id)
    student = desk.report(lost_id)
    if not student:
        return
    st.caption(f'Staff review · {desk.fixtures["people"][student["owner"]]} · {lost_id}')

    status = desk.review_state(thread_id, found_id, lost_id)
    if status == "awaiting_confirmation":
        st.info("Item on hold · Awaiting student confirmation")
        return
    if status == "returned":
        st.success("Returned · Student confirmed")
        return
    if status == "declined":
        st.info("Student declined · Item released")
        return
    if status == "approved":
        st.success("Approved for pickup")
        return
    if status == "rejected":
        st.info("Match rejected")
        return
    if status == "unavailable":
        st.info("Review closed for this pair.")
        return
    if status == "evidence_requested":
        st.info("Evidence requested in the student chat.")

    with st.container(horizontal=True):
        actions = (
            ("Ask for more evidence", "evidence_requested"),
            ("Approve for pickup", "approved"),
            ("Reject this match", "rejected"),
        )
        for label, verdict in actions:
            if st.button(label, key=f"review-{thread_id}-{candidate_id}-{verdict}",
                         disabled=verdict == status):
                try:
                    desk.record_review(thread_id, candidate_id, verdict)
                except ValueError as error:
                    st.warning(str(error))
                else:
                    st.rerun()


def render_result(result, get_photo, desk=None):
    if not result:
        return
    st.subheader(result["status"])
    if result.get("detail"):
        st.caption(result["detail"])
    if result.get("status") == "Quota exhausted":
        st.info("Open Replay to continue the walkthrough.")
    if result.get("report_id"):
        st.caption(f'{result["report_id"]} · {result["label"]} · {result["checked_count"]} reports checked'
                   f' · {result["attempts"]} model calls · {result["tools"]} tool calls')
    elif result.get("found_id"):
        st.caption(f'{result["found_id"]} · {result["attempts"]} model calls · {result["tools"]} tool calls')
    elif result.get("lost_id"):
        st.caption(f'{result["lost_id"]} · {result["checked_count"]} found report(s) checked')
    for match in result.get("found_matches", []):
        with st.container(border=True):
            st.markdown(f'**{match["id"]}**')
            st.text(match["note"])
            st.caption("Matching details · " + ", ".join(match["matched_terms"]))
            photo = get_photo(match["photo_id"])
            if photo:
                st.image(photo, caption="Found item photo", width=160)
    if result.get("lookup_hits"):
        st.text("Existing finds for staff review")
        st.text(", ".join(result["lookup_hits"]))

    notice = result.get("notice")
    if notice:
        st.success(("Notice delivered" if notice["sent"] else "Notice already sent") + f' · {notice["lost_id"]}')
    observations = {
        item["id"]: item for item in result.get("observations", []) + result.get("historical", [])
    }
    reports = result.get("reports", {})
    for candidate in result.get("candidates", []):
        reference = candidate.get("report_id") or candidate["lost_id"]
        report = reports[reference]
        with st.container(border=True):
            st.markdown(f'**{reference} · {report["label"]}**' if report.get("label") else f"**{reference}**")
            st.text(report["note"])
            if candidate.get("staff_decision"):
                st.caption(f'Staff decision {candidate["staff_decision"]["id"]}')
            evidence_photos = {}
            for label, comparisons in (("Agrees", candidate["agreements"]), ("Differs", candidate["conflicts"])):
                for evidence in comparisons:
                    for field in ("observation_id", "lost_observation_id"):
                        observation = observations.get(evidence.get(field))
                        if observation:
                            photo_id = observation["photo_id"]
                            source = "Current photo" if photo_id == result["photo_id"] else "Historical photo"
                            evidence_photos[photo_id] = source
                    st.caption(label)
                    st.text(f'{evidence["found_excerpt"]} / {evidence["lost_excerpt"]}')
            if report.get("photo_id"):
                evidence_photos.setdefault(report["photo_id"], "Candidate report photo")
            for photo_id, label in evidence_photos.items():
                photo = get_photo(photo_id)
                if photo:
                    st.image(photo, caption=label, width=160)
            if desk and result["status"] in REVIEWABLE_RESULTS:
                render_staff_review(desk, result, reference)


def read_conversation(desk, persona, name):
    @st.fragment(run_every=1.5)
    def refresh():
        messages = desk.messages(persona)
        if messages:
            st.session_state.seen[persona] = messages[-1]["id"]
        render_chat(messages, name, lambda photo_id: photo_from_desk(desk, photo_id), desk)

    refresh()


def read_thread_list(desk, people):
    @st.fragment(run_every=1.5)
    def refresh():
        render_thread_list(desk.conversations(), people, st.session_state.seen)

    refresh()


def render_composer(desk, owner):
    attachments = {entry["label"]: entry["photo"] for entry in desk.fixtures["attachments"]}
    with st.form("report", clear_on_submit=True, border=False):
        action = st.radio("Report type", ["Report lost", "Report found", "Follow up"], horizontal=True)
        note = st.text_area("Message", placeholder="Describe the item, or ask to check an existing report.",
                            max_chars=1000)
        photo_source, photo_upload = st.columns(2)
        with photo_source:
            sample = st.selectbox("Classroom photo", [None, *attachments],
                                  format_func=lambda item: item or "No classroom photo")
        with photo_upload:
            upload = st.file_uploader("Attach a photo", type=["png", "jpg", "jpeg", "webp"],
                                      max_upload_size=8)
        submitted = st.form_submit_button("Send", type="primary")
    if not submitted:
        return
    photo = upload.getvalue() if upload else (DATA / attachments[sample]).read_bytes() if sample else None
    try:
        kind = {"Report lost": "lost", "Report found": "found", "Follow up": "follow_up"}[action]
        submission = desk.submit(owner, kind, note, photo)
    except ValueError as error:
        st.error(str(error))
        return
    if submission["kind"] != "clarification":
        st.session_state.pending = submission
    st.rerun()


def inspect_reports(title, label, reports, get_photo):
    with st.expander(f"{title} ({len(reports)})"):
        if not reports:
            st.caption("No reports in this list.")
            return
        by_id = {report["id"]: report for report in reports}
        selection = st.selectbox(label, [None, *by_id], format_func=lambda value:
                                 f'{value} · {by_id[value]["label"]}' if value else "Choose a report")
        if selection:
            report = by_id[selection]
            st.text(report["note"])
            photo = get_photo(report["photo_id"])
            if photo:
                st.image(photo, width=200)


def render_live(desk, owner, people, keys):
    with st.sidebar:
        read_thread_list(desk, people)
    chat, work = st.columns([1.15, 1], gap="large")
    with chat:
        st.subheader(f'{people[owner]} · Campus desk')
        read_conversation(desk, owner, people[owner])
        render_composer(desk, owner)
    with work:
        st.subheader("Desk")
        def get_photo(photo_id):
            return photo_from_desk(desk, photo_id)

        pending = st.session_state.pop("pending", None) or desk.pending_loss(owner)
        run = desk.latest_run() if not pending else None
        reference = pending["report_id"] if pending else run["result"].get("report_id") if run else None
        with st.expander(f"Run trace · {reference}" if reference else "Run trace", expanded=True):
            trace = st.empty()
        outcome = st.empty()
        if pending:
            with outcome.container(), st.spinner(f'Checking report {reference}'):
                with httpx.Client(base_url=BASE_URL, trust_env=False) as client:
                    router = OpenRouter(client, keys, os.getenv("VISION_MODEL_NAME", VISION),
                                        os.getenv("SEARCH_MODEL_NAME", SEARCH))
                    stream = run_loss(desk, pending, router) if pending["kind"] == "lost" else run_found(desk, router, pending)
                    result = render_run(stream, trace)
            if result is None:
                outcome.info("This investigation is already running in another session.")
            else:
                st.rerun()
        elif run:
            render_events(run["events"], trace)
            with outcome.container():
                render_result(run["result"], get_photo, desk)
        else:
            outcome.caption("The trace starts when a student submits a report.")
        inspect_reports("Available found reports", "Inspect a found report", desk.available_finds(), get_photo)
        inspect_reports("Open lost reports", "Inspect a lost report", desk.open_losses(), get_photo)


def render_replay(persona, people):
    replay = json.loads((DATA / "replay.json").read_text())
    st.caption(replay["label"])
    index = st.select_slider("Walkthrough step", options=range(len(replay["steps"])),
                             format_func=lambda i: replay["steps"][i]["label"])
    step = replay["steps"][index]

    def get_photo(photo_id):
        path = replay["photos"].get(photo_id)
        return (DATA / path).read_bytes() if path else None

    with st.sidebar:
        render_thread_list(step["conversations"], people, {})
    chat, work = st.columns([1.15, 1], gap="large")
    with chat:
        st.subheader(f'{people[persona]} · Campus desk')
        render_chat(step["messages"].get(persona, []), people[persona], get_photo)
    with work:
        st.subheader("Desk")
        with st.expander("Run trace", expanded=True):
            render_events(step.get("events", []), st.empty())
        render_result(step.get("result"), get_photo)


fixtures = json.loads((DATA / "cases.json").read_text())
people = fixtures["people"]
keys = configured_keys()
st.session_state.setdefault("seen", {})
st.title("Campus Lost & Found")
with st.sidebar:
    mode = st.radio("Mode", ["Live", "Replay"], index=0 if keys else 1)
    roster = sorted(people, key=people.get)
    owner = st.selectbox("Student", roster, index=roster.index("maya"), format_func=people.get, key="persona")
if mode == "Live":
    if not keys:
        st.info("Rules and Replay are available. Add an OpenRouter key for semantic search.")
    desk = live_desk(os.getenv("LOST_FOUND_STORAGE_DIR") or str(ROOT / "storage"))
    render_live(desk, owner, people, keys)
else:
    render_replay(owner, people)
