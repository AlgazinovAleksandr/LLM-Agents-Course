import json
import sqlite3

import httpx
import pytest
from streamlit.testing.v1 import AppTest

import agents
from agents import run_loss
from matching import item_type, strong_agreement
from openrouter import BASE_URL, SEARCH, VISION, Budget, OpenRouter, RunStopped
from storage import DATA, Desk
from tests.scenario import BACK, FIND_NOTE, FRONT, LOSS_NOTE, Script, attach, function_call, run_script


@pytest.fixture
def desk(tmp_path):
    return Desk(tmp_path)


def test_seed_and_loss_intake(desk):
    losses = desk.open_losses()
    finds = desk.available_finds()
    assert len(losses) == len(desk.fixtures["people"]) == 10
    assert [row["id"] for row in finds] == ["F-010", "F-011", "F-012"]
    assert {item_type(row["note"]) for row in losses}.isdisjoint(item_type(row["note"]) for row in finds)
    assert all(not strong_agreement(loss, found, {}) for loss in losses for found in finds)
    assert all(desk.photo(row["photo_id"])["body"] for row in losses)
    assert desk.conversations() == []
    loss = desk.submit("maya", "lost", LOSS_NOTE, thread_id="test-loss")
    assert desk.submit("maya", "lost", LOSS_NOTE, thread_id="test-loss") == loss
    assert [entry["speaker"] for entry in desk.messages("maya")] == ["student"]
    reopened = Desk(desk.directory)
    assert reopened.report(loss["report_id"])["status"] == "open"
    assert len(reopened.open_losses()) == 11
    assert reopened.available_finds() == finds
    assert reopened.pending_loss("maya") == loss
    assert len(reopened.messages("maya")) == 1
    result, events = run_script(reopened, loss)
    assert events[0]["event"] == "Checked found inventory"
    assert result["checked_count"] == len(finds) and result["path"] == "semantic"
    assert "No match yet" in reopened.messages("maya")[-1]["text"]
    assert reopened.pending_loss("maya") is None
    list(run_loss(reopened, loss))
    assert len(reopened.messages("maya")) == 2


def test_empty_found_inventory_completes_without_model_requests(desk):
    with desk.connect() as db:
        db.execute("UPDATE reports SET status = 'archived' WHERE kind = 'found'")
    loss = desk.submit("maya", "lost", LOSS_NOTE)
    investigation = run_loss(desk, loss)
    kind, event = next(investigation)
    assert (kind, event["event"]) == ("event", "Checked found inventory")
    assert len(desk.messages("maya")) == 1
    result = list(investigation)[-1][1]
    assert result["checked_count"] == result["attempts"] == 0
    assert "There are no open found reports" in desk.messages("maya")[-1]["text"]


def test_invalid_intake_does_not_write(desk):
    for note, data in [
        (" ", None), ("New photo for F-999", attach(BACK)), ("New photo for F-013", None),
        ("New photo for F-013 or F-014", attach(BACK)), (FIND_NOTE, b"not an image"),
    ]:
        with pytest.raises(ValueError):
            desk.submit("leo", "found", note, data)
    assert desk.messages("leo") == []
    with pytest.raises(ValueError):
        desk.submit("maya", "found", "New photo for F-013", attach(BACK))


def test_loss_can_flag_an_existing_find(desk):
    loss = desk.submit("maya", "lost", "I lost a white charger, serial CH-65B.")
    result = list(run_loss(desk, loss))[-1][1]
    assert result["checked_count"] == 3
    assert [row["report_id"] for row in result["candidates"]] == ["F-010"]
    assert result["path"] == "rules" and not result["attempts"]
    assert "review a possible existing find" in desk.messages("maya")[-1]["text"]
    assert "No match yet" not in desk.messages("maya")[-1]["text"]


