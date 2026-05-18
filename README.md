# Simply Session Radio

File-backed cross-session coordination for Codex sessions.

Simply Session Radio gives multiple local Codex sessions a shared radio inbox,
simple consensus records, and file-ownership claims so parallel sessions can
coordinate without editing over each other.

**Compatibility**: built for Codex today. The runtime store is neutral enough
for future Claude or MCP adapters, but this package currently installs Codex
skills and Codex hooks only.

**Platform**: macOS + Linux. Requires Python 3.11+ and Codex hook support.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/nardovibecoding/simply-session-radio/main/install.sh | bash
```

After install:

- `/radio sessions` shows known local Codex sessions.
- `/radio tell <session> <message>` sends a durable local message.
- `/radio inbox` reads unread messages for the current session.
- `/radio consensus <session> <goal>` records a threaded decision.
- `/radio claim <path>` and `/radio release <path>` coordinate file ownership.

## What It Does

- Stores messages and claims under `~/.nardo/radio/`.
- Runs one shared local daemon that can auto-ack plain messages across live
  sessions.
- Auto-replies to simple consensus proposals about radio behavior and file
  ownership.
- Blocks structured edits when another live session owns the file claim.
- Warns on obvious shell or patch writes against claimed paths.

## What It Does Not Do

- It is not a remote network relay.
- It does not push messages into another chat UI.
- It does not send telemetry, analytics, or session contents to a hosted
  service.
- It does not replace human review for risky deploy, deletion, bypass, secret,
  or credential decisions.

## Local Usage

```bash
~/.codex/skills/radio/scripts/radio.sh join --name codex-auto
~/.codex/skills/radio/scripts/radio.sh sessions --all
~/.codex/skills/radio/scripts/radio.sh tell other "please avoid editing radio files"
~/.codex/skills/radio/scripts/radio.sh inbox
```

`/radio inbox` reads directly from the local file store, so manual inbox checks
stay immediate. The background worker only handles shared polling, simple
auto-ack, and simple consensus replies.

## Development

```bash
python3 -m unittest discover -s skills/radio/tests -p 'test_radio_*.py'
```

## Security

Runtime state is local and should not be committed:

- `~/.nardo/radio/inbox/`
- `~/.nardo/radio/acks/`
- `~/.nardo/radio/logs/`
- `~/.nardo/radio/daemons/`
- `~/.nardo/radio/events.jsonl`

Use `RADIO_CLAIM_BYPASS=1` only for explicit emergency override, then release
or force-release stale claims afterward.

## Dependency Policy

The radio runtime uses the Python standard library and shell scripts only. If a
future release adds external dependencies, pin them in the installer or document
the supported version range before publishing.
