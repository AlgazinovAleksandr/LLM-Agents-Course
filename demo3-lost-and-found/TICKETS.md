# Campus Lost & Found implementation tickets

These tickets implement the agreed [search cascade revision](SPEC.md). Dependencies identify which work must land first. Each ticket includes a check that can run without spending OpenRouter quota. CLF-07 covers the final classroom recording and live verification. The [README examples](README.md#search-cascade-acceptance-examples) define the standard acceptance scenarios.

## CLF-01. Start the standalone Streamlit app in Compose

**Depends on** None.

As a student, I can copy the demo directory, configure it, and open the local app with the course's standard Docker command.

Provide a Python 3.12 app entry point, dependency file, Dockerfile, `compose.yaml`, `.env.example`, and standalone README. Add the persona selector, conversation area, report composer with optional photo, and a visible distinction between Live and Replay. Give the app a persistent writable volume and access to bundled data. Reserve the eventual model and key settings named in the spec.

**Acceptance criteria**

- `cp .env.example .env` followed by `docker compose up` starts the screen from a clean copy of the directory.
- The English chat screen is accessible on localhost, and the app can start with the example key fields empty.
- Compose exposes the app locally and provides a named volume that survives `docker compose restart`.
- Parent-directory source, secrets, and generated state are excluded from the image. The README documents the exact startup URL and command.

## CLF-02. Bundle the reference cases and evidence sources

**Depends on** CLF-01.

As a lecturer, I can start with ten open losses and three unrelated open finds, send custom messages as different students, and reproduce the reference conversation and memory example.

Add ten fictional open lost item reports and their earlier photos, three text-only open found reports, staged finder photos, and the staff decision log. Make the two classroom bag photos clearly differ in visibility of the fox keychain. Include a comparable loss, an unrelated candidate, a rejected pair with a resolvable found item reference, and an equivalent-looking item for the isolation check. Provide short example messages and expected evidence for the classroom walkthrough.

**Acceptance criteria**

- Each of the ten seeded losses has an owner persona, description, photo, and open status. Every bundled report, photo, and decision has a stable ID and resolvable references.
- The three open finds describe different item types from the seeded losses and have distinctive details for testing a new loss.
- The first photo visibly shows the detail that distinguishes the two plausible lost item reports. The second photo obscures it while keeping the same item recognizable to the audience.
- The prepared finder images can be selected as attachments during the demo. A finder report enters the live workflow when the lecturer submits a message.
- The rejected pair can be retrieved from the bundled log when the corresponding found item reference is used.
- The offline dataset check catches duplicate IDs and dangling references. Expected answer annotations are kept out of the records presented to the models.

## CLF-03. Persist chat, intake, and case memory

**Depends on** CLF-01, CLF-02.

As a student, I can submit a report, keep its conversation across sessions, and receive a reply after another student reports a find.

Extend the existing SQLite intake to distinguish a new report from a follow-up. Keep a conversation's active report and pending clarification. Accept a selected or typed offered reference and resume its planned search. Add short item labels for new and existing reports from locally available evidence. Store the search result and reply together, and reuse the existing idempotent notice write.

Use the SQLite checkpointer for run state and the SQLite store for cross-thread observations and staff decisions. Create a fresh thread for each loss or found search, and resolve report references within the selected conversation.

**Acceptance criteria**

- An explicit new loss or find returns a unique reference and writes the message to the correct conversation. Text and an optional photo are supported.
- `Can you find it?` runs a fresh search for the active report, retaining its reference and evidence. A follow-up can add text or a photo.
- If there are multiple open reports and the context is unclear, request clarification and show references with item labels. Replying with an offered reference starts a fresh search on that report, makes it active, and leaves the report count unchanged.
- An invalid reference or upload returns `Input error` before a report or search is registered. Existing stored reports can produce labels without changing references.
- Close and reopen the stores in an offline test. The new thread retrieves the first observation and its cited photo. Existing chat messages remain available and the seeded reports still have one copy each.
- Repeating the same submission write creates one registration and one copy of each evidence record. Repeating the notice write returns the original message ID. A visually similar item with a new reference receives its own memory scope.

## CLF-04. Connect both OpenRouter roles and bound provider attempts

**Depends on** CLF-01.

As a student, I can run both roles with a single OpenRouter key and understand what happened if a credential or provider fails.

Implement the shared provider adapter and role-specific model settings. Support text, image input, tool calls, and structured search responses. Validate advertised capabilities before pinning model defaults. Add ordered credential failover for key-specific authentication errors and enforce the spec's shared attempt and time limits, including retries.

**Acceptance criteria**

- With a scripted transport, each role sends its configured model ID and only the request parameters required for that step.
- An authentication error on a specific OpenRouter key advances to the next populated distinct slot. With all credentials rejected, the run returns `Configuration error`.
- Account quota exhaustion returns `Quota exhausted` without selecting another credential. Transient provider and per-minute errors respect `Retry-After` within the remaining budget.
- Provider errors inside otherwise successful HTTP responses produce the corresponding sanitized outcome. Logs and UI events identify the slot by number and omit its value.
- Provider attempts, including retries and repairs, stop at the configured bound. Offline adapter checks use scripted responses.

## CLF-05. Match reports and deliver evidence-backed notices

**Depends on** CLF-02, CLF-03, CLF-04.

As a staff member, I see evidence-backed matches in either direction. As a student, I receive a reply after a search and an in-app notice when a later find provides a unique strong match with validated photo evidence.

Use a common rules-first entry for loss and found searches over both seeded and newly submitted reports. Route a nonempty inventory without strong deterministic matches to the existing search and photo roles. Give each role its own context and validated tool contracts. Start with text and saved evidence, and retrieve images if the decision requires them. Apply current staff decisions before showing candidates or delivering a notice. Emit structured events for inventory, rule matches, semantic fallback, photo lookups, outcomes, and notice delivery.

**Acceptance criteria**

- A scripted model trajectory requests a real crop or lookup tool, receives the actual fixture result, and returns validated structured data. Tool results carry their matching call IDs.
- In both directions an empty inventory completes with zero model requests. With a nonempty inventory, the rules show all distinct strong matches and stop before model calls. Direct item and color agreement surfaces similar reports for review. Semantic search handles pairs without a direct comparison.
- A unique text match with a new photo displays a rules result and makes zero model requests. With validated matching photo evidence already stored for the same found report, the result can qualify for a notice. Two strong candidates are both visible in the desk panel and the notice gate stays closed.
- The semantic path starts with descriptions and saved observations and can reach relevant reports even after an empty literal lookup. It returns up to three distinct candidates with usable evidence links. Unknown IDs and references outside the role's evidence set fail validation. The repair path makes at most one attempt.
- In a scripted run, Maya first logs a loss and receives `No match yet`. Leo's photo then supplies the distinctive keychain evidence. One notice appears in Maya's conversation and the report stays open. Leo's conversation retains its own intake and acknowledgement.
- A follow-up retrieves the earlier keychain observation, cites the historical photo, and ranks the corresponding report ahead of the comparable one. Replaying the write or submitting the follow-up for the same report pair leaves a single notice. The clean-memory control leaves the keychain distinction unresolved.
- Generic overlap, ambiguous strong candidates, a material contradiction, a staff rejection, and an incomplete run each keep the notice gate closed. An unsupported source ID cannot trigger delivery. A text-only find can still produce a shortlist for staff.
- A staff rejection excludes the correct pair and produces a trace event with its decision ID. A newly obscured feature stays unknown. Conflicting current and historical evidence retains both sources.
- The graph tests distinguish a completed empty shortlist from incomplete work. Model attempts, tool calls, elapsed time, and graph steps have explicit bounds with deterministic exits.

## CLF-06. Show live conversations, the desk trace, and Replay

**Depends on** CLF-05.

As a lecturer, I can write as different students, watch an earlier conversation receive a new reply, and inspect the graph that produced it.

Connect the Streamlit composer to intake and the graph. Read the conversation list and selected message history from SQLite on a periodic fragment refresh. Show the latest message and unread state and render available photo attachments. In the desk panel, stream concise graph events and show the source-linked shortlist, final status, and notice delivery event. Live mode also provides the staff and student actions from CLF-08. Reuse the message, trace, and report renderers in Replay.

**Acceptance criteria**

- The lecturer can switch student personas and send a new report or follow-up with an optional photo. Report lists, clarification choices, and candidate cards show labels beside stable references. Conversations appear as students send or receive messages, and an open recipient session updates when a notice is delivered from another session.
- Node, tool, memory, and outcome events appear as the graph emits them. A periodic refresh reads persisted data without creating reports, notices, or model requests.
- Candidate cards show supporting and conflicting details, whether a source photo is current or historical, and relevant staff-decision provenance. On a quota stop the screen offers Replay.
- Replay is visibly labeled and works with an empty `.env` and blocked network. Loading it makes zero provider calls and leaves the live store untouched.
- Offline UI checks exercise a completed loss search, a follow-up clarification, a cross-conversation notice, and an incomplete run. The same messages, statuses, and evidence references appear in live-style and replay rendering.

## CLF-07. Verify the classroom walkthrough and finish the launch guide

**Depends on** CLF-06.

As a lecturer, I can run the manual conversation and memory demonstration and present the recorded version when OpenRouter is unavailable.

Finish the README with prerequisites, model roles, exact Compose commands, the two student personas, example messages, the restart walkthrough, and Replay instructions. Verify the portable folder and run offline tests before spending quota. Use one author-authorized final walkthrough with one local loss submission and two found item graph runs. Save the vetted recording and update the course demo index to link the released folder.

**Acceptance criteria**

- A clean standalone copy builds with the documented commands. A fresh instance can open Replay and complete the offline checks without inference credentials.
- In one browser session, submit Maya's loss and see `No match yet`. Submit Leo's find in a separate session, observe the notice appear in Maya's open chat, and verify the saved keychain observation and source photo.
- Restart Compose and submit the second photo for Leo's found item reference. The new thread retrieves the prior observation and cites the first photo in the ordered result. Maya's message history still contains exactly one notice for that pair.
- Save the messages, trace, and report with role model IDs, final statuses, and resolved evidence references. The recording loads under `Replay` and contains no credentials or account metadata.
- The README explains the shared Free quota, what triggers key failover, and how to reset the named volume for a fresh classroom run. It points to the clean-memory control and its expected result.
- A fresh classroom volume starts with zero conversations and prior runs, ten seeded open losses, and three seeded open finds.

## CLF-08. Review candidates and confirm returns in chat

**Depends on** CLF-05, CLF-06.

As a staff member, I can ask for evidence, approve a candidate, or reject it from its card. As the student who reported the loss, I can inspect the proposed item and confirm or decline it from the chat.

**Acceptance criteria**

- **Ask for more evidence** sends a question to the claimant's conversation. **Reject this match** sends a decision message and excludes the pair from future searches while both reports stay open.
- **Approve for pickup** holds both reports and sends one offer showing the full found report description and its attached photo when present. A competing claimant cannot receive a second offer for the held item.
- The recipient's **Yes, it's mine** marks the item returned and closes the claim. **No, it's not mine** releases the item, reopens both reports, excludes that pair from later searches, and sends an acknowledgement.
- Reviews and responses survive restart. Repeated clicks, stale buttons, and attempts from another conversation respect the saved decision. Offline checks cover both student responses, photo attachments, and competing holds.