def test_loss_investigates_saved_photo_observations(desk):
    find = desk.submit("leo", "found", "Found this in the library.", attach(FRONT))
    run_script(desk, find)
    loss = desk.submit("maya", "lost", "I lost a black bag with a red fox keychain.")
    result = list(run_loss(desk, loss))[-1][1]
    candidate, = result["candidates"]
    assert candidate["report_id"] == find["report_id"]
    proof, = candidate["agreements"]
    assert "fox" in proof["found_excerpt"]
    assert any(row["id"] == proof["observation_id"] and row["photo_id"] == find["photo_id"]
               for row in result["historical"])
    assert result["path"] == "rules" and not result["attempts"]


@pytest.mark.parametrize("saved_with_old_labeler", [False, True])
def test_photo_labels_an_item_outside_the_matching_vocabulary(desk, monkeypatch, saved_with_old_labeler):
    class PineapplePhoto(Script):
        def __call__(self, request):
            if json.loads(request.content)["model"] == VISION:
                call = function_call("submit_observations", {"observations": [
                    {"kind": "category", "feature": "whole pineapple", "visibility": "visible"},
                    {"kind": "color", "feature": "green pineapple crown", "visibility": "visible"},
                    {"kind": "category", "feature": "yellow pineapple slices", "visibility": "visible"},
                ]})
                return httpx.Response(200, json={"choices": [{"message": call}]})
            return super().__call__(request)

    note = "Hey check what I found in the library. I guess somebody lost it"
    found = desk.submit("jules", "found", note, attach(FRONT))
    with monkeypatch.context() as patch:
        if saved_with_old_labeler:
            patch.setattr(agents, "report_label", lambda note, observations: "Unspecified item")
        result, _ = run_script(desk, found, PineapplePhoto())

    if saved_with_old_labeler:
        assert result["label"] == "Unspecified item"
        desk = Desk(desk.directory)
        result = desk.latest_run()["result"]

    assert result["label"] == "Whole pineapple"
    assert desk.report(found["report_id"])["label"] == "Whole pineapple"
    assert "Whole pineapple" in desk.messages("jules")[-1]["text"]
    assert "Whole pineapple" in desk.conversations()[0]["text"]
    assert len(desk.messages("jules")) == 2


def test_losses_report_incomplete_inventory_checks_separately(desk, monkeypatch):
    def unavailable():
        raise sqlite3.OperationalError("inventory unavailable")

    monkeypatch.setattr(desk, "available_finds", unavailable)
    loss = desk.submit("maya", "lost", LOSS_NOTE)
    result = list(run_loss(desk, loss))[-1][1]
    assert result["status"] == "Investigation incomplete"
    assert "could not finish" in desk.messages("maya")[-1]["text"]


def test_cross_chat_notice_and_memory_after_restart(desk):
    loss = desk.submit("maya", "lost", LOSS_NOTE)
    run_script(desk, loss)
    first = desk.submit("leo", "found", FIND_NOTE, attach(FRONT))
    script = Script(use_crop=True)
    result, events = run_script(desk, first, script)
    assert result["status"] == "Shortlist ready"
    assert result["notice"]["lost_id"] == loss["report_id"]
    assert result["notice"]["sent"]
    assert any(event["detail"] == "get_photo_crop" for event in events)
    crop_turn = next(call for call in script.calls if call["model"] == VISION and len(call["messages"]) > 2)
    assert crop_turn["messages"][-2]["tool_call_id"] == "get_photo_crop-call"
    assert any(event["event"] == "Photo evidence match" for event in events)
    assert len(desk.messages("leo")) == 2
    assert "We found a possible match" in desk.messages("maya")[-1]["text"]

    desk = Desk(desk.directory)
    follow_up = desk.submit("leo", "found", f'New photo for {first["report_id"]}', attach(BACK))
    assert follow_up["thread_id"] != first["thread_id"]
    assert follow_up["report_id"] == first["report_id"]
    recalled, events = run_script(desk, follow_up, Script(view="back"))
    assert recalled["status"] == "Shortlist ready"
    assert recalled["path"] == "rules" and not recalled["attempts"]
    assert recalled["candidates"][0]["report_id"] == loss["report_id"]
    assert recalled["notice"]["message_id"] == result["notice"]["message_id"]
    assert recalled["notice"]["sent"] is False
    assert len(desk.messages("maya")) == 3
    assert any(event["event"] == "Notice already sent" for event in events)
    evidence = recalled["candidates"][0]["agreements"][0]["observation_id"]
    assert any(row["id"] == evidence and row["photo_id"] == first["photo_id"]
               for row in recalled["historical"])

    separate = desk.submit("leo", "found", FIND_NOTE, attach(BACK))
    control, _ = run_script(desk, separate, Script(view="back"))
    assert control["historical"] == []
    assert control["notice"] is None
    assert control["candidates"][0]["report_id"] != loss["report_id"]
    no_calls = Script()
    assert run_script(desk, follow_up, no_calls)[0] == recalled
    assert not no_calls.calls


