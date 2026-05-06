# Radio Portability Notes

## Public Package Layout

- Skill: `skills/radio/SKILL.md`
- Skill scripts: `skills/radio/scripts/`
- Hook scripts: `hooks/radio_auto_join.py`, `hooks/p0/radio_claim_guard.py`,
  `hooks/p0/radio_write_warn.py`
- Tests: `skills/radio/tests/`

## Runtime Deltas

- This package provides local file-backed Codex-to-Codex coordination.
- It does not provide a live chat/channel push runtime.
- Runtime state defaults to `~/.nardo/radio/` and should not be committed.
- Hook wiring depends on the user's Codex hook configuration.

## Shipped Scope

- File-backed inbox, ack, tell, broadcast, consensus, decisions, and sessions.
- Per-session daemon for auto-ack and simple consensus replies.
- File claim, refresh, release, release-all, list, stale sweep, and emergency
  bypass.
- Hook guard for structured write tools.
- Warn-only detection for obvious shell and patch write patterns.

## Non-Goals

- No remote network relay.
- No Claude Channels parity.
- No hard blocking for every shell write pattern.
- No session-end release reminder yet.
