# Campus Lost & Found

Lecture 09 seminar demo for the LLM Agents course. Report a missing item in one student conversation, report a found item in another, and watch the campus desk send a possible-match notice to the first student when the evidence supports it.

![The ten seeded items and two views of the same black shoulder bag](data/images/inventory.jpg)

## Run

From this directory, copy the example settings and start Compose.

```bash
test -f .env || cp .env.example .env
docker compose up --build
```

Open [http://127.0.0.1:8502](http://127.0.0.1:8502). Compose forwards port `8502` on your computer to port `8501` inside the container. The Streamlit startup log reports the container port.

**Replay** works with empty keys. It plays back a classroom run recorded against OpenRouter. To enable **Live**, set `OPENROUTER_API_KEY` in this directory's `.env` before starting Compose. One key is enough.

The first build with the new `classroom-data` volume starts with the bundled reports and empty conversations. Earlier test runs used the separate `desk-data` volume.

To stop the app and keep its data, use `docker compose down`. To start another fresh classroom session, use `docker compose down -v` and start again. This removes the classroom conversations, uploaded photos, and memory, and the next Live session loads the bundled reports.

| Setting | Purpose |
|---|---|
| `OPENROUTER_API_KEY` | Primary credential for Live. |
| `OPENROUTER_API_KEY_2`, `OPENROUTER_API_KEY_3` | Optional backup credentials for a key-specific authentication error. OpenRouter applies the free quota at account level. |
| `VISION_MODEL_NAME` | Photo agent model. Defaults to `nvidia/nemotron-3.5-super-vl:free`. |
| `SEARCH_MODEL_NAME` | Search agent model. Defaults to `nvidia/nemotron-3-ultra-550b-a55b:free`. |
| `LOST_FOUND_STORAGE_DIR` | Optional writable directory for local state. Defaults to `storage/` inside the demo, which Compose mounts as a named volume. |

The photo agent produces typed observations from images. The search agent calls inventory tools and submits a structured shortlist when further comparison is needed. The app validates both outputs locally. Search completions have an 8,192-token output cap. A run has a shared budget of eight completion attempts, six read or crop calls, and 240 seconds, with a timeout of up to 120 seconds per model request. Automated tests use scripted responses. [Photo model](https://openrouter.ai/nvidia/nemotron-3.5-super-vl:free) · [Search model](https://openrouter.ai/nvidia/nemotron-3-ultra-550b-a55b:free)

## Classroom walkthrough

Select a student persona in the sidebar and send reports by hand. The selector represents fictional students in a local classroom simulation. Each student can use `Report lost`, `Report found`, or `Follow up` and attach an uploaded or bundled photo. `Can you find it?` also works with the active report in the conversation. When prompted for clarification, reply with one of the displayed references. The desk starts with ten open losses and three unrelated open finds, a charger, keys, and a wallet. Both lists show short labels beside report references.

For a quick rules example, send `I lost a white charger, serial CH-65B.` as any student. The desk shows `Existing finds for review` with `F-010` and zero model requests.

For a case with incomplete evidence, report `I lost my wallet. It is brown.` The rules show the similar found wallet and the desk asks for a distinguishing detail. Choose **Follow up** and send `It has a triangular brass badge.` to match `F-012` on the rules path. Both searches complete with zero model calls.

1. As **Maya**, select **Report lost** and send `I lost my black bag with a red fox keychain near the library.` The trace shows the three found reports and the semantic search. After a completed check with no suitable candidate, her chat shows `No match yet` and the desk keeps the report open.
2. In another browser tab, select **Leo**, choose **Report found**, and send `I found a black bag in the library.` Attach **Fox bag - keychain visible**. Follow the desk trace. When the photo provides a distinctive match, Maya's open chat displays `We found a possible match`. The notice leaves her report open for verification.
3. Run `docker compose restart`. As **Leo**, send `New photo for F-014`, using the reference from step 2. Attach **Fox bag - rear view**. The fresh graph thread retrieves the earlier observation by report reference and matches it on the rules path. The candidate card identifies the first photo as historical evidence. Maya's chat retains one notice for that pair.
4. To compare the result with a clean memory scope, submit the rear photo as a **new** found report. The keychain is hidden in that view. A strong notice needs visible evidence and an unambiguous candidate.

**Replay** has four steps through the follow-up. Switch between Maya and Leo at each step to inspect what each student sees. The recorded walkthrough starts with an empty found inventory and contains saved messages, reports, trace events, and evidence links.

To try the opposite order, first submit a found item and then report the corresponding loss from another conversation. Both directions use the same rules-first search. An empty inventory, a strong rules match, or direct agreement on item and color can complete with zero model calls. The search agent compares reports when a direct comparison is unavailable and can request a relevant photo. A failed check returns an incomplete status in the desk and chat.

The run trace shows the report reference and elapsed times. Each model call has a purpose, such as choosing search terms, inspecting a photo, repairing a response, or comparing candidates.

In Live mode, each completed candidate card has staff review buttons. **Ask for more evidence** sends a question to the student who reported the loss. They can answer with **Follow up** and their report reference. **Reject this match** excludes the pair from future searches and tells the student the desk will keep looking.

**Approve for pickup** holds the item and sends the student the complete found report with its photo when attached. In the student chat, **Yes, it's mine** marks the item returned and closes the claim. **No, it's not mine** releases the hold and reopens both reports for other matches. Reviews and responses are saved in the classroom database.

## Search cascade acceptance examples

Start each case with the seed data and the reports listed for that case. Use the report references assigned during the run. Compare the expected and actual search path in `Run trace`.

### Two black backpacks with different tags

1. Keep the seeded loss `L-001 · Black backpack`, which describes a plain round red keyring.
2. As **Ishan**, submit `I lost a black backpack with a blue rectangular zipper tag near the library.`
3. As **Leo**, submit `I found a black backpack with a plain round red keyring near the library.`

**Expected** The rules identify `L-001` by its red keyring. The common color and location alone leave Ishan's report below the strong threshold. The trace shows the rule evidence and zero model requests. As a variation, give two open losses the same red-keyring description. The result should show both strong candidates.

**Attachment variation** Repeat the unique text match with **Red ring backpack** attached and a fresh found report. The desk shows the same rule match with zero model requests. A possible-match notice requires an already validated visual observation from the same found report.

### A keychain visible only in the found photo

1. As **Maya**, submit `I lost a black shoulder bag with a red fox keychain near the library.` Keep the seeded black backpack as a lookalike.
2. As **Leo**, submit `I found this black bag near the library.` Attach **Fox bag - keychain visible**.

**Expected** The generic note gives a weak result on rules. The search agent looks up reports, and the photo agent extracts the fox keychain. The graph compares that validated observation with the loss descriptions. Maya's card cites the photo and the text of her loss. The trace identifies the model requests, evidence, and possible-match notice.

### A follow-up searches the original loss again

1. As **Ada**, submit `I lost a black backpack with a plain round red keyring near the library.` Record the new `L-` reference. The first search checks the available found inventory and replies `No match yet`.
2. As **Leo**, register `I found a black backpack with a plain round red keyring near the library.`
3. Return to **Ada** and send `Can you find it?` in her conversation.

**Expected** A new search runs against Ada's original loss. The report count stays the same and the new trace shows the matching `F-` reference with its short item label. The desk can show both Nina's seeded loss and Ada's loss when handling the same find. Ada's follow-up uses her own loss as its context.

**Clarification variation** Give Ada two open losses with no clear active report. After `Can you find it?`, the desk asks which one with their references and item labels. Reply with one offered `L-` reference. The trace shows a fresh search under that reference, the report count stays the same, and the selected report becomes active.

### An unrelated item is available

With the starter finds available, report `I lost a silver folding ruler stamped ARC-9.` as **Ada**.

**Expected** The trace shows an inventory check and semantic fallback. After a completed search with zero suitable candidates, Ada receives `No match yet`. If the model call fails, her chat reports that the investigation is incomplete and keeps the report open.

## Architecture

```mermaid
flowchart LR
    Input[Streamlit chat] --> Intake[Resolve report or follow-up]
    Intake --> Rules[Check opposite inventory and rules]
    Rules -->|Empty inventory| Outcome[Result and chat reply]
    Rules -->|Strong matches| Notice[Check notice eligibility]
    Rules -->|Item and color agree| Outcome
    Rules -->|No direct comparison| Search[Search agent]
    Search -->|Photo needed| Photo[Photo agent]
    Photo -->|Optional crop| Photo
    Photo -->|Typed observations| Compare[Check new photo evidence]
    Compare -->|More comparison needed| Search
    Compare -->|Direct comparison| Evidence
    Search -->|Read tools| Search
    Search --> Evidence[Validate and persist source-backed evidence]
    Evidence --> Notice
    Notice --> Outcome
    Outcome --> Chat[(SQLite reports and messages)]
    Chat -->|Periodic refresh| Input
    Outcome --> Desk[Desk trace and evidence cards]
```

A student conversation, a found item reference, and a graph thread have separate IDs. A follow-up uses the same found item reference in a fresh graph thread. The SQLite checkpointer holds thread state and the SQLite store holds source-linked memory across threads. The desk database holds reports, photos, and messages. A unique key for each found and lost report pair prevents duplicate notices when a run repeats. Streamlit refreshes chat views by reading SQLite. [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) · [Streamlit fragments](https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment)

The desk sends a notice when a completed found search has one strong candidate and a validated visible photo observation supports the distinctive feature. A rules match can reuse already validated evidence. A newly attached photo on a strong rules path stays available for staff to inspect. Generic clues such as color and location help rank records for staff. A conflicting description, ambiguous evidence, or a staff rejection keeps the case in the desk panel.

## Module map

| Path | Responsibility |
|---|---|
| [app.py](app.py) | Streamlit persona selector, live conversations, report composer, trace, evidence cards, and Replay. |
| [storage.py](storage.py) | Transactional report intake, item and photo lookup, conversation history, and deduplicated notices. |
| [agents.py](agents.py) | Shared search graph, Pydantic evidence contracts, semantic lookup and photo tools, memory, and notification rule. |
| [matching.py](matching.py) | Deterministic identification rules and short item labels. |
| [openrouter.py](openrouter.py) | Model request adapter, credential rotation, quota handling, and model and tool budgets. |
| [data/cases.json](data/cases.json) | Fictional student personas, open loss and found reports, staff decision log, and sample photo choices. |
| [data/replay.json](data/replay.json) | Recorded classroom walkthrough for local playback. |
| [tests/](tests/) | Offline workflow, transport, and Streamlit checks. |
| [SPEC.md](SPEC.md) and [TICKETS.md](TICKETS.md) | Course requirements and acceptance criteria. |

## Offline verification

From this directory, using the course's Python 3.12 environment at the repository root.

```bash
uv pip install --python ../.venv/bin/python -r requirements-dev.txt
../.venv/bin/python -m pytest -q
```

To produce a scripted replacement for the bundled Replay after changing the scenario, run `../.venv/bin/python -m tests.scenario`. The tests cover cross-chat delivery, the memory control, invalid outputs, quota and credential handling, and the Streamlit loss composer and Replay.

## Classroom images

The [contact sheet](data/images/inventory.jpg) was created with the built-in ImageGen tool. The twelve individual input photos are cropped from its cells. The students, reports, and images are fictional.

<details>
<summary>Image generation prompt</summary>

Use case: scientific-educational. Generate one landscape 3:2 campus lost-and-found contact sheet, strict edge-to-edge grid of exactly FOUR columns by THREE rows, with each cell centered on one item on a pale warm-gray desk, photographed photorealistically in natural daylight. No labels, no border, no text or people. Every object entirely within its own cell with padding. Row 1 left to right: black backpack with a plain circular red keyring, sky-blue metal bottle with a white moon sticker, folded yellow umbrella, white wireless earbuds case. Row 2 left to right: orange hardcover notebook with green elastic, dark green knit beanie, plum fabric pencil case, brown eyeglasses case. Row 3 left to right: turquoise calculator with visible buttons, red insulated lunch bag, black canvas shoulder bag with a very clearly visible red and white fox-shaped enamel keychain attached to the zipper (large clear clue), rear view of the SAME black canvas shoulder bag with zipper keychain completely hidden beyond the far side. Treat the last two photos as the same exact item seen from front versus rear. Campus desk snapshots, no decorative graphics, crisp and practical. Do not include any red fox on the plain black backpack.

</details>