def test_ambiguous_text_only_and_rejected_matches(desk):
    for owner in ("maya", "eli"):
        run_script(desk, desk.submit(owner, "lost", LOSS_NOTE))
    first = desk.submit("leo", "found", FIND_NOTE, attach(FRONT))
    result, _ = run_script(desk, first)
    assert result["candidates"] and result["notice"] is None
    assert len(desk.messages("maya")) == len(desk.messages("eli")) == 2

    text_only = desk.submit("leo", "found", FIND_NOTE)
    script = Script()
    result, _ = run_script(desk, text_only, script)
    assert result["candidates"] and result["notice"] is None
    assert all(call["model"] != VISION for call in script.calls)

    rejected = desk.submit("leo", "found", "New photo for F-013", attach("images/red-ring-backpack.jpg"))
    result, events = run_script(desk, rejected, Script(view="lookalike"))
    assert all(candidate["report_id"] != "L-001" for candidate in result["candidates"])
    assert any(event["detail"] == "D-001 rejected L-001" for event in events)
    assert result["notice"] is None


def test_incomplete_runs_have_explicit_status_and_preserve_observations(desk):
    desk.submit("maya", "lost", LOSS_NOTE)
    first = desk.submit("leo", "found", FIND_NOTE, attach(FRONT))
    result, events = run_script(desk, first, Script(view="back", invalid_rank=True))
    assert result["status"] == "Output validation failed"
    assert sum(event["event"] == "Schema repair" for event in events) == 1
    assert result["observations"] and result["notice"] is None
    second = desk.submit("leo", "found", FIND_NOTE, attach(FRONT))
    result, _ = run_script(desk, second, budget=Budget(max_attempts=1))
    assert result["status"] == "Budget reached"
    assert result["attempts"] == 1
    assert not result["observations"] and result["notice"] is None


def test_completed_search_without_candidates(desk):
    class EmptySearch(Script):
        def rank(self, body):
            return {"candidates": [], "insufficient_evidence": True, "requested_photo_id": None}

        def __call__(self, request):
            options = [entry["function"]["name"] for entry in json.loads(request.content).get("tools", [])]
            if options == ["find_lost_reports"]:
                call = function_call("find_lost_reports", {"category": "astrolabe"})
                return httpx.Response(200, json={"choices": [{"message": call}]})
            return super().__call__(request)

    submission = desk.submit("maya", "found", "I found an astrolabe.")
    result, _ = run_script(desk, submission, EmptySearch())
    assert result["status"] == "No match yet"
    assert result["notice"] is None


@pytest.mark.parametrize("status", [401, 429])
def test_openrouter_rotates_only_for_key_error(status):
    headers = []

    def adapter(request):
        headers.append(request.headers["Authorization"])
        if len(headers) == 1:
            detail = "Daily free-model quota" if status == 429 else "Invalid key"
            return httpx.Response(status, json={"error": {"code": status, "message": detail}})
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    budget = Budget()
    with httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(adapter)) as client:
        router = OpenRouter(client, [(1, "one"), (3, "three")])
        if status == 429:
            with pytest.raises(RunStopped) as error:
                router.complete("search", [], budget, lambda *args: None)
            assert error.value.status == "Quota exhausted"
            assert budget.attempts == 1 and headers == ["Bearer one"]
        else:
            assert router.complete("search", [], budget, lambda *args: None)["content"] == "ok"
            assert budget.attempts == 2 and headers == ["Bearer one", "Bearer three"]


