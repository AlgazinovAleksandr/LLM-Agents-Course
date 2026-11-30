"""Offline model responses for the classroom walkthrough and graph checks."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from agents import run_search
from openrouter import BASE_URL, VISION, OpenRouter
from storage import DATA, Desk

LOSS_NOTE = "I lost my black bag with a red fox keychain near the library."
FIND_NOTE = "I found a black bag in the library."
FRONT = "images/fox-bag-front.jpg"
BACK = "images/fox-bag-back.jpg"


def attach(path):
    return (DATA / path).read_bytes()


def function_call(name, arguments):
    return {
        "role": "assistant",
        "tool_calls": [{"id": name + "-call", "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments)}}],
    }


def agreement(found, lost, observation_id=None):
    return {"found_excerpt": found, "lost_excerpt": lost, "observation_id": observation_id, "lost_observation_id": None}


class Script:
    def __init__(self, view="front", use_crop=False, invalid_rank=False):
        self.view = view
        self.use_crop = use_crop
        self.invalid_rank = invalid_rank
        self.calls = []

    def __call__(self, request):
        body = json.loads(request.content)
        self.calls.append(body)
        options = [entry["function"]["name"] for entry in body.get("tools", [])]
        if body["model"] == VISION:
            if self.use_crop and "get_photo_crop" in options:
                response = function_call("get_photo_crop", {
                    "left": 10, "top": 30, "right": 70, "bottom": 95,
                })
            else:
                item = "plain round red keyring" if self.view == "lookalike" else "red fox keychain"
                response = function_call("submit_observations", {
                    "observations": [
                        {"kind": "category", "feature": "black bag", "visibility": "visible"},
                        {"kind": "keychain", "feature": item,
                         "visibility": "obscured" if self.view == "back" else "visible"},
                    ],
                })
        elif options == ["submit_assessment"]:
            response = function_call("submit_assessment", self.rank(body))
        elif options in (["find_lost_reports"], ["find_found_reports"]):
            response = function_call(options[0], {
                "category": "bag", "keywords": ["black", "backpack"], "location": "library",
            })
        else:
            raise AssertionError(body)
        return httpx.Response(200, json={"choices": [{"message": response}]})

    def rank(self, body):
        context = json.loads(next(entry["content"] for entry in reversed(body["messages"])
                                  if entry["role"] == "user" and entry["content"].startswith('{"initiating_report"')))
        initiating = context["initiating_report"]
        reports = context["opposite_reports"]
        raw = initiating["unseen_photo_id"]
        if raw:
            return {"candidates": [], "insufficient_evidence": True, "requested_photo_id": raw}
        if self.invalid_rank:
            return {"candidates": [{"report_id": "L-999", "agreements": [], "conflicts": []}],
                    "insufficient_evidence": False, "requested_photo_id": None}
        candidates = []
        strong = False
        for report in reports:
            lost, found = (initiating, report) if initiating["kind"] == "lost" else (report, initiating)
            visible = {row["feature"]: row["id"] for row in found["observations"] if row["visibility"] == "visible"}
            for feature in ("red fox keychain", "plain round red keyring"):
                if feature in lost["note"].lower() and feature in visible:
                    candidates.insert(0, {"report_id": report["id"], "conflicts": [],
                                          "agreements": [agreement(feature, feature, visible[feature])]})
                    strong = True
                    break
            else:
                if "black" in lost["note"].lower() and "black" in found["note"].lower():
                    candidates.append({"report_id": report["id"], "conflicts": [],
                                       "agreements": [agreement("black", "black")]})
                elif "rucksack" in lost["note"].lower() and "backpack" in found["note"].lower():
                    candidates.append({"report_id": report["id"], "conflicts": [],
                                       "agreements": [agreement("backpack", "rucksack")]})
                    strong = True
        return {"candidates": candidates[:3], "insufficient_evidence": bool(candidates) and not strong,
                "requested_photo_id": None}


def run_script(desk, submission, script=None, budget=None):
    script = script or Script()
    with httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(script)) as client:
        pairs = list(run_search(desk, OpenRouter(client, [(1, "fixture-key")]), submission, budget))
    assert pairs[-1][0] == "result"
    return pairs[-1][1], [entry for label, entry in pairs if label == "event"]


def record_walkthrough(target):
    with TemporaryDirectory() as directory:
        desk = Desk(directory)
        steps = []
        photos = {f'{row["id"]}-photo': row["photo"] for row in desk.fixtures["reports"] if row.get("photo")}

        def snapshot(label, result=None, events=()):
            steps.append({
                "label": label, "result": result, "events": list(events),
                "conversations": desk.conversations(),
                "messages": {person: desk.messages(person) for person in desk.fixtures["people"]},
            })

        snapshot("1 · Open the desk")
        loss = desk.submit("maya", "lost", LOSS_NOTE, thread_id="walkthrough-loss")
        result, events = run_script(desk, loss)
        snapshot("2 · Maya reports a loss", result, events)
        first = desk.submit("leo", "found", FIND_NOTE, attach(FRONT), thread_id="walkthrough-find")
        photos[first["photo_id"]] = FRONT
        result, events = run_script(desk, first, Script(use_crop=True))
        assert result["notice"]["sent"]
        snapshot("3 · Leo reports a find, Maya gets a notice", result, events)

        desk = Desk(directory)
        second = desk.submit("leo", "found", f'New photo for {first["report_id"]}', attach(BACK),
                             thread_id="walkthrough-follow-up")
        photos[second["photo_id"]] = BACK
        result, events = run_script(desk, second, Script(view="back"))
        assert result["historical"] and not result["notice"]["sent"]
        snapshot("4 · After restart, the graph recalls the first photo", result, events)
        target.write_text(json.dumps({
            "label": "Replay · Offline walkthrough with scripted model responses",
            "photos": photos, "steps": steps,
        }, indent=2) + "\n")


if __name__ == "__main__":
    record_walkthrough(Path(DATA) / "replay.json")
