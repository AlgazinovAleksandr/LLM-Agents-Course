"""The desk's reports, conversations, and photo evidence."""

import io
import json
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError

from matching import REPORT_REFERENCE, report_label

DATA = Path(__file__).with_name("data")
MAX_UPLOAD = 8 * 1024 * 1024
FOLLOW_UP = re.compile(
    r"^(?:can you|could you|would you|please (?:check|look|find|search)|any update|"
    r"check again|look again|find it|new photo|it has|it was|it's|here is another)\b", re.IGNORECASE,
)
RECHECK = re.compile(
    r"(?:can you|could you|would you) (?:find|check|look for) it(?: again)?[?!. ]*|"
    r"(?:any update|check again|find it)[?!. ]*", re.IGNORECASE,
)
NEW_REPORT_TEXT = re.compile(r"^(?:i |we )?(?:lost|found)\b", re.IGNORECASE)
REVIEW_MESSAGES = {
    "evidence_requested": "Can you describe a distinctive mark or feature, or attach a photo? Use Follow up and include this report reference.",
    "approved": "We think we found your item. Is this yours?",
    "rejected": "The item we reviewed did not match your report. We'll keep looking.",
}
REVIEWABLE_RESULTS = {"Existing finds for review", "Shortlist ready", "Insufficient evidence"}


def labeled(row):
    row = dict(row)
    row["label"] = row.get("label") or report_label(row["note"])
    return row


def prepare_photo(data):
    if not data or len(data) > MAX_UPLOAD:
        raise ValueError("Choose a JPEG, PNG, or WebP photo under 8 MB.")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as source:
            if source.width * source.height > 20_000_000:
                raise ValueError("The photo is too large. Choose an image under 20 megapixels.")
            photo = ImageOps.exif_transpose(source).convert("RGB")
            photo.thumbnail((1280, 1280))
            output = io.BytesIO()
            photo.save(output, format="JPEG", quality=88)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise ValueError("Choose a valid JPEG, PNG, or WebP photo.") from None


