"""Local report labels and the strict, source-backed match rules."""

import re

STOP_WORDS = frozenset(
    "a an the i my in at on by near with it this that lost found from of was is".split()
)
COLORS = frozenset(
    "black white red blue green yellow brown orange purple pink silver gray grey turquoise plum".split()
)
ITEM_TYPES = (
    "shoulder bag", "lunch bag", "pencil case", "glasses case", "earbuds case",
    "water bottle", "backpack", "umbrella", "bottle", "notebook", "beanie",
    "calculator", "ruler", "rucksack", "wallet", "keys", "phone", "laptop", "charger",
    "headphones", "glasses", "earbuds", "bracelet", "bag",
)
MARK_TYPES = {"sticker", "keychain", "engraving", "mark"}
MARK_WORDS = {
    "keyring": "keychain", "charm": "keychain", "keychain": "keychain",
    "tag": "tag", "sticker": "sticker", "patch": "patch", "engraving": "engraving",
    "badge": "badge", "mark": "mark",
}
MARK_BOUNDARIES = STOP_WORDS | {
    "and", "or", "but", "has", "hasnt", "have", "without", "no", "not", "called", "wearing", "featuring",
}
NEGATIONS = {"no", "not", "without", "never", "isn", "wasn"}
IDENTIFIER = re.compile(
    r"\b(?:serial(?:\s+(?:number|no\.?))?|asset\s+(?:tag|id)|inventory\s+(?:tag|id)|stamped)"
    r"\s*[:#-]?\s*([a-z0-9]+(?:[-_][a-z0-9]+)*)\b", re.IGNORECASE,
)
REPORT_REFERENCE = re.compile(r"\b[LF]-\d{3,}\b", re.IGNORECASE)


def normalize(text):
    return " ".join(re.findall(r"[a-z0-9]+", text.casefold()))


def words(text):
    return set(normalize(text).split()) - STOP_WORDS


def excerpt_in(quote, source):
    phrase = normalize(quote)
    return bool(phrase) and f" {phrase} " in f" {normalize(source)} "


def item_type(text):
    line = normalize(text)
    return next((kind for kind in ITEM_TYPES if f" {kind} " in f" {line} "), None)


def _photo_item_type(feature):
    tokens = normalize(feature).split()
    if tokens and tokens[0] in {"a", "an", "the"}:
        tokens = tokens[1:]
    if tokens and tokens[0] in COLORS:
        tokens = tokens[1:]
    return " ".join(tokens) or None


def _current_photo_category(report, observations):
    return min(
        (entry for entry in observations if entry["photo_id"] == report["photo_id"]
         and entry["kind"] == "category" and entry["visibility"] == "visible"),
        key=lambda entry: entry["id"], default=None,
    )


def report_label(note, observations=()):
    kind = item_type(note)
    if kind:
        prefix = normalize(note).split(kind, 1)[0].split()
        color = prefix[-1] if prefix and prefix[-1] in COLORS else ""
        return " ".join(filter(None, (color, kind))).capitalize()
    for entry in observations:
        if entry["kind"] == "category" and entry["visibility"] == "visible":
            label = " ".join(re.findall(r"[^\W_]+(?:-[^\W_]+)*", entry["feature"]))
            if label:
                return label[:1].upper() + label[1:]
    return "Unspecified item"


def _features(text):
    tokens = normalize(text).split()
    for index, token in enumerate(tokens):
        if token not in MARK_WORDS:
            continue
        modifiers = []
        for word in reversed(tokens[max(0, index - 5):index]):
            if word in MARK_BOUNDARIES or word in MARK_WORDS:
                break
            modifiers.append(word)
        start = index - len(modifiers)
        distinct = set(modifiers) - {"small", "large", "plain", "shaped", "metal", "plastic", "zipper"}
        if distinct and (len(distinct) >= 2 or not distinct <= COLORS):
            negated = bool(set(tokens[max(0, start - 3):start]) & {"no", "without", "not"})
            yield (MARK_WORDS[token], tuple(sorted(distinct))), " ".join(tokens[start:index + 1]), negated


