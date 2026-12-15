# Edition 2026-12: the private tasks

Written for edition 2026-12 and kept secret until its runs were done, so that no product could prepare
for them. Published 2026-12-15, after the runs (2026-12-10 to 2026-12-12).

Their SHA-256 fingerprints were committed at the freeze, before the first run, in
[`../../editions/2026-12/private-tasks.sha256`](../../editions/2026-12/private-tasks.sha256); these files
match them byte for byte:

    uv run -m harness.private verify 2026-12 diagram-agent/tasks/2026-12

Their answer-key fixes made after the runs are in
[`../../editions/2026-12/key-fixes-private.json`](../../editions/2026-12/key-fixes-private.json), which matches its fingerprint in
[`key-fixes-private.sha256`](../../editions/2026-12/key-fixes-private.sha256).

| Task | Diagram |
|---|---|
| `p1.json` | Incident response swimlane, from PagerDuty's incident response guide |
| `p4.json` | Support messages as sticky notes, grouped by need (BANKING77) |
| `p5.json` | Statutory Sick Pay decision tree, from GOV.UK |
| `p6.json` | TLS 1.3 handshake as a sequence diagram, from RFC 8446 |