class Desk:
    def __init__(self, directory, data_dir=DATA):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db = self.directory / "desk.sqlite3"
        self._active_threads = set()
        self._thread_lock = Lock()
        self.data_dir = Path(data_dir)
        self.fixtures = json.loads((self.data_dir / "cases.json").read_text())
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS reports (
                    id TEXT PRIMARY KEY, kind TEXT NOT NULL, owner TEXT NOT NULL,
                    note TEXT NOT NULL, photo_id TEXT, status TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS photos (
                    id TEXT PRIMARY KEY, body BLOB NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, speaker TEXT NOT NULL,
                    text TEXT NOT NULL, report_id TEXT NOT NULL, photo_id TEXT,
                    event_key TEXT UNIQUE NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS submissions (
                    thread_id TEXT PRIMARY KEY, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runs (
                    thread_id TEXT PRIMARY KEY, owner TEXT NOT NULL,
                    result TEXT NOT NULL, events TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS conversation_context (
                    owner TEXT PRIMARY KEY, active_report TEXT, clarification TEXT
                );
                CREATE TABLE IF NOT EXISTS staff_reviews (
                    id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, found_id TEXT NOT NULL, lost_id TEXT NOT NULL,
                    verdict TEXT NOT NULL, reason TEXT NOT NULL, decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (thread_id, found_id, lost_id, verdict)
                );
                CREATE UNIQUE INDEX IF NOT EXISTS staff_reviews_one_decision
                    ON staff_reviews(found_id, lost_id) WHERE verdict IN ('approved', 'rejected');
                CREATE TABLE IF NOT EXISTS offer_responses (
                    review_id TEXT PRIMARY KEY,
                    response TEXT NOT NULL CHECK (response IN ('accepted', 'declined')),
                    responded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS messages_owner ON messages(owner, id);
            """)
            db.execute("BEGIN IMMEDIATE")
            if not any(row["name"] == "label" for row in db.execute("PRAGMA table_info(reports)")):
                db.execute("ALTER TABLE reports ADD COLUMN label TEXT")
            for report in self.fixtures["reports"]:
                photo_id = None
                if photo := report.get("photo"):
                    photo_id = f'{report["id"]}-photo'
                    db.execute("INSERT OR IGNORE INTO photos(id, body) VALUES (?, ?)",
                               (photo_id, (self.data_dir / photo).read_bytes()))
                db.execute(
                    """INSERT OR IGNORE INTO reports(id, kind, owner, note, photo_id, status)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (report["id"], report["kind"], report["owner"], report["note"],
                     photo_id, report["status"]),
                )
            db.executemany(
                """INSERT OR IGNORE INTO staff_reviews(id, thread_id, found_id, lost_id, verdict, reason, decided_at)
                   VALUES (:id, '', :found_id, :lost_id, :verdict, :reason, :decided_at)""",
                self.fixtures["decisions"],
            )
            self._restore_photo_labels(db)

    @staticmethod
    def _restore_photo_labels(db):
        rows = db.execute("""
            SELECT thread_id, result FROM runs
            WHERE json_extract(result, '$.label') = 'Unspecified item'
              AND json_array_length(result, '$.observations') > 0
            ORDER BY rowid DESC
        """).fetchall()
        for row in rows:
            result = json.loads(row["result"])
            reference = result["report_id"]
            photo_id = result["photo_id"]
            observations = [item for item in result["observations"]
                            if item["report_id"] == reference and item["photo_id"] == photo_id]
            label = report_label("", observations)
            if label == "Unspecified item":
                continue

            result["label"] = label
            db.execute("UPDATE runs SET result = ? WHERE thread_id = ?",
                       (json.dumps(result), row["thread_id"]))
            db.execute("""UPDATE reports SET label = ? WHERE id = ? AND photo_id = ?
                          AND (label IS NULL OR label = 'Unspecified item')""",
                       (label, reference, photo_id))
            prefix = f"{reference} · Unspecified item."
            db.execute("""UPDATE messages SET text = ? || substr(text, ?)
                          WHERE event_key = ? AND substr(text, 1, ?) = ?""",
                       (f"{reference} · {label}.", len(prefix) + 1,
                        f'{row["thread_id"]}:ack', len(prefix), prefix))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.db, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def photo(self, photo_id):
        with self.connect() as db:
            row = db.execute("SELECT body, created_at FROM photos WHERE id = ?",
                             (photo_id,)).fetchone()
        return dict(row) if row else None

    @contextmanager
    def claim_thread(self, thread_id):
        with self._thread_lock:
            claimed = thread_id not in self._active_threads
            if claimed:
                self._active_threads.add(thread_id)
        try:
            yield claimed
        finally:
            if claimed:
                with self._thread_lock:
                    self._active_threads.remove(thread_id)

    def report(self, report_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM reports WHERE id = ?", (report_id,)).fetchone()
        return labeled(row) if row else None

    def open_reports(self, kind):
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM reports WHERE kind = ? AND status = 'open' ORDER BY id", (kind,)
            ).fetchall()
        return [labeled(row) for row in rows]

    def open_losses(self):
        return self.open_reports("lost")

    def available_finds(self):
        return self.open_reports("found")

    def update_label(self, report_id, label):
        if label == "Unspecified item":
            return
        with self.connect() as db:
            db.execute("UPDATE reports SET label = ? WHERE id = ?", (label, report_id))

    def decisions(self, report_id):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                """SELECT review.id, review.found_id, review.lost_id,
                          CASE WHEN answer.response = 'declined' THEN 'rejected' ELSE review.verdict END AS verdict,
                          COALESCE(answer.responded_at, review.decided_at) AS decided_at,
                          answer.response AS student_response,
                          CASE WHEN answer.response = 'declined' THEN 'The student declined the item.'
                               ELSE review.reason END AS reason
                   FROM staff_reviews review LEFT JOIN offer_responses answer ON answer.review_id = review.id
                   WHERE review.found_id = ? AND review.verdict IN ('approved', 'rejected')
                   ORDER BY review.rowid""",
                (report_id,),
            )]

    def review_state(self, thread_id, found_id, lost_id):
        with self.connect() as db:
            return self._review_state(db, thread_id, found_id, lost_id)

    @staticmethod
    def _review_state(db, thread_id, found_id, lost_id):
        decision = db.execute(
            """SELECT review.verdict, answer.response, offer.id AS offer_id
               FROM staff_reviews review
               LEFT JOIN offer_responses answer ON answer.review_id = review.id
               LEFT JOIN messages offer ON offer.event_key = 'offer:' || review.id
               WHERE review.found_id = ? AND review.lost_id = ?
               AND (review.verdict IN ('approved', 'rejected') OR review.thread_id = ?)
               ORDER BY review.rowid DESC LIMIT 1""",
            (found_id, lost_id, thread_id),
        ).fetchone()
        if decision and decision["verdict"] == "approved":
            if decision["response"] == "accepted":
                return "returned"
            if decision["response"] == "declined":
                return "declined"
            return "awaiting_confirmation" if decision["offer_id"] else "approved"
        if decision and decision["verdict"] == "rejected":
            return "rejected"
        opened = db.execute(
            """SELECT COUNT(*) FROM reports WHERE status = 'open'
               AND ((id = ? AND kind = 'found') OR (id = ? AND kind = 'lost'))""",
            (found_id, lost_id),
        ).fetchone()[0]
        if opened != 2:
            return "unavailable"
        return decision["verdict"] if decision else "pending"

    def record_review(self, thread_id, candidate_id, verdict):
        if verdict not in REVIEW_MESSAGES:
            raise ValueError("Choose a review action.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT result FROM runs WHERE thread_id = ?", (thread_id,)).fetchone()
            result = json.loads(row["result"]) if row else {}
            if (result.get("status") not in REVIEWABLE_RESULTS
                    or not any(item["report_id"] == candidate_id for item in result.get("candidates", []))):
                raise ValueError("Choose a candidate from a completed investigation.")
            found_id = result.get("found_id", candidate_id)
            lost_id = result.get("lost_id", candidate_id)
            status = self._review_state(db, thread_id, found_id, lost_id)
            if status == verdict or (verdict == "approved" and status in {"awaiting_confirmation", "returned"}):
                return
            if status not in {"pending", "evidence_requested"}:
                raise ValueError("This pair is already decided or unavailable.")

            decision_id = f"D-{uuid4().hex}"
            db.execute(
                """INSERT INTO staff_reviews(id, thread_id, found_id, lost_id, verdict, reason)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (decision_id, thread_id, found_id, lost_id, verdict, "Campus desk review"),
            )
            text = f"{lost_id} · {REVIEW_MESSAGES[verdict]}"
            photo_id = None
            event_key = f"review:{decision_id}"
            if verdict == "approved":
                db.execute("UPDATE reports SET status = 'pickup_pending' WHERE id IN (?, ?)", (found_id, lost_id))
                found = db.execute("SELECT note, photo_id FROM reports WHERE id = ?", (found_id,)).fetchone()
                text += f"\n\n{found['note']}"
                photo_id = found["photo_id"]
                event_key = f"offer:{decision_id}"
            lost = db.execute("SELECT owner FROM reports WHERE id = ?", (lost_id,)).fetchone()
            self._message(db, lost["owner"], "desk", text, lost_id, photo_id, event_key)

    def respond_to_offer(self, owner, message_id, response):
        outcomes = {
            "accepted": ("returned", "Thanks for confirming. Your item is marked returned and your report is closed."),
            "declined": ("open", "Thanks for letting us know. We'll keep looking for your item."),
        }
        if response not in outcomes:
            raise ValueError("Choose a response to the offer.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            offer = db.execute(
                """SELECT review.id, review.found_id, review.lost_id,
                          lost.status AS loss_status, found.status AS find_status, answer.response
                   FROM messages message JOIN staff_reviews review ON message.event_key = 'offer:' || review.id
                   JOIN reports lost ON lost.id = review.lost_id
                   JOIN reports found ON found.id = review.found_id
                   LEFT JOIN offer_responses answer ON answer.review_id = review.id
                   WHERE message.id = ? AND message.owner = ? AND lost.owner = ? AND review.verdict = 'approved'""",
                (message_id, owner, owner),
            ).fetchone()
            if not offer:
                raise ValueError("This conversation has no offer with that reference.")
            if offer["response"] == response:
                return
            if offer["response"] or offer["loss_status"] != "pickup_pending" or offer["find_status"] != "pickup_pending":
                raise ValueError("This offer has already closed.")

            status, reply = outcomes[response]
            db.execute("INSERT INTO offer_responses(review_id, response) VALUES (?, ?)", (offer["id"], response))
            db.execute("UPDATE reports SET status = ? WHERE id IN (?, ?)", (status, offer["found_id"], offer["lost_id"]))
            lost_id = offer["lost_id"]
            self._message(db, owner, "desk", f"{lost_id} · {reply}", lost_id, None, f'offer-response:{offer["id"]}')

    def submit(self, owner, kind, note, photo=None, thread_id=None):
        note = note.strip()
        if owner not in self.fixtures["people"] or kind not in {"lost", "found", "follow_up"}:
            raise ValueError("Select a student and a report type.")
        if not note or len(note) > 1000:
            raise ValueError("Write a note of 1 to 1,000 characters.")
        references = set(REPORT_REFERENCE.findall(note.upper()))
        if len(references) > 1:
            raise ValueError("Choose a single report reference.")
        if note.casefold().startswith("new photo") and photo is None:
            raise ValueError("Attach the new photo to your follow-up.")
        body = prepare_photo(photo) if photo is not None else None
        thread_id = thread_id or uuid4().hex
        photo_id = f"P-{thread_id}" if body is not None else None
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT payload FROM submissions WHERE thread_id = ?",
                             (thread_id,)).fetchone()
            if old:
                return json.loads(old["payload"])
            if photo_id:
                db.execute("INSERT INTO photos(id, body) VALUES (?, ?)", (photo_id, body))

            context = db.execute("SELECT * FROM conversation_context WHERE owner = ?", (owner,)).fetchone()
            waiting = bool(context and context["clarification"])
            follow_up = bool(references or kind == "follow_up" or FOLLOW_UP.match(note)
                             or (waiting and not NEW_REPORT_TEXT.match(note)))
            if follow_up:
                row, pending, offered = self._follow_up_target(db, owner, references, context)
                if row is None:
                    return self._ask_which_report(db, owner, thread_id, note, photo_id, offered, pending)
                report_id, kind = row["id"], row["kind"]
                current_photo = photo_id or pending.get("photo_id") or row["photo_id"]
                additional = pending.get("note", note)
                report_note = row["note"]
                if (not REPORT_REFERENCE.fullmatch(additional) and not RECHECK.fullmatch(additional)
                        and not additional.casefold().startswith("new photo")):
                    report_note += f"\nFollow-up: {additional}"
                if report_note != row["note"] or current_photo != row["photo_id"]:
                    db.execute("UPDATE reports SET note = ?, photo_id = ? WHERE id = ?",
                               (report_note, current_photo, report_id))
                    if report_note != row["note"] and report_label(report_note) != "Unspecified item":
                        db.execute("UPDATE reports SET label = NULL WHERE id = ?", (report_id,))
            else:
                prefix = "L" if kind == "lost" else "F"
                number = db.execute(
                    "SELECT MAX(CAST(SUBSTR(id, 3) AS INTEGER)) FROM reports WHERE kind = ?",
                    (kind,),
                ).fetchone()[0] or 0
                report_id = f"{prefix}-{number + 1:03d}"
                report_note, current_photo = note, photo_id
                db.execute(
                    """INSERT INTO reports(id, kind, owner, note, photo_id, status)
                       VALUES (?, ?, ?, ?, ?, 'open')""",
                    (report_id, kind, owner, note, photo_id),
                )

            db.execute(
                """INSERT INTO conversation_context(owner, active_report) VALUES (?, ?)
                   ON CONFLICT(owner) DO UPDATE SET active_report = excluded.active_report, clarification = NULL""",
                (owner, report_id),
            )
            payload = {
                "thread_id": thread_id, "owner": owner, "kind": kind, "report_id": report_id,
                "note": report_note, "photo_id": current_photo, "follow_up": follow_up,
            }
            db.execute("INSERT INTO submissions VALUES (?, ?)", (thread_id, json.dumps(payload)))
            self._message(db, owner, "student", note, report_id, photo_id, f"{thread_id}:intake")
            return payload

    @staticmethod
    def _follow_up_target(db, owner, references, context):
        offered = db.execute(
            "SELECT * FROM reports WHERE owner = ? AND status = 'open' ORDER BY id", (owner,),
        ).fetchall()
        pending = json.loads(context["clarification"]) if context and context["clarification"] else {}
        if references:
            reference = next(iter(references))
            if pending and reference not in pending["choices"]:
                raise ValueError("Choose one of the reports offered in this conversation.")
            row = db.execute("SELECT * FROM reports WHERE id = ? AND owner = ?", (reference, owner)).fetchone()
            if not row:
                raise ValueError("This student has no report with that reference.")
            if row["status"] == "pickup_pending":
                raise ValueError("This item is on hold. Check the desk message in this conversation.")
            if row["status"] == "returned":
                raise ValueError("This item has been marked returned.")
            return row, pending, offered
        active = context["active_report"] if context else None
        if not pending:
            for row in offered:
                if row["id"] == active or len(offered) == 1:
                    return row, pending, offered
        if not offered:
            raise ValueError("Start by reporting a lost or found item.")
        return None, pending, offered

    def _ask_which_report(self, db, owner, thread_id, note, photo_id, offered, pending):
        choices = [labeled(row) for row in offered]
        context = {"note": pending.get("note", note), "photo_id": photo_id or pending.get("photo_id"),
                   "choices": [row["id"] for row in choices]}
        db.execute(
            """INSERT INTO conversation_context(owner, clarification) VALUES (?, ?)
               ON CONFLICT(owner) DO UPDATE SET active_report = NULL, clarification = excluded.clarification""",
            (owner, json.dumps(context)),
        )
        display = ", ".join(f'{row["id"]} · {row["label"]}' for row in choices)
        self._message(db, owner, "student", note, "", photo_id, f"{thread_id}:intake")
        self._message(db, owner, "desk", f"Which report should I check? Reply with its reference. {display}",
                      "", None, f"{thread_id}:clarify")
        payload = {"kind": "clarification", "thread_id": thread_id, "owner": owner}
        db.execute("INSERT INTO submissions VALUES (?, ?)", (thread_id, json.dumps(payload)))
        return payload

    def pending_loss(self, owner):
        with self.connect() as db:
            row = db.execute(
                """SELECT s.payload FROM submissions s LEFT JOIN runs r USING (thread_id)
                   WHERE r.thread_id IS NULL AND json_extract(s.payload, '$.owner') = ?
                   AND json_extract(s.payload, '$.kind') = 'lost' ORDER BY s.rowid LIMIT 1""",
                (owner,),
            ).fetchone()
        return json.loads(row["payload"]) if row else None

    def finish_search(self, submission, result, events):
        thread_id = submission["thread_id"]
        owner = submission["owner"]
        reference = submission["report_id"]
        count = result["checked_count"]
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM runs WHERE thread_id = ?", (thread_id,)).fetchone()
            if existing:
                return self._run(existing)
            notified = db.execute(
                "SELECT 1 FROM messages WHERE report_id = ? AND event_key LIKE 'notice:%'", (reference,),
            ).fetchone()
            status = result["status"]
            if status not in {"No match yet", "Existing finds for review", "Shortlist ready", "Insufficient evidence"}:
                reply = "The desk could not finish checking the inventory and will review your report."
            elif notified:
                reply = "A possible match is already in your conversation. The desk will check it."
            elif status == "Insufficient evidence":
                reply = "Can you share a distinguishing detail, such as a tag or mark, or attach a photo?"
                candidates = result["candidates"]
                if submission["kind"] == "lost" and len(candidates) == 1:
                    candidate = result["reports"][candidates[0]["report_id"]]
                    item = candidate["label"].lower()
                    if item == "unspecified item":
                        item = "item"
                    reply = f"We have a similar {item}. " + reply
                elif submission["kind"] == "lost" and candidates:
                    reply = f"We have {len(candidates)} similar found reports. " + reply
            elif submission["kind"] == "found" and result["candidates"]:
                reply = "The desk will review possible matches for this find."
            elif result["candidates"]:
                reply = "The desk will review a possible existing find. Please check with the campus desk."
            elif count == 0:
                inventory = "found reports" if submission["kind"] == "lost" else "lost reports"
                reply = f"The desk checked the inventory. There are no open {inventory}. No match yet."
            else:
                reply = f"The desk checked {count} report(s). No match yet."
            if not notified and status == "No match yet" and submission["kind"] == "lost":
                reply += " We'll message you here if a possible match turns up."
            report = db.execute("SELECT status FROM reports WHERE id = ?", (reference,)).fetchone()
            if report["status"] not in {"pickup_pending", "returned"}:
                label = result["label"]
                self._message(db, owner, "desk", f"{reference} · {label}. {reply}", reference, None, f"{thread_id}:ack")
            db.execute("INSERT INTO runs(thread_id, owner, result, events) VALUES (?, ?, ?, ?)",
                       (thread_id, owner, json.dumps(result), json.dumps(events)))
        return {"result": result, "events": events}

    @staticmethod
    def _message(db, owner, speaker, text, report_id, photo_id, event_key):
        db.execute(
            """INSERT INTO messages(owner, speaker, text, report_id, photo_id, event_key)
               VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(event_key) DO NOTHING""",
            (owner, speaker, text, report_id, photo_id, event_key),
        )
        return db.execute("SELECT id FROM messages WHERE event_key = ?", (event_key,)).fetchone()["id"]

    def notice(self, found_id, lost_id):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if self._review_state(db, "", found_id, lost_id) != "pending":
                return None
            row = db.execute(
                "SELECT owner FROM reports WHERE id = ? AND kind = 'lost' AND status = 'open'",
                (lost_id,),
            ).fetchone()
            if row is None:
                return None
            key = f"notice:{found_id}:{lost_id}"
            existing = db.execute("SELECT id FROM messages WHERE event_key = ?", (key,)).fetchone()
            if existing:
                return existing["id"], False
            text = f"We found a possible match for {lost_id}. Please check with the lost-and-found desk."
            return self._message(db, row["owner"], "desk", text, lost_id, None, key), True

    def messages(self, owner):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                """SELECT message.*, answer.response AS offer_response
                   FROM messages message LEFT JOIN offer_responses answer
                   ON message.event_key = 'offer:' || answer.review_id
                   WHERE message.owner = ? ORDER BY message.id""",
                (owner,),
            )]

    def conversations(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                """SELECT m.* FROM messages m
                   JOIN (SELECT MAX(id) AS id FROM messages GROUP BY owner) latest USING (id)
                   ORDER BY m.id DESC"""
            )]

    def latest_run(self):
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs ORDER BY rowid DESC LIMIT 1").fetchone()
        return self._run(row)

    def run(self, thread_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs WHERE thread_id = ?", (thread_id,)).fetchone()
        return self._run(row)

    @staticmethod
    def _run(row):
        if row:
            return {**dict(row), "result": json.loads(row["result"]), "events": json.loads(row["events"])}
        return None
