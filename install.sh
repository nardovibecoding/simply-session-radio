#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"

mkdir -p "$CODEX_HOME/skills/radio" "$CODEX_HOME/hooks/p0"
cp -R "$REPO_DIR/skills/radio/." "$CODEX_HOME/skills/radio/"
cp "$REPO_DIR/hooks/radio_auto_join.py" "$CODEX_HOME/hooks/radio_auto_join.py"
cp "$REPO_DIR/hooks/p0/radio_claim_guard.py" "$CODEX_HOME/hooks/p0/radio_claim_guard.py"
cp "$REPO_DIR/hooks/p0/radio_write_warn.py" "$CODEX_HOME/hooks/p0/radio_write_warn.py"

chmod +x "$CODEX_HOME/skills/radio/scripts/"*.sh
chmod +x "$CODEX_HOME/skills/radio/scripts/"*.py
chmod +x "$CODEX_HOME/hooks/radio_auto_join.py"
chmod +x "$CODEX_HOME/hooks/p0/radio_claim_guard.py"
chmod +x "$CODEX_HOME/hooks/p0/radio_write_warn.py"

python3 - "$CODEX_HOME/hooks.json" "$CODEX_HOME" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
codex_home = Path(sys.argv[2])
data = json.loads(path.read_text()) if path.exists() and path.read_text().strip() else {}
hooks = data.setdefault("hooks", {})

def add_hook(event, command, timeout):
    items = hooks.setdefault(event, [])
    for item in items:
        for hook in item.get("hooks", []):
            if hook.get("command") == command:
                return
    items.append({"hooks": [{"type": "command", "command": command, "timeout": timeout}]})

add_hook("SessionStart", f"python3 '{codex_home / 'hooks' / 'radio_auto_join.py'}'", 2)
add_hook("UserPromptSubmit", f"python3 '{codex_home / 'hooks' / 'radio_auto_join.py'}'", 2)
add_hook("PreToolUse", f"python3 '{codex_home / 'hooks' / 'p0' / 'radio_claim_guard.py'}'", 5)
add_hook("PreToolUse", f"python3 '{codex_home / 'hooks' / 'p0' / 'radio_write_warn.py'}'", 5)

path.write_text(json.dumps(data, indent=2) + "\n")
PY

"$CODEX_HOME/skills/radio/scripts/radio.sh" join --name codex-auto >/dev/null || true
echo "Simply Radio installed."
