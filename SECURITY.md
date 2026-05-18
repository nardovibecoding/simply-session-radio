# Security Policy

## Supported Versions

The `main` branch is the supported public template.

## Reporting A Vulnerability

Open a private GitHub security advisory for vulnerabilities. Do not publish
working exploit details, token examples, or private runtime state in public
issues.

## Local State

Runtime data under `~/.nardo/radio/` is local coordination state. Do not commit
inbox files, claim files, daemon state, session messages, or event logs.

`RADIO_CLAIM_BYPASS=1` is an emergency-only local override. Use it only when you
own the risk and release stale claims afterward.
