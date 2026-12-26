# fixtures/archived_mock — ARCHIVED MOCK DATA (not synthetic)

Verbatim copies of `events.jsonl` and `model_calls.jsonl` for the experiment 01 scenario
`crash-after-model-call-001` (variants A and B), taken unmodified from `agent-finops-exp01-results.zip`.
They exist only so the unit tests can check the crash-window numbers without the zip.
`SHA256SUMS` records the hashes of the copies (`sha256sum -c SHA256SUMS` from this directory).
Do not edit these files. Hand-built test data lives in `../synthetic/` and is labelled `mock_mode: synthetic`.
