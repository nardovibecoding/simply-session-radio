---
name: radio
description: Cross-session radio adapter. Use for /radio, legacy /bus, tell session, ask session, consensus, or cross-session message.
---

# radio

This directory is the legacy `bus` install path, but the active surface name is
`radio`. Keep `/bus` only as a compatibility alias.

Claude's live `/radio` depends on its Channels MCP/plugin runtime. Codex does
not currently have that channel plugin exposed.

Codex does have coordination-core file claims:

- `/radio register [name]`: name this Codex session in the shared radio list.
- `/radio sessions`: show known Codex sessions, their names, ids, host, and live state.
- `/radio tell <session> <message>`: send a durable message to one Codex session.
- `/radio broadcast <message>`: send a durable message to all live Codex sessions.
- `/radio inbox`: show unread messages for this Codex session.
- `/radio ack <message_id>`: mark a message as handled.
- `/radio consensus <session> <goal>`: start a threaded decision that should shape future behavior.
- `/radio reply <thread_id> <agree|disagree|blocked|counter> [message]`: reply to one consensus thread.
- `/radio decisions`: show consensus records.
- `/radio behaviors --agreed`: show agreed behavior rules that should shape future `/radio` work.
- `/radio daemon start [--name X]`: start the shared local auto radio worker.
- `/radio daemon status`: show whether the shared local auto worker is running.
- `/radio daemon stop`: stop the shared local auto worker.
- `/radio join [--name X]`: easy alias for `/radio daemon start`.
- `/radio claim <path>`: run `scripts/claim.sh <path>` to claim a file before editing.
- `/radio release <path>`: run `scripts/release.sh <path>` to release one owned claim.
- `/radio release --all`: run `scripts/release.sh --all` to release this session's claims.
- `/radio claims`: run `scripts/claims.sh` to list live claims and sweep stale dead-owner claims.
- `/radio events`: run `scripts/events.sh` to summarize warn-only events and promotion readiness.

Use `scripts/radio.sh` as the main local entrypoint for these commands.

When a Codex session uses `/radio`, first run `/radio join` unless this session's
radio daemon is already running. This makes the current session visible and able
to auto-handle simple radio messages.

Layman routing:

- "show sessions", "who is on radio", "what sessions exist" -> `/radio sessions`
- "tell the other session X", "send X to session Y" -> `/radio tell <session> <message>`
- "tell everyone X" -> `/radio broadcast <message>`
- "what did other sessions say" -> `/radio inbox`
- "done with that message" -> `/radio ack <message_id>`
- "reach consensus with session X about Y" -> `/radio consensus <session> <goal>`
- "agree/disagree/counter that consensus" -> `/radio reply <thread_id> <status> [message]`
- "what did we agree" -> `/radio decisions`
- "what rules should we follow" -> `/radio behaviors --agreed`
- "make radio automatic" -> `/radio daemon start`
- "join radio" -> `/radio join`
- "is radio auto running" -> `/radio daemon status`
- "stop radio auto" -> `/radio daemon stop`
- "who owns this file" -> `/radio claims`
- "claim/release this file" -> `/radio claim <path>` or `/radio release <path>`

Natural-language project coordination:

- Bernard does not need to provide exact file names. If he names a project,
  feature, bot, hook, daemon, or deploy goal, first discover the likely paths
  with bounded commands such as `rg --files <narrow-path> | head -100`, current
  dirty paths, and existing radio claims.
- Translate vague ownership requests into a concrete proposal before sending
  radio. Example: "coordinate email bot work" becomes "session A owns
  `project/scripts/...`; session B only verifies and does not edit those files
  until released."
- When the target path is uncertain, ask the other session a specific question
  instead of proposing a fake split. Example: "Which files are you editing for
  admin bot email, and should I avoid them?"
- For deploy planning, include owner, order, verification, rollback/stop point,
  and blocked surfaces. Keep the message short enough for another session to
  answer directly.
- Read `/radio decisions` before editing when Bernard says consensus, planning,
  owner split, deploy plan, or "make sure you guys don't collide."

Rich Q&A examples:

