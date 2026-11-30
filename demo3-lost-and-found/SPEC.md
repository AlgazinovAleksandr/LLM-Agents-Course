# Campus Lost & Found

Seminar demo for Lecture 09 of the LLM Agents course. Students use a chat to report losses and found items. The desk compares reports, shows staff evidence-backed candidates, and supports a two-step return with staff approval and student confirmation.

The [implementation tickets](TICKETS.md) map this design to deliverables and checks. The [README examples](README.md#search-cascade-acceptance-examples) give example inputs and expected run traces.

## Manual classroom simulation

Start with ten open lost item reports, three unrelated open found reports, and empty conversations. Each starter loss belongs to a fictional student and has a description and an earlier photo of the item. Include a small set of staged follow-up photos and misleading lookalikes for the lecturer. Bundled example images are available as classroom inputs. New found reports are created when the lecturer submits the corresponding message.

1. Choose a student persona and send a short message with an optional photo. An explicit new report starts either a loss or a find. The sidebar lists conversations once they have messages and shows their latest reply and unread status.
2. A loss starts an investigation against available found reports. The chat receives its search result after the run finishes. A find starts an investigation against open lost reports and can send a possible-match notice to another student's conversation. The staff panel shows the candidates, evidence, and outcome for either direction.
3. A follow-up such as `Can you find it?` rechecks the active report, or the single unambiguous open report in that conversation. If several reports could be meant, offer their references and labels. When the student selects or replies with an offered reference, make it active and run the pending search. The follow-up uses a fresh graph thread under the original report reference. A follow-up can add text or a photo, or rerun the search using existing evidence.
4. Show a short item label beside the report reference in report lists, candidate cards, and clarification choices, for example `L-001 · Black backpack`. Use the description and any accepted photo observations already available. Labels are display data. The reference identifies the report across runs.

The lecturer drives submissions by hand using bundled inputs or custom photos and text. An invalid or unavailable reference, an invalid upload, or a blank note returns an intake error before a search. An ambiguous follow-up prompts for a reference and creates zero reports and zero matching runs until the student resolves it.

## Classroom walkthrough

The live walkthrough uses two students and two photographs of the same bag from different angles. The desk starts with ten open losses and three finds for different kinds of items. A similar lost item report in the seed data makes the photos and descriptions matter. Include a separate case with a recorded staff rejection for verification.

| Step | Input and expected result |
|---|---|
| Loss | As Maya, submit `I lost my black bag with a red fox keychain near the library`. The app saves her report, traces the check of the three starter finds and the semantic search, then displays `No match yet` after a completed search with zero suitable candidates. |
| Find | As Leo, submit a library note with the photo where the keychain is visible. His found report receives a reference. The graph saves the observation, ranks Maya's report first, and appends `We found a possible match` to her conversation. Watch that reply appear in Maya's open browser session. |
| Restart | Run `docker compose restart` with the same volume. Open a fresh browser session. |
| Follow-up | As Leo, submit `New photo for F-014`, using the reference from his intake, with the photo where the keychain is obscured. The new thread retrieves the earlier observation. Maya's report ranks above the similar report and cites the first photo as historical evidence. Maya's conversation still has one notice for this pair. |
| Control | Run an offline check with the earlier observation absent and the same second photo. The keychain is unknown from that view. The report leaves that distinction unresolved and the notification gate stays closed. |

The lecturer can also submit a find for any of the seeded reports. The search covers both seeded and newly submitted open losses.

## LangGraph design

Use a Python `StateGraph` with the same search stages for both directions. The app streams graph steps and tool events, including the inventory count, rules outcome, semantic fallback, photo requests, and final outcome.

```mermaid
flowchart LR
    Intake[Resolve new report or follow-up] --> Inventory[Read opposite inventory and saved evidence]
    Inventory --> Rules[Check deterministic matches]
    Rules -->|Inventory empty| Report[Render outcome]
    Rules -->|Strong candidates| Notice[Apply notice policy]
    Rules -->|No strong candidates| Match[Semantic search and tool calls]
    Match -->|Photo needed| Vision[Photo agent]
    Vision -->|crop requested| Crop[Get photo crop]
    Crop --> Vision
    Vision -->|validated observations| Compare[Check new photo evidence]
    Compare -->|Decisive evidence| Save
    Compare -->|More comparison needed| Match
    Match -->|typed candidates| Check[Validate evidence and staff decisions]
    Check --> Save[Persist source-backed observations and decisions]
    Save --> Notice
    Notice --> Report
```

### Search cascade

- For a loss, check active found reports. For a find, check open lost reports. An empty opposite inventory yields `No match yet` with zero model calls.
- The rules compare normalized descriptions and saved visible observations. A strong match needs the same item identifier, such as a serial number or asset tag, or the same distinctive feature on compatible types of item. A material contradiction or a staff rejection excludes the pair. Category, color, and location alone may suggest candidates for further review. Show every strong candidate that passes the rules and complete the search without model calls, including when a new photo is attached.
- If item and color match directly using report text or a visible photo category, show the similar reports and ask for a distinguishing detail. A photo category can supply an item name outside the built-in vocabulary. An available uninspected photo can still warrant a search. With a nonempty inventory and no direct comparison, let the search agent compare descriptions and saved observations semantically. A zero-result literal lookup must still leave a path to semantically relevant records. Fetch relevant photos by source ID within the shared run budget and apply the same matching rules to the resulting observations.
- The graph validates evidence and staff decisions before presenting the result. When a check fails or stops before completion, report the incomplete outcome. A completed search with no suitable candidate yields `No match yet`. A completed search with too little distinguishing evidence can show candidates for staff review and describe the uncertainty.

The roles have separate contexts and tool allowlists. Load image bytes by validated photo ID at call time. Keep IDs in shared graph state.

| Role | Tools and output |
|---|---|
| Photo agent | Can request one validated crop of the image it is inspecting. Returns typed observations tagged with a source photo ID. Each observation identifies a feature and its visibility, such as `visible`, `obscured`, or `uncertain`. |
| Search agent | Chooses tools for finding opposite reports, retrieving case memory by verified reference, and reading staff decisions. Returns a typed, ordered shortlist with supporting and conflicting evidence IDs. |
| Graph | Validates model outputs and evidence IDs, checks applicable staff decisions with the same read-only tool, and commits accepted memory records in one designated write node. |

Keep lookup tools small and let their arguments determine the evidence returned. Search supports bounded queries by item type, descriptions, place, and time. The tool layer enforces allowed IDs, argument schemas, and result limits. On a crop call, acknowledge the matching tool call ID and attach the crop as image input for the next vision turn.

### Data contracts and ranking

- An `Observation` carries a report reference, source photo or report ID, feature, visibility, and observation time. Treat an obscured feature as unknown. If current and historical observations conflict, show the discrepancy with each source.
- A `MatchCandidate` carries the opposite report reference, agreeing and conflicting details, and evidence IDs for each detail. `MatchReport` carries the initiating report reference, search path, ordered candidate list, and outcome. The rules path lists all distinct strong candidates. The semantic path lists up to three validated candidates.
- Validate structured outputs with Pydantic. Supply an explicit JSON Schema on the search agent's terminal `submit_assessment` tool and reject unsupported IDs and excerpts. The photo agent's terminal tool returns observations from the same loop that offers the crop tool. Bound assessment repair to one attempt per run within the shared budget.
- A source reference must resolve to evidence shown to the role during the run and support the claimed comparison. A source ID check verifies provenance. Staff review the interpretation of photos and reports.
- Apply the current decision for each pair. A pair rejected by staff or declined by the student is excluded from later shortlists. The trace identifies the source of the decision. Preserve the staff decision and student response with their timestamps.

### Automatic notices

The notification node evaluates a completed found item run. It needs one unambiguous strong candidate and an accepted visible observation of the distinctive feature on the same found item report. Validate the feature against the observation and the lost description. Another retrieved open report sharing that feature makes the result ambiguous, including a report outside the displayed semantic shortlist. A material contradiction or a staff rejection closes the notice gate.

On the rules path, use already validated photo evidence from memory for notice eligibility. A newly attached unexamined photo leaves the strong candidate visible in the desk panel and adds zero model calls. On the semantic path, a validated observation obtained during the run can also support a notice.

Resolve the recipient from the lost item report's stored student ID. Use a template such as `We found a possible match for L-011. Please check with the lost-and-found desk.` Record the notice once per found and lost report pair. Add the delivery event to the run trace. Ambiguous, rejected, unsupported, and incomplete matches remain visible to staff with the reason the gate stayed closed.

### Staff review and student confirmation

- Live candidate cards give staff three actions. **Ask for more evidence** sends a question to the student who reported the loss. **Reject this match** records a decision for the pair, sends a reply, and leaves both reports open.
- **Approve for pickup** puts both reports on hold and sends the student an offer with the complete found report description and its photo when attached. One pending offer holds the item for one student. Held reports are excluded from open inventories.
- The offer is actionable in the recipient's chat. **Yes, it's mine** records the student's confirmation, marks the found item returned, closes the loss report, and sends an acknowledgement. **No, it's not mine** records the decline, releases the hold, reopens both reports, excludes that pair from future searches, and tells the student the desk will keep looking.
- Store the review, offer and response persistently. Each transition and its chat message are written together. Repeated clicks and competing submissions cannot duplicate a response or supersede a completed choice. The buttons use the local desk database and require zero model calls.

### Persistence

Use `SqliteSaver` for per-thread graph checkpoints and `SqliteStore` for durable cross-thread records. Compile the graph with both. Application SQLite tables hold reports, student conversations, and messages. Use separate database files and store the referenced photos in the same Compose volume. Seed the open loss and found reports idempotently from the bundled data. Verify the chosen `langgraph-checkpoint-sqlite` release exports both classes before pinning it.

Scope memory by report reference. Retrieve a bounded set of applicable prior observations and staff decisions with their source IDs. Persist observations with validated sources and decisions with their original log IDs, including when a later step ends the run early. A previous ranking remains part of its run report. Memory writes use stable keys so re-executing a write updates the same records. Persist source photos before publishing records that cite them. Repeating a write or reopening the UI for a completed run must not duplicate its report or observations.

Store a message with a stable identifier, recipient conversation, timestamp, and any associated report or photo reference. Commit a notice and its uniqueness key together. Re-executing the notification node can recover the existing message ID for the trace.

### Limits and outcomes

- Limits per run are eight OpenRouter completion attempts, six tool calls, and a 240-second wall-clock budget. Each model request uses a timeout of up to 120 seconds. Each search completion has an 8,192-token output cap. Retries, repair, and key failover consume the same attempt and time budget. Set an explicit graph step limit as a separate backstop.
- Show `Shortlist ready`, `No suitable candidates`, or `Insufficient evidence` for completed searches. `Budget reached`, `Quota exhausted`, `Provider unavailable`, `Configuration error`, `Input error`, and `Output validation failed` describe the corresponding incomplete runs. Show the last completed step and any validated evidence for incomplete runs. A display of `No suitable candidates` requires a completed search.
- Derive these outcomes from graph control and validated results. Model text and provider errors are data. Display sanitized error details and use stable source IDs in the trace.

## OpenRouter

Use separate configurable model IDs for the vision and search roles. Default to `nvidia/nemotron-3.5-super-vl:free` for photo observations and `nvidia/nemotron-3-ultra-550b-a55b:free` for search. Pass `provider.require_parameters` for required request features and validate tool responses against the local schemas. Confirm the full model behavior during a live classroom run.

The `.env.example` lists `OPENROUTER_API_KEY`, `OPENROUTER_API_KEY_2`, `OPENROUTER_API_KEY_3`, `VISION_MODEL_NAME`, and `SEARCH_MODEL_NAME`. One key supports live runs. Optional filled slots are tried in order after an OpenRouter authentication error specific to the current credential, skipping blank or duplicate entries. Ordinary quota and provider errors retain their own handling. Identify the active slot by its number in diagnostic events and keep secrets out of output.

The free-model daily limit applies at account level. A confirmed exhausted quota ends the live run with `Quota exhausted` and an option to open `Replay`. Handle transient provider and per-minute limits within the same run budget, respecting `Retry-After` when present. The deployment uses free model IDs and the classroom workflow fits one Free account.

## Streamlit and Compose

The single English-language Streamlit app shows a persona selector, conversation list, message composer with optional photo, and a desk panel with the live trace and candidate cards. Poll SQLite from `st.fragment` to refresh conversations and messages while a session is open. Keep the refresh read-only so an update in one browser session appears in another without rerunning inference. Trace events show the node or tool name, role, elapsed time, and concise status or evidence IDs. Cards can open the current and historical photos that support a decision. Show graph events and structured artifacts rather than private reasoning.

`Replay` displays a bundled recording of the classroom conversation and the two graph runs with a visible mode label. It uses the same message, report, and event formats and works without credentials or network access. Selecting replay leaves the live store untouched. Record the classroom trace from the final author-authorized live run and use scripted model responses for development and offline tests.

The eventual demo directory contains its own `README.md`, `requirements.txt`, `Dockerfile`, `compose.yaml`, `.env.example`, data, app, and tests. Run `docker compose up` from that directory after copying `.env.example` to `.env`. Compose exposes the local app, reads `.env`, and mounts a named volume for reports, messages, checkpoints, memory, and uploaded photos. Bundled seed data is read-only. The README explains model roles, the manual walkthrough, Replay, and how to reset demo state.

## Acceptance criteria

- A clean standalone copy starts with the documented Compose command. The app opens in Replay mode with no configured API key and can run Live with one valid key.
- Live initializes ten open losses with descriptions and photos. The lecturer can submit new loss and found reports as different students using text or text with a photo. New conversations appear as messages arrive.
- Both directions show all strong rule matches with zero model requests. With a nonempty inventory and weak or zero rule matches, both can reach semantic search and request relevant photos when needed.
- When a unique strong text match has an unexamined attachment, the rules result is visible and model request count stays at zero. Saved photo evidence can qualify the pair for a notice. Two strong lost candidates remain visible for staff review without a notice.
- A clear follow-up reuses the active report reference with a fresh thread. An ambiguous follow-up can be resolved by replying with an offered reference. Resolving it runs the check and leaves the report count unchanged. Short labels appear in both report lists and candidate cards.
- A loss with no plausible existing find stays open after `No match yet`. The reply follows a traceable inventory check. A later strong match from another conversation appends one notice to the correct student's open chat. Ambiguous or incomplete runs leave the notification gate closed.
- The reference demo has two distinct model roles, actual model-selected read tool calls, validated structured handoffs, and a visible LangGraph trace. The replay identifies its recorded source and uses zero inference calls.
- After restart, the fresh thread finds the earlier observation by report reference, links to the first source photo, and orders the ambiguous candidates as intended. The offline control demonstrates the weaker result when the previous observation is absent.
- An equivalent-looking item submitted as a new report does not inherit another report's observations. A repeated write for the same submission is idempotent.
- The bundled staff rejection is applied to the correct pair and appears in its evidence trail. Unknown source IDs, invalid candidate report IDs, and duplicate candidates cannot enter the finished shortlist.
- Offline checks cover loss and found intake, cross-conversation delivery, notice deduplication, follow-up, an empty shortlist, invalid input, key-specific failover, account quota, invalid structured output, and budget exhaustion. The final live verification uses the two found item graph runs plus one local loss submission.

## References

- Course Lecture 05 covers tool contracts and structured output. Lecture 07 covers source-linked memory and retrieval across runs. Lecture 08 covers specialist contexts and handoffs. Lecture 09 covers conditional routing, checkpoints, stores, and explicit exit outcomes.
- [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api), [persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [SQLite checkpointer](https://pypi.org/project/langgraph-checkpoint-sqlite/), [SQLite store](https://github.com/langchain-ai/langgraph/blob/main/libs/checkpoint-sqlite/langgraph/store/sqlite/base.py), and [streaming](https://docs.langchain.com/oss/python/langgraph/streaming).
- [OpenRouter structured outputs](https://openrouter.ai/docs/guides/features/structured-outputs), [limits](https://openrouter.ai/docs/api_reference/limits), and [API errors](https://openrouter.ai/docs/api_reference/errors-and-debugging).
- OpenRouter catalog entries for the default [photo model](https://openrouter.ai/nvidia/nemotron-3.5-super-vl:free) and [search model](https://openrouter.ai/nvidia/nemotron-3-ultra-550b-a55b:free).
- [Streamlit chat messages](https://docs.streamlit.io/develop/api-reference/chat/st.chat_message) and [periodic fragment updates](https://docs.streamlit.io/develop/api-reference/execution-flow/st.fragment).
