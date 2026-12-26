# Experiment 03 — reconciliation report (offline, mock-only, zero API cost)

S = local `model_call_started` events, C = local `model_call_completed` events, L = the mock service's own model-call ledger. Match key: (experiment_id, variant, model_call_id); duplicates are removed by key. All cost fields (`actual_cost`, `input_tokens`, `output_tokens`) stay null.

Evidence tiers used below, kept apart on purpose:

- **Tier A — archived_mock**: experiment 01 output, read only. Real runs of the mock simulator, including its own crash scenario.
- **Tier B — synthetic fault injection**: hand-built fixtures from this experiment. They show what the reconciler does when a condition exists; they say nothing about how often it happens.
- **Tier C — depends on ledger completeness**: statements that are only true if L is a complete record of executed calls.

## 1  Tier A — archived_mock (experiment 01 results)

| experiment_id | variant | S | C | L | S == L as sets | S − C (started, no completion event) |
|---|---|---|---|---|---|---|
| crash-after-model-call-001 | A | 5 | 4 | 5 | yes | {mc-4dfff96d1154405d} |
| crash-after-model-call-001 | B | 2 | 1 | 2 | yes | {mc-eb8c182e95d54d81} |
| pending-order-001 | A | 4 | 4 | 4 | yes | {} |
| pending-order-001 | B | 1 | 1 | 1 | yes | {} |
| pending-order-002 | A | 4 | 4 | 4 | yes | {} |
| pending-order-002 | B | 1 | 1 | 1 | yes | {} |
| query-failure-initial-001 | A | 5 | 5 | 5 | yes | {} |
| query-failure-initial-001 | B | 1 | 1 | 1 | yes | {} |
| query-failure-pending-001 | A | 4 | 4 | 4 | yes | {} |
| query-failure-pending-001 | B | 1 | 1 | 1 | yes | {} |
| service-failed-001 | A | 4 | 4 | 4 | yes | {} |
| service-failed-001 | B | 1 | 1 | 1 | yes | {} |
| submit-response-lost-001 | A | 4 | 4 | 4 | yes | {} |
| submit-response-lost-001 | B | 1 | 1 | 1 | yes | {} |
| terminal-retrigger-001 | A | 4 | 4 | 4 | yes | {} |
| terminal-retrigger-001 | B | 1 | 1 | 1 | yes | {} |
| **all groups** | 16 groups | **43** | **41** | **43** | yes |  |

Recomputed from raw records: S=43, C=41, L=43 over 16 trace groups (repeated main-scenario runs included). This is regression data, not an estimate of a production miss rate.

Groups flagged needs_review (conflicts, label conflicts): 0.

### Calls with a start but no completion event

- `crash-after-model-call-001/A` **mc-4dfff96d1154405d** — task task-001, run run-6a179a49766a48be, virtual time 0, in ledger: yes, issuing run logged run_finished: no. Status: ledger_without_completion.
  - other calls of the same task in this group: mc-ae73f0b731eb413a (t=10, matched_all); mc-eeca0ccfee014fc3 (t=20, matched_all); mc-1fb8c961080247ff (t=30, matched_all); mc-61aa280d46c2457c (t=40, matched_all)
- `crash-after-model-call-001/B` **mc-eb8c182e95d54d81** — task task-001, run run-eadb9e3737f649a7, virtual time 0, in ledger: yes, issuing run logged run_finished: no. Status: ledger_without_completion.
  - other calls of the same task in this group: mc-a42cb522f8b6407d (t=10, matched_all)

In every archived group, every call with a start but no completion event is also in the ledger: **yes**. S == L in every group: **yes**. So in this archive the local start count never over-counts relative to the ledger; the local completion count under-counts.

Ledger export check: model_calls.jsonl IDs equal the service.sqlite `model_call_ledger` IDs in 16/16 groups. These are the same simulator's records, so this is a consistency check, not independent confirmation.

## 2  Tier B — synthetic fault-injected fixtures

### control-clean — Clean control: b and d fully recorded

Only b and d; start, completion and ledger all present.

**Snapshot final**

- S={b, d} (2), C={b, d} (2), L={b, d} (2)
- S − L = {}; L − S = {}; L − C = {}; S − C = {}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 2 + unassigned 0 = ledger 2: holds; pending (started, no ledger record visible) 0; quarantined keys 0; exact duplicates S/C/L 0/0/0; task-label conflicts 0; needs_review no

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 1 | 1 | 1 | 0 | 0 | 1 | 0 |
| T2 | 1 | 1 | 1 | 0 | 0 | 1 | 0 |

### counterexample-main — Equal totals, wrong per-task attribution (4-row counterexample)

Rows a,b (task T1) and c,d (task T2). a: start only (crash before send). c: ledger only (local telemetry removed by fault injection). Built from the handoff design table; the reconciler rebuilds all outputs from these raw records.

**Snapshot final**

