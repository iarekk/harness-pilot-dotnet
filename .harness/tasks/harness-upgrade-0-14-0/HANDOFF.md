# Handoff

## Changes and evidence

- Adopted the upstream 0.14.0 runner from `604e709`. The vendored file matches upstream byte for byte; only its version changed. The app, CI, and repository settings were not changed.
- Setup diagnostics passed. `python3 .harness/harness.py verify --task` passed restore, Release build, the xUnit test, and smoke on the first attempt.

## Review and disposition

- Independent review: accepted; no blocking findings. Review confirmed the upstream pin, version-only scope, and passing project checks.
- engine: 0.14.0
- fingerprint: 9fe4c48b267b1542e01586adb0d3e707774f53d00503eca26d1f74fe56d4449c

## User acceptance

## Time and usage
