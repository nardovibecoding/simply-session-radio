#!/bin/sh
SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

cmd="${1:-}"
if [ "$#" -gt 0 ]; then
  shift
fi

case "$cmd" in
  register)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" register "$@"
    ;;
  sessions|who|list)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" sessions "$@"
    ;;
  tell|send)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" tell "$@"
    ;;
  broadcast|all)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" broadcast "$@"
    ;;
  inbox|read)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" inbox "$@"
    ;;
  ack|done)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" ack "$@"
    ;;
  consensus)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" consensus "$@"
    ;;
  reply)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" reply "$@"
    ;;
  consensus-status|decisions|behaviors|rules)
    exec python3 "$SCRIPT_DIR/radio_inbox.py" consensus-status "$@"
    ;;
  daemon|auto)
    exec python3 "$SCRIPT_DIR/radio_daemon.py" "$@"
    ;;
  join)
    exec python3 "$SCRIPT_DIR/radio_daemon.py" start "$@"
    ;;
  claim|release|claims)
    exec python3 "$SCRIPT_DIR/radio_claims.py" "$cmd" "$@"
    ;;
  events)
    exec python3 "$SCRIPT_DIR/radio_events.py" "$@"
    ;;
  ""|help|-h|--help)
    cat <<'EOF'
Usage:
  radio register [name]          Name this Codex session
  radio sessions                 Show other known sessions
  radio tell <session> <message> Send message to one session
  radio broadcast <message>      Send message to all live sessions
  radio inbox                    Show unread messages
  radio ack <message_id>         Mark one message done
  radio consensus <session> <goal>
                                  Ask a session to agree a behavior rule
  radio reply <thread> <status> [msg]
                                  Reply: agree, disagree, blocked, counter
  radio decisions                Show consensus records
  radio behaviors --agreed       Show agreed behavior rules
  radio daemon start [--name X]  Auto-check inbox for this session
  radio daemon status            Show auto-check daemon status
  radio daemon stop              Stop auto-check daemon
  radio join [--name X]          Join auto radio from this session

File ownership:
  radio claim <path>
  radio release <path>
  radio claims
EOF
    ;;
  *)
    echo "unknown radio command: $cmd" >&2
    exit 2
    ;;
esac