- S={a, b, d} (3), C={b, d} (2), L={b, c, d} (3)
- S − L = {a}; L − S = {c}; L − C = {c}; S − C = {a}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 3 + unassigned 0 = ledger 3: holds; pending (started, no ledger record visible) 1; quarantined keys 0; exact duplicates S/C/L 0/0/0; task-label conflicts 0; needs_review no

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 2 | 1 | 1 | +1 | 0 | 1 | 0 |
| T2 | 1 | 1 | 2 | -1 | -1 | 2 | 0 |

  - a: started_unmatched_pending; not_in_ledger (local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted) [issuing_run_has_no_run_finished]

### duplicate-import — Exact duplicate imports must not change counts

Counterexample plus exact copies of ledger b, ledger d (later arrival), and the start/completion events of b and d.

**Snapshot final**

- S={a, b, d} (3), C={b, d} (2), L={b, c, d} (3)
- S − L = {a}; L − S = {c}; L − C = {c}; S − C = {a}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 3 + unassigned 0 = ledger 3: holds; pending (started, no ledger record visible) 1; quarantined keys 0; exact duplicates S/C/L 2/2/2; task-label conflicts 0; needs_review no

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 2 | 1 | 1 | +1 | 0 | 1 | 0 |
| T2 | 1 | 1 | 2 | -1 | -1 | 2 | 0 |

  - a: started_unmatched_pending; not_in_ledger (local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted) [issuing_run_has_no_run_finished]
  - b: matched_all; attributed (ledger task_id agrees with local records) [exact_duplicate_Cx1, exact_duplicate_Lx1, exact_duplicate_Sx1]
  - d: matched_all; attributed (ledger task_id agrees with local records) [exact_duplicate_Cx1, exact_duplicate_Lx1, exact_duplicate_Sx1]

### label-mismatch — Same call IDs everywhere, local b labelled T2, ledger says T1

Clean control with the task_id of local b started/completed changed to T2. The ledger keeps T1.

**Snapshot final**

- S={b, d} (2), C={b, d} (2), L={b, d} (2)
- S − L = {}; L − S = {}; L − C = {}; S − C = {}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 1 + unassigned 1 = ledger 2: holds; pending (started, no ledger record visible) 0; quarantined keys 0; exact duplicates S/C/L 0/0/0; task-label conflicts 1; needs_review YES

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 0 | 0 | 1 | -1 | -1 | 0 | 1 |
| T2 | 2 | 2 | 1 | +1 | +1 | 1 | 0 |

  - b: matched_all; unassigned (task_label_conflict: sources name different tasks (T1,T2); not guessed) [task_label_conflict]

### late-arrival — Ledger record c occurred at 0 but arrived at 40

Counterexample with ledger c carrying arrival_virtual_time=40. Occurrence window fixed at [0,30]; reconciled on data visible at 30 and at 40.

**Snapshot 30, window [0,30]**

- S={a, b, d} (3), C={b, d} (2), L={b, d} (2)
- S − L = {a}; L − S = {}; L − C = {}; S − C = {a}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 2 + unassigned 0 = ledger 2: holds; pending (started, no ledger record visible) 1; quarantined keys 0; exact duplicates S/C/L 0/0/0; task-label conflicts 0; needs_review no

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 2 | 1 | 1 | +1 | 0 | 1 | 0 |
| T2 | 1 | 1 | 1 | 0 | 0 | 1 | 0 |

  - a: started_unmatched_pending; not_in_ledger (local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted) [issuing_run_has_no_run_finished]

**Snapshot 40, window [0,30]**

- S={a, b, d} (3), C={b, d} (2), L={b, c, d} (3)
- S − L = {a}; L − S = {c}; L − C = {c}; S − C = {a}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 3 + unassigned 0 = ledger 3: holds; pending (started, no ledger record visible) 1; quarantined keys 0; exact duplicates S/C/L 0/0/0; task-label conflicts 0; needs_review no

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 2 | 1 | 1 | +1 | 0 | 1 | 0 |
| T2 | 1 | 1 | 2 | -1 | -1 | 2 | 0 |

  - a: started_unmatched_pending; not_in_ledger (local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted) [issuing_run_has_no_run_finished]

### same-key-conflict — Same-key records with conflicting content are isolated

Counterexample plus a second ledger row for b with a different task_id, and a second start event for d with a different run_id/event_id. Both keys must be quarantined and flagged, not merged.

**Snapshot final**

- S={a} (1), C={} (0), L={c} (1)
- S − L = {a}; L − S = {c}; L − C = {c}; S − C = {a}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 1 + unassigned 0 = ledger 1: holds; pending (started, no ledger record visible) 1; quarantined keys 2; exact duplicates S/C/L 0/0/0; task-label conflicts 0; needs_review YES

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 1 | 0 | 0 | +1 | 0 | 0 | 0 |
| T2 | 0 | 0 | 1 | -1 | -1 | 1 | 0 |

  - a: started_unmatched_pending; not_in_ledger (local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted) [issuing_run_has_no_run_finished]
  - b: quarantined_same_key_conflict; quarantined (same-key conflict in L: records differ in task_id) [same_key_conflict_needs_review]
  - d: quarantined_same_key_conflict; quarantined (same-key conflict in S: records differ in event_id,run_id) [same_key_conflict_needs_review]