def test_transient_retry_respects_retry_after():
    delays = []

    def adapter(request):
        return httpx.Response(200, headers={"Retry-After": "2"},
                              json={"error": {"code": 503, "message": "Unavailable"}})

    with httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(adapter)) as client:
        router = OpenRouter(client, [(1, "one"), (2, "two")], sleep=delays.append)
        budget = Budget()
        with pytest.raises(RunStopped) as error:
            router.complete("search", [], budget, lambda *args: None)
    assert error.value.status == "Provider unavailable"
    assert delays == [2.0] and budget.attempts == 2


def test_streamlit_replay_and_live_loss(tmp_path, monkeypatch):
    for key in ("OPENROUTER_API_KEY", "OPENROUTER_API_KEY_2", "OPENROUTER_API_KEY_3"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("LOST_FOUND_STORAGE_DIR", str(tmp_path))
    app = AppTest.from_file(str(DATA.parent / "app.py"), default_timeout=20).run()
    assert not app.exception
    assert app.radio[0].value == "Replay"
    app.select_slider[0].set_value(2).run()
    assert any("We found a possible match" in element.value for element in app.text)
    titles = [element.value for element in app.markdown]
    assert any("Model call 1 · Choose inventory search terms" in title for title in titles)
    assert any("Model call 3 · Inspect photo crop" in title for title in titles)
    assert not list(tmp_path.iterdir())
    app.radio[0].set_value("Live").run()
    assert any(element.label == "Available found reports (3)" for element in app.expander)
    assert any(element.label == "Open lost reports (10)" for element in app.expander)
    app.text_area[0].set_value("I lost a white charger, serial CH-65B.")
    app.button[0].click().run()
    assert not app.exception
    assert any("review a possible existing find" in element.value for element in app.text)
    desk = Desk(tmp_path)
    assert len(desk.messages("maya")) == 2
    assert desk.latest_run()["events"][0]["event"] == "Checked found inventory"
    assert any("Checked found inventory" in element.value for element in app.markdown)


def test_streamlit_manual_find_updates_other_session(tmp_path, monkeypatch):
    original = agents.run_search

    def offline_search(desk, router, submission, budget=None):
        with httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(Script())) as client:
            yield from original(desk, OpenRouter(client, [(1, "fixture-key")]), submission, budget)

    monkeypatch.setattr(agents, "run_search", offline_search)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-key")
    monkeypatch.setenv("LOST_FOUND_STORAGE_DIR", str(tmp_path))
    maya = AppTest.from_file(str(DATA.parent / "app.py"), default_timeout=20).run()
    maya.text_area[0].set_value(LOSS_NOTE)
    next(btn for btn in maya.button if btn.label == "Send").click().run()
    assert any("No match yet" in element.value for element in maya.text)

    leo = AppTest.from_file(str(DATA.parent / "app.py"), default_timeout=20).run()
    next(widget for widget in leo.selectbox if widget.label == "Student").set_value("leo").run()
    next(widget for widget in leo.radio if widget.label == "Report type").set_value("Report found")
    next(widget for widget in leo.selectbox if widget.label == "Classroom photo").set_value(
        "Fox bag - keychain visible"
    )
    leo.text_area[0].set_value(FIND_NOTE)
    next(btn for btn in leo.button if btn.label == "Send").click().run()
    assert not leo.exception
    assert any("Notice delivered" in element.value for element in leo.success)

    maya.run()
    assert not maya.exception
    assert any("We found a possible match" in element.value for element in maya.text)
    assert len(Desk(tmp_path).messages("maya")) == 3


