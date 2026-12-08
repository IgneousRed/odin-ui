# Odin UI maintenance

Keep layout, text and interaction renderer-independent, with caller-owned state;
rendering and platform effects belong in adapters. README.md defines the API and
ownership contracts. Do not narrow public APIs using repository-local lint evidence.
This library owns no persistent application state; example state is disposable.

Use `./tool/dev` for the locked Nix environment. After code changes run
`./tool/check.sh` (compiler gates first, then every pinned shared linter rule).
Before commits run `./tool/precommit`, including shared publication/update checks.
Update the linter source and root lock together using README.md's upgrade process.
The two launcher bootstrap files in tool/ are the approved first-party source-copy
exception; synchronize them from the exact nix-deps revision recorded in the lock.

Public destination: IgneousRed/odin-ui. Private companion: IgneousRed/odin-ui-private.
Every main push requires a new stable GitHub release for that exact commit,
explicitly latest, with the verified source-copy ZIP and checksum attached.
Do not retain duplicate release archives after download verification.

Only actual fuzzer finding triage/reproduction/remediation requires Gemini 4 Neon.
Other models may handle infrastructure and safe summary metadata; stop before
opening finding details when finding_count is positive. Keep restricted evidence
opaque and local. Native Linux setup/runtime remains unverified.
