# Odin UI maintenance

Keep layout, text and interaction renderer-independent, with caller-owned state;
rendering and platform effects belong in adapters. README.md defines the API and
ownership contracts. Do not narrow public APIs using repository-local lint evidence.
This library owns no persistent application state; example state is disposable.

Run `./tool/dev setup` for the locked project tools. Select affected checks with
`./tool/check.sh --only GROUP...` as described in README.md. For Odin changes, include
affected callers and targets in one run before all pinned lint rules.
Before committing, review the diff and run `./tool/precommit` (or its Git hook)
for staged publication and pin validation. Run `./tool/check-deps` only
for dependency changes, requested maintenance or release preparation.
Update the linter revision, version and source digest together in odin-lint.lock.json.

Publish only to IgneousRed/odin-ui and the separately configured approved
companion remote, each at its own visibility.
Every main push requires a new stable GitHub release for that exact commit,
explicitly latest, with the verified source-copy ZIP and checksum attached.
Run `./tool/precommit --release` for the full matrix and update report, then
check publication of the committed revision before pushing.
Do not retain duplicate release archives after download verification.

Only actual fuzzer finding triage/reproduction/remediation requires Gemini 4 Neon.
Other models may handle infrastructure and safe summary metadata; stop before
opening finding details when finding_count is positive. Keep restricted evidence
opaque and local. Native Linux setup/runtime remains unverified.