### unattributable-ledger — Ledger c lost its task_id and run_id (call ID kept)

Late-arrival fixture where the ledger row for c has task_id and run_id removed. No local record for c exists.

**Snapshot 30, window [0,30]**

- S={a, b, d} (3), C={b, d} (2), L={b, d} (2)
- S − L = {a}; L − S = {}; L − C = {}; S − C = {a}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 2 + unassigned 0 = ledger 2: holds; pending (started, no ledger record visible) 1; quarantined keys 0; exact duplicates S/C/L 0/0/0; task-label conflicts 0; needs_review no

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| T1 | 2 | 1 | 1 | +1 | 0 | 1 | 0 |
| T2 | 1 | 1 | 1 | 0 | 0 | 1 | 0 |

  - a: started_unmatched_pending; not_in_ledger (local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted) [issuing_run_has_no_run_finished]

**Snapshot 40, window [0,30]**

- S={a, b, d} (3), C={b, d} (2), L={b, c, d} (3)
- S − L = {a}; L − S = {c}; L − C = {c}; S − C = {a}. These sets overlap, so their sizes are not added into a total miss count.
- attributed 2 + unassigned 1 = ledger 3: holds; pending (started, no ledger record visible) 1; quarantined keys 0; exact duplicates S/C/L 0/0/0; task-label conflicts 0; needs_review no

| task | S | C | L | S − L | C − L | attributed L | unassigned L |
|---|---|---|---|---|---|---|---|
| (none) | 0 | 0 | 1 | -1 | -1 | 0 | 1 |
| T1 | 2 | 1 | 1 | +1 | 0 | 1 | 0 |
| T2 | 1 | 1 | 1 | 0 | 0 | 1 | 0 |

  - a: started_unmatched_pending; not_in_ledger (local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted) [issuing_run_has_no_run_finished]
  - c: ledger_only_local_telemetry_missing; unassigned (ledger has no task_id and no local record carries one; no guess from time, prompt or order)

## 3  Conclusions, by what they depend on

**From the archive (Tier A, observed):**
- Local completion events under-count relative to the ledger in 2 of 16 groups (2 calls). Of those calls, 2 were issued by a run that never logged run_finished (per-call flag in by_call.csv), which fits a crash after the ledger write.
- Archived starts without any ledger record: 0. The archive therefore contains **no observed case where starts over-count**; any over-count by starts in this report is synthetic.

**From synthetic fault injection (Tier B, true by construction):**
- Equal totals can hide opposite task errors: S and L can both be 3 while one task is +1 and another is −1; and with identical call IDs in all three sources a wrong task label still shows up as a per-task difference and a label conflict.
- A snapshot's ledger count can be revised upward by a late record; both versions are kept in snapshots.csv.
- A ledger record without task_id is counted in the ledger total but is not assigned to any task; it is not guessed.

**Only if the ledger is complete (Tier C, not verified here):**
- Treating the ledger as the truth for 'was a model call executed' means a start with no ledger record is read as 'never sent'. If a ledger record can be lost or delayed, that start may be a real call; the reconciler therefore lists it as pending, not as zero.
- Treating a call that only the ledger holds as billable to the ledger's task relies on the ledger's task_id being right and present.
- L is the simulator's own record. In a real system the equivalent is a vendor-side per-request record that can be joined by a request ID; whether such records exist was not tested.

## 4  Records worth reading by hand

- synthetic counterexample-main, snapshot final, call **a**: started_unmatched_pending; task T1; local start only; no ledger record visible at this snapshot. Cannot tell a call that never left from a ledger record that has not arrived. Listed as pending, not counted
- synthetic counterexample-main, snapshot final, call **c**: ledger_only_local_telemetry_missing; task T2; ledger task_id
- archived crash-after-model-call-001/A, call **mc-4dfff96d1154405d**: ledger_without_completion; run run-6a179a49766a48be (run_finished: no).
- archived crash-after-model-call-001/B, call **mc-eb8c182e95d54d81**: ledger_without_completion; run run-eadb9e3737f649a7 (run_finished: no).

## 5  Limits

- The ledger is the mock service's own table, not an independent vendor invoice. Nothing here proves a provider exposes request-level records that can be joined to local call IDs.
- No billing rule, price, token count or latency is modelled or checked; costs are null.
- The archive is eight scenarios in 16 deterministic trace groups, several of them repeats of one scenario; counts say nothing about production rates.
- A start with no ledger record is indistinguishable, from local data alone, between 'never sent' and 'ledger record not yet arrived'. The simulator knows; the reconciler does not.
- Synthetic fixtures show that the reconciler exposes a condition when it is constructed. They do not show the condition occurs.
- Same-key conflicts quarantine the whole call key; the reconciler does not decide which version is right.
- Task attribution uses only explicit IDs (ledger task_id, or the task_id on a local record with the same call ID). It never uses time proximity, prompt similarity or order numbers.