def test_streamlit_staff_asks_for_evidence_and_student_confirms_return(tmp_path, monkeypatch):
    for key in ("OPENROUTER_API_KEY", "OPENROUTER_API_KEY_2", "OPENROUTER_API_KEY_3"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("LOST_FOUND_STORAGE_DIR", str(tmp_path))
    app = AppTest.from_file(str(DATA.parent / "app.py"), default_timeout=20).run()
    next(radio for radio in app.radio if radio.label == "Mode").set_value("Live").run()
    app.text_area[0].set_value("I lost my brown wallet.")
    next(button for button in app.button if button.label == "Send").click().run()
    assert not app.exception

    desk = Desk(tmp_path)
    initial = desk.latest_run()["result"]
    lost_id = initial["report_id"]
    next(button for button in app.button if button.label == "Ask for more evidence").click().run()
    assert any("Can you describe a distinctive mark" in line.value for line in app.text)
    assert "brass badge" not in desk.messages("maya")[-1]["text"]
    assert next(button for button in app.button if button.label == "Ask for more evidence").disabled
    desk.record_review(initial["thread_id"], "F-012", "evidence_requested")
    assert len(desk.messages("maya")) == 3

    next(radio for radio in app.radio if radio.label == "Report type").set_value("Follow up")
    app.text_area[0].set_value(f"{lost_id} - It has a triangular brass badge.")
    next(button for button in app.button if button.label == "Send").click().run()
    assert not app.exception
    result = desk.latest_run()["result"]
    assert result["report_id"] == lost_id and result["status"] == "Existing finds for review"
    assert result["attempts"] == 0

    next(button for button in app.button if button.label == "Approve for pickup").click().run()
    assert not app.exception
    assert any("Awaiting student confirmation" in line.value for line in app.info)
    assert any("We think we found your item" in line.value for line in app.text)
    assert all(button.label != "Approve for pickup" for button in app.button)
    reopened = Desk(tmp_path)
    assert reopened.report("F-012")["status"] == reopened.report(lost_id)["status"] == "pickup_pending"
    offer = reopened.messages("maya")[-1]
    assert reopened.report("F-012")["note"] in offer["text"]
    assert offer["photo_id"] is None
    assert len(reopened.available_finds()) == 2
    assert len(reopened.open_losses()) == 10
    reopened.record_review(result["thread_id"], "F-012", "approved")
    assert len(reopened.messages("maya")) == 6

    next(button for button in app.button if button.label == "Yes, it's mine").click().run()
    assert not app.exception
    assert any("Returned · Student confirmed" in line.value for line in app.success)
    assert any("item is marked returned" in line.value for line in app.text)
    assert all(button.label != "Yes, it's mine" for button in app.button)
    reopened = Desk(tmp_path)
    assert reopened.report("F-012")["status"] == reopened.report(lost_id)["status"] == "returned"
    reopened.respond_to_offer("maya", offer["id"], "accepted")
    assert len(reopened.messages("maya")) == 7


def test_student_can_decline_a_photo_offer_and_release_the_pair(desk, monkeypatch):
    note = "I found a black backpack with a plain round red keyring."
    found = desk.submit("leo", "found", note, attach("images/red-ring-backpack.jpg"))
    loss = desk.submit("maya", "lost", "I lost a black backpack with a plain round red keyring.")
    result = list(run_loss(desk, loss))[-1][1]
    desk.record_review(result["thread_id"], found["report_id"], "approved")
    offer = desk.messages("maya")[-1]
    assert note in offer["text"] and offer["photo_id"] == found["photo_id"]
    with pytest.raises(ValueError, match="no offer"):
        desk.respond_to_offer("ada", offer["id"], "declined")

    for key in ("OPENROUTER_API_KEY", "OPENROUTER_API_KEY_2", "OPENROUTER_API_KEY_3"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("LOST_FOUND_STORAGE_DIR", str(desk.directory))
    app = AppTest.from_file(str(DATA.parent / "app.py"), default_timeout=20).run()
    next(radio for radio in app.radio if radio.label == "Mode").set_value("Live").run()
    assert any(note in line.value for line in app.text)
    next(button for button in app.button if button.label == "No, it's not mine").click().run()
    assert not app.exception
    assert any("Student declined" in line.value for line in app.info)
    assert any("keep looking for your item" in line.value for line in app.text)

    desk = Desk(desk.directory)
    assert desk.report(found["report_id"])["status"] == desk.report(loss["report_id"])["status"] == "open"
    assert desk.decisions(found["report_id"])[-1]["verdict"] == "rejected"
    assert desk.notice(found["report_id"], loss["report_id"]) is None
    with pytest.raises(ValueError, match="already closed"):
        desk.respond_to_offer("maya", offer["id"], "accepted")
    follow_up = desk.submit("maya", "follow_up", loss["report_id"])
    checked, events = run_script(desk, follow_up)
    assert found["report_id"] not in checked["reports"]
    assert any(event["event"] == "Student decision applied" for event in events)


def test_rejecting_a_candidate_sends_to_the_claimant_and_excludes_only_that_pair(desk):
    found = desk.submit("leo", "found", "I found a black backpack with a plain round red keyring.")
    result, _ = run_script(desk, found)
    assert [row["report_id"] for row in result["candidates"]] == ["L-001"]
    desk.record_review(result["thread_id"], "L-001", "rejected")
    desk.record_review(result["thread_id"], "L-001", "rejected")

    desk = Desk(desk.directory)
    assert len(desk.messages("nina")) == 1
    assert "We'll keep looking" in desk.messages("nina")[-1]["text"]
    assert len(desk.messages("leo")) == 2
    assert desk.report("L-001")["status"] == desk.report(found["report_id"])["status"] == "open"
    assert desk.notice(found["report_id"], "L-001") is None

    loss = desk.submit("ada", "lost", "I lost a black backpack with a plain round red keyring.")
    result = list(run_loss(desk, loss))[-1][1]
    assert [row["report_id"] for row in result["candidates"]] == [found["report_id"]]
    desk.record_review(result["thread_id"], found["report_id"], "approved")
    assert desk.report(found["report_id"])["status"] == "pickup_pending"
    assert desk.report("L-001")["status"] == "open"


def test_saved_candidate_cannot_be_reserved_for_two_claimants(desk):
    runs = []
    for owner in ("maya", "ada"):
        loss = desk.submit(owner, "lost", "I lost a white charger, serial CH-65B.")
        runs.append(list(run_loss(desk, loss))[-1][1])
    desk.record_review(runs[0]["thread_id"], "F-010", "approved")
    with pytest.raises(ValueError, match="already decided or unavailable"):
        desk.record_review(runs[1]["thread_id"], "F-010", "approved")
    assert desk.report(runs[1]["report_id"])["status"] == "open"
    assert len(desk.messages("ada")) == 2


def test_two_backpacks_choose_the_distinctive_match_without_reading_attachment(desk):
    desk.submit("ishan", "lost", "I lost a black backpack with a blue rectangular zipper tag.")
    find = desk.submit("leo", "found", "I found a black backpack with a plain round red keyring.",
                       attach("images/red-ring-backpack.jpg"))
    script = Script()
    result, events = run_script(desk, find, script)
    assert result["path"] == "rules"
    assert [row["report_id"] for row in result["candidates"]] == ["L-001"]
    assert not script.calls and result["notice"] is None
    assert any(event["event"] == "Rules match" for event in events)
    assert result["reports"]["L-001"]["label"] == "Black backpack"

    for owner in ("ada", "eli", "rosa"):
        desk.submit(owner, "lost", "I lost a black backpack with a plain round red keyring.")
    another = desk.submit("leo", "found", "I found a black backpack with a plain round red keyring.")
    result, _ = run_script(desk, another, script)
    assert len(result["candidates"]) == 4
    assert not script.calls and result["notice"] is None


def test_ambiguous_follow_up_can_resume_by_report_reference(desk):
    ada_seed = "L-010"
    loss = desk.submit("ada", "lost", "I lost a black backpack with a red fox keychain.")
    with desk.connect() as db:
        db.execute("UPDATE conversation_context SET active_report = NULL WHERE owner = ?", ("ada",))
    count = len(desk.open_losses())
    clarify = desk.submit("ada", "lost", "Can you find it?")
    assert clarify["kind"] == "clarification" and desk.run(clarify["thread_id"]) is None
    assert ada_seed in desk.messages("ada")[-1]["text"]
    assert f'{loss["report_id"]} · Black backpack' in desk.messages("ada")[-1]["text"]
    desk = Desk(desk.directory)
    assert desk.submit("ada", "lost", "The backpack")["kind"] == "clarification"
    reply = desk.submit("ada", "lost", loss["report_id"])
    assert reply["report_id"] == loss["report_id"] and reply["thread_id"] != loss["thread_id"]
    run_script(desk, reply)
    repeated = desk.submit("ada", "lost", "Can you find it?")
    assert repeated["report_id"] == loss["report_id"] and len(desk.open_losses()) == count


def test_reverse_semantic_search_with_no_literal_overlap(desk):
    found = desk.submit("leo", "found", "Backpack.")
    lost = desk.submit("ada", "lost", "Rucksack.")
    script = Script()
    result, events = run_script(desk, lost, script)
    assert result["path"] == "semantic"
    assert result["status"] == "Existing finds for review"
    assert result["candidates"][0]["report_id"] == found["report_id"]
    assert any(message.get("tool_call_id") == "find_found_reports-call" for message in script.calls[-1]["messages"])
    assert any("find_found_reports" in event["detail"] for event in events)
    assert len(script.calls) == 2
    assert all(call["model"] == SEARCH and call["max_tokens"] == 8192 for call in script.calls)


def test_reverse_search_failure_is_not_a_negative_result(desk):
    desk.submit("leo", "found", "A yellow umbrella.")
    loss = desk.submit("ada", "lost", "A silver folding ruler stamped ARC-9.")
    result = list(run_loss(desk, loss))[-1][1]
    assert result["status"] == "Configuration error"
    assert "No match yet" not in desk.messages("ada")[-1]["text"]
    completed, _ = run_script(desk, desk.submit("ada", "lost", "Can you find it?"))
    assert completed["status"] == "No match yet"


def test_generic_wallet_asks_for_a_distinguishing_detail_without_model_calls(desk):
    loss = desk.submit("ada", "lost", "I lost my wallet. It is brown. Have you seen it somewhere?")
    result = list(run_loss(desk, loss))[-1][1]
    assert result["attempts"] == 0
    assert result["status"] == "Insufficient evidence"
    assert [row["report_id"] for row in result["candidates"]] == ["F-012"]
    assert not result["notice"]
    assert "We have a similar brown wallet" in desk.messages("ada")[-1]["text"]

    follow_up = desk.submit("ada", "follow_up", "It has a triangular brass badge.")
    result = list(run_loss(desk, follow_up))[-1][1]
    assert follow_up["report_id"] == loss["report_id"]
    assert result["status"] == "Existing finds for review"
    assert [row["report_id"] for row in result["candidates"]] == ["F-012"]
    assert result["attempts"] == 0


def test_saved_pillow_photos_surface_similar_items_until_a_tag_distinguishes_them(desk):
    class PillowPhoto(Script):
        def __init__(self, tag):
            super().__init__()
            self.tag = tag

        def __call__(self, request):
            if json.loads(request.content)["model"] == VISION:
                call = function_call("submit_observations", {"observations": [
                    {"kind": "category", "feature": "white pillow", "visibility": "visible"},
                    {"kind": "mark", "feature": self.tag, "visibility": "visible"},
                ]})
                return httpx.Response(200, json={"choices": [{"message": call}]})
            return super().__call__(request)

    first = desk.submit("nina", "found", "Hey look what I found on campus.", attach(FRONT))
    analyzed, _ = run_script(desk, first, PillowPhoto("blue triangular tag"))
    assert analyzed["label"] == "White pillow"
    desk = Desk(desk.directory)

    lost = desk.submit("leo", "lost", "Have you seen my pillow, white pillow")
    run = list(run_loss(desk, lost))
    result = run[-1][1]
    assert result["status"] == "Insufficient evidence" and result["attempts"] == 0
    assert result["label"] == "White pillow"
    assert [row["report_id"] for row in result["candidates"]] == [first["report_id"]]
    assert result["candidates"][0]["agreements"][0]["observation_id"] == analyzed["observations"][0]["id"]
    assert any(event["event"] == "Similar item found" for kind, event in run if kind == "event")
    assert "We have a similar white pillow" in desk.messages("leo")[-1]["text"]

    second = desk.submit("maya", "found", "Hey look what I found on campus.", attach(BACK))
    analyzed, _ = run_script(desk, second, PillowPhoto("green rectangular tag"))
    assert analyzed["status"] == "Insufficient evidence" and not analyzed["notice"]
    assert len(desk.messages("leo")) == 2

    recheck = desk.submit("leo", "follow_up", "Can you find it?")
    result = list(run_loss(desk, recheck))[-1][1]
    assert result["status"] == "Insufficient evidence"
    assert result["attempts"] == 0
    assert {row["report_id"] for row in result["candidates"]} == {first["report_id"], second["report_id"]}
    assert "We have 2 similar found reports" in desk.messages("leo")[-1]["text"]

    details = desk.submit("leo", "follow_up", "It has a blue triangular tag.")
    result = list(run_loss(desk, details))[-1][1]
    assert result["status"] == "Existing finds for review" and result["attempts"] == 0
    assert [row["report_id"] for row in result["candidates"]] == [first["report_id"]]


def test_output_limit_without_candidates_leaves_the_search_incomplete(desk):
    class TruncatedAssessment(Script):
        def __call__(self, request):
            options = [entry["function"]["name"] for entry in json.loads(request.content).get("tools", [])]
            if options == ["submit_assessment"]:
                return httpx.Response(200, json={"choices": [
                    {"finish_reason": "length", "message": {"content": None}},
                ]})
            return super().__call__(request)

    unrelated = desk.submit("maya", "lost", "I lost a silver folding ruler stamped ARC-9.")
    result, events = run_script(desk, unrelated, TruncatedAssessment())
    assert result["attempts"] == 2
    assert result["status"] == "Output limit reached"
    assert any(event["event"] == "Output limit reached" for event in events)
    assert not result["candidates"] and not result["notice"]
    assert "could not finish" in desk.messages("maya")[-1]["text"]


def test_rules_reject_an_explicitly_missing_distinctive_feature(desk):
    find = desk.submit("leo", "found", "A black backpack without a plain round red keyring.")
    result, _ = run_script(desk, find)
    assert result["path"] == "semantic"
    assert result["notice"] is None


def test_photo_tool_repair_keeps_the_search_running(desk):
    class BadCrop(Script):
        def __call__(self, request):
            options = [entry["function"]["name"] for entry in json.loads(request.content).get("tools", [])]
            if "get_photo_crop" in options:
                call = function_call("get_photo_crop", {"left": 98, "right": 5, "top": 20, "bottom": 40})
                return httpx.Response(200, json={"choices": [{"message": call}]})
            return super().__call__(request)

    desk.submit("maya", "lost", LOSS_NOTE)
    found = desk.submit("leo", "found", FIND_NOTE, attach(FRONT))
    result, events = run_script(desk, found, BadCrop())
    assert result["notice"]["sent"]
    assert sum(event["event"] == "Photo schema repair" for event in events) == 1
    assert [event["event"] for event in events if event["event"].startswith("Model call")] == [
        "Model call 1 · Choose inventory search terms",
        "Model call 2 · Inspect item photo",
        "Model call 3 · Repair photo observations",
    ]