def _evidence(report, observations):
    serials = {}
    for match in IDENTIFIER.finditer(report["note"]):
        value = match[1]
        if any(character.isdigit() for character in value) and not REPORT_REFERENCE.fullmatch(value):
            serials[normalize(value)] = (match[0], None)
    marks = {}
    excluded = set()
    for key, quote, negated in _features(report["note"]):
        if negated:
            excluded.add(key)
        else:
            marks[key] = (quote, None)
    kind = item_type(report["note"])
    if not kind and (category := _current_photo_category(report, observations)):
        kind = _photo_item_type(category["feature"])
    for row in observations:
        if row["visibility"] != "visible":
            continue
        if kind is None and row["kind"] == "category":
            kind = _photo_item_type(row["feature"])
        if row["kind"] in MARK_TYPES:
            for key, quote, negated in _features(row["feature"]):
                if not negated:
                    marks[key] = (quote, row["id"])
    return kind, serials, marks, excluded


def _compatible(first, second):
    return first == second or (first, second) in {
        ("bag", "backpack"), ("backpack", "bag"), ("bag", "shoulder bag"),
        ("shoulder bag", "bag"), ("bottle", "water bottle"), ("water bottle", "bottle"),
    }


def strong_agreement(lost, found, observations):
    """Return one verifiable comparison for an eligible pair."""
    lost_type, lost_ids, lost_marks, lost_excluded = _evidence(lost, observations.get(lost["id"], []))
    found_type, found_ids, found_marks, found_excluded = _evidence(found, observations.get(found["id"], []))
    if not lost_type and found_type and excerpt_in(found_type, lost["note"]) and not words(lost["note"]) & NEGATIONS:
        lost_type = found_type
    if not found_type and lost_type and excerpt_in(lost_type, found["note"]) and not words(found["note"]) & NEGATIONS:
        found_type = lost_type
    if lost_marks.keys() & found_excluded or found_marks.keys() & lost_excluded:
        return None
    if lost_type and found_type and not _compatible(lost_type, found_type):
        return None
    shared_ids = lost_ids.keys() & found_ids.keys()
    if lost_ids and found_ids and not shared_ids:
        return None
    shared_marks = lost_marks.keys() & found_marks.keys()
    for kind in MARK_WORDS.values():
        known_lost = {key for key in lost_marks if key[0] == kind}
        known_found = {key for key in found_marks if key[0] == kind}
        if known_lost and known_found and not known_lost & known_found:
            return None
    if shared_marks and lost_type and found_type:
        key = min(shared_marks)
        left, right = lost_marks[key], found_marks[key]
    elif shared_ids:
        key = min(shared_ids)
        left, right = lost_ids[key], found_ids[key]
    else:
        return None
    return {"lost_excerpt": left[0], "lost_observation_id": left[1],
            "found_excerpt": right[0], "observation_id": right[1]}


def _description_source(report, observations):
    if not report["photo_id"]:
        return report["note"], None, item_type(report["note"])
    if entry := _current_photo_category(report, observations):
        return entry["feature"], entry["id"], _photo_item_type(entry["feature"])
    # A photo that has yet to be inspected may contain distinguishing evidence.
    return "", None, None


def similar_agreement(lost, found, observations):
    """Compare a literal item category and color using text or accepted photo evidence."""
    lost_observations = observations.get(lost["id"], [])
    found_observations = observations.get(found["id"], [])
    _, lost_ids, lost_marks, lost_excluded = _evidence(lost, lost_observations)
    _, found_ids, found_marks, found_excluded = _evidence(found, found_observations)
    if lost_excluded or found_excluded or (words(lost["note"]) | words(found["note"])) & NEGATIONS:
        return None
    if (lost_ids or lost_marks) and (found_ids or found_marks):
        return None

    lost_text, lost_photo, lost_type = _description_source(lost, lost_observations)
    found_text, found_photo, found_type = _description_source(found, found_observations)
    kind = lost_type or found_type
    if not kind or (lost_type and found_type and lost_type != found_type):
        return None
    if not excerpt_in(kind, lost_text) or not excerpt_in(kind, found_text):
        return None
    colors = words(lost_text) & COLORS
    if len(colors) != 1 or colors != words(found_text) & COLORS:
        return None

    color, = colors
    if not all(any(excerpt_in(phrase, text) for phrase in (f"{color} {kind}", f"it is {color}", f"it's {color}"))
               for text in (lost_text, found_text)):
        return None
    return [
        {"lost_excerpt": phrase, "lost_observation_id": lost_photo,
         "found_excerpt": phrase, "observation_id": found_photo}
        for phrase in (kind, color)
    ]