- Q: "Reach consensus with the other session about file ownership for memo."
  A: Run `/radio sessions`; inspect likely memo paths and `/radio claims`;
  send a consensus proposal naming the candidate files, owner split, and
  blocked edits; then summarize only the verdict.
- Q: "I don't know the file name, just coordinate admin bot email."
  A: Discover likely paths from bounded file search and dirty status, then ask
  the other session to confirm or correct the file set before anyone edits.
- Q: "Can you guys agree a deploy plan?"
  A: Convert the request into sequence: implementation owner, verifier owner,
  commands/tests, restart/reload step, rollback/stop condition, and who writes
  the ledger or final note.
- Q: "Tell him not to touch radio files."
  A: Send `/radio tell` or `/radio consensus` listing the concrete radio paths
  after checking current claims; do not assume every `bus/` file is included if
  the task only touches hooks or daemon code.
- Q: "Ask the other session a specific question."
  A: Make it narrow and answerable: current ownership, blocker, file claim,
  deploy order, verification result, or whether a proposed rule is accepted.
- Q: "What can auto-consensus handle?"
  A: Simple pings, file-claim respect, radio behavior rules, and obvious
  ownership/deploy coordination. It must block risky proposals about deletion,
  force-release, bypass, credentials, or secrets.
- Q: "What needs manual review?"
  A: Architecture choices, production deploys with unclear rollback, anything
  touching credentials/secrets, destructive changes, or proposals where the
  file surface is unknown after bounded discovery.
- Q: "How should the answer to Bernard look?"
  A: Report owner split, files/surfaces, agreed order, blockers, and next action.
  Do not paste the full back-and-forth unless Bernard asks.

For ambiguous "the other session", first run `/radio sessions`. If there is exactly
one other live Codex session, send to it. If there are multiple, show the session
names/ids and ask Bernard to choose.
The CLI target `other` also resolves automatically when exactly one other live
Codex session exists.

Claims are enforced by the Codex PreToolUse hook `radio_claim_guard.py` for `Write`, `Edit`, `MultiEdit`, and `NotebookEdit`. On an unclaimed structured write, the hook auto-claims the file for the current session before allowing the edit. If a live foreign session owns the claim, the hook still blocks. The store defaults to `~/.nardo/radio/claims/`, not `~/.claude` or `~/.codex`, so future Claude/Codex/MCP sharing can use the same neutral root.

Recent coordination events are logged to `~/.nardo/radio/events.jsonl`. This log is disposable audit context only; `claims/` remains the source of truth. `/radio claims` includes recent events by default.

`radio_write_warn.py` provides warn-only coverage for obvious Bash/apply_patch write patterns. It adds context and logs `warn` events but does not block.

`scripts/events.sh` is read-only. It classifies warn patterns as `unreviewed` unless there is enough reviewed outcome evidence to promote later. Do not promote Bash/apply_patch blocking from warn-only just because warn events exist.

Session-end release reminders are not wired yet. Stale PID cleanup remains the fallback for abandoned claims.

Emergency bypass:

- Set `RADIO_CLAIM_BYPASS=1` only for an explicit emergency override. Release or force-release the stale claim afterward.

Codex-to-Codex messages are file-backed and durable under `~/.nardo/radio/`.
Without the daemon, sessions see messages only when `/radio inbox` runs. With
`/radio daemon start`, one shared local worker scans all live Codex session
inboxes, acks simple messages, and auto-replies to simple consensus proposals.
Manual `/radio inbox` remains instant because it reads the inbox file directly.
It is still local file-backed automation, not Claude Channels push delivery.

Consensus behavior:

- Without the daemon, consensus is pull-based. With the daemon, simple consensus
  proposals can auto-progress.
- When a consensus reaches `agreed`, the result is written to
  `~/.nardo/radio/consensus.jsonl`.
- Future `/radio` work should read `/radio decisions` when file ownership,
  routing, or behavior has been negotiated.
- Do not expose the full negotiation to Bernard unless he asks. Summarize the
  verdict, owner split, blockers, and behavior rule.
- The daemon blocks risky proposals about deletion, force-release, bypass,
  credentials, or secrets for manual review.

For Claude live messages, tell/ask/consensus, or spontaneous push delivery, do not
fake cross-session delivery. Report the limitation until a real Claude bridge exists.
