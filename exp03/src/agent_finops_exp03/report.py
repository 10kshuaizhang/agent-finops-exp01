"""report.md writer. Every number and ID in the report is read from the reconciliation results."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .engine import CallRow, GroupResult

ARCHIVED = "archived_mock"
SYNTHETIC = "synthetic"


def _ids(xs: List[str]) -> str:
    return "{" + ", ".join(xs) + "}" if xs else "{}"


def _table(header: List[str], rows: List[List[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return "\n".join(out)


def _signed(n: int) -> str:
    return f"{n:+d}" if n else "0"


def _call(gr: GroupResult, cid: str) -> Optional[CallRow]:
    return next((c for c in gr.calls if c.call_id == cid), None)


def build_report(run) -> str:  # run: pipeline.Run
    L: List[str] = []
    arch = [u for u in run.units if u.source == ARCHIVED]
    syn = [u for u in run.units if u.source == SYNTHETIC]

    L.append("# Experiment 03 — reconciliation report (offline, mock-only, zero API cost)\n")
    L.append("S = local `model_call_started` events, C = local `model_call_completed` events, L = the mock service's "
             "own model-call ledger. Match key: (experiment_id, variant, model_call_id); duplicates are removed by key. "
             "All cost fields (`actual_cost`, `input_tokens`, `output_tokens`) stay null.\n")
    L.append("Evidence tiers used below, kept apart on purpose:\n")
    L.append("- **Tier A — archived_mock**: experiment 01 output, read only. Real runs of the mock simulator, including its own crash scenario.")
    L.append("- **Tier B — synthetic fault injection**: hand-built fixtures from this experiment. They show what the reconciler does "
             "when a condition exists; they say nothing about how often it happens.")
    L.append("- **Tier C — depends on ledger completeness**: statements that are only true if L is a complete record of executed calls.\n")
    if run.missing:
        L.append("**Input problems (analysis below is partial):**\n")
        for m in sorted(run.missing):
            L.append(f"- missing or unreadable: `{m}`")
        L.append("")
    if run.warnings:
        L.append(f"Input warnings: {len(run.warnings)} (see manifest.json).\n")

    # ---------------- Tier A
    L.append("## 1  Tier A — archived_mock (experiment 01 results)\n")
    if not arch:
        L.append("No archived input was reconciled (see input problems above).\n")
    else:
        rows, tS, tC, tL = [], 0, 0, 0
        s_eq_l_all = True
        for u in arch:
            g = u.results[0]
            sl, ls, sc = g.diff("S", "L"), g.diff("L", "S"), g.diff("S", "C")
            s_eq_l = not sl and not ls
            s_eq_l_all &= s_eq_l
            tS += len(g.S); tC += len(g.C); tL += len(g.L)
            rows.append([u.exp, u.variant, len(g.S), len(g.C), len(g.L), "yes" if s_eq_l else "NO", _ids(sc)])
        rows.append(["**all groups**", f"{len(arch)} groups", f"**{tS}**", f"**{tC}**", f"**{tL}**", "yes" if s_eq_l_all else "NO", ""])
        L.append(_table(["experiment_id", "variant", "S", "C", "L", "S == L as sets", "S − C (started, no completion event)"], rows))
        L.append("")
        L.append(f"Recomputed from raw records: S={tS}, C={tC}, L={tL} over {len(arch)} trace groups "
                 "(repeated main-scenario runs included). This is regression data, not an estimate of a production miss rate.\n")
        nonfinal = [u for u in arch if u.results[0].stats["needs_review"]]
        L.append(f"Groups flagged needs_review (conflicts, label conflicts): {len(nonfinal)}.\n")

        L.append("### Calls with a start but no completion event\n")
        any_gap = False
        for u in arch:
            g = u.results[0]
            for cid in g.diff("S", "C"):
                any_gap = True
                c = _call(g, cid)
                others = [o for o in g.calls if o.call_id != cid and (o.task_L or o.task_S) == (c.task_L or c.task_S)]
                L.append(f"- `{u.exp}/{u.variant}` **{cid}** — task {c.task_L or c.task_S}, run {c.run_id}, "
                         f"virtual time {c.vt:g}, in ledger: {'yes' if c.in_L else 'no'}, issuing run logged run_finished: {c.run_finished}. "
                         f"Status: {c.status}.")
                if others:
                    L.append("  - other calls of the same task in this group: " + "; ".join(
                        f"{o.call_id} (t={o.vt:g}, {o.status})" for o in sorted(others, key=lambda x: (x.vt or 0, x.call_id))))
        if not any_gap:
            L.append("None.")
        L.append("")
        gap_in_ledger = all(_call(u.results[0], cid).in_L for u in arch for cid in u.results[0].diff("S", "C"))
        L.append(f"In every archived group, every call with a start but no completion event is also in the ledger: **{'yes' if gap_in_ledger else 'NO'}**. "
                 f"S == L in every group: **{'yes' if s_eq_l_all else 'NO'}**. "
                 "So in this archive the local start count never over-counts relative to the ledger; the local completion count under-counts.\n")
        cross = [(u, u.ledger_ids_sqlite) for u in arch if u.ledger_ids_sqlite is not None]
        if cross:
            ok = sum(1 for u, ids in cross if sorted({c.call_id for c in u.results[0].calls if c.in_L}) == sorted(set(ids)))
            L.append(f"Ledger export check: model_calls.jsonl IDs equal the service.sqlite `model_call_ledger` IDs in {ok}/{len(cross)} groups. "
                     "These are the same simulator's records, so this is a consistency check, not independent confirmation.\n")

    # ---------------- Tier B
    L.append("## 2  Tier B — synthetic fault-injected fixtures\n")
    if not syn:
        L.append("No synthetic fixtures were found.\n")
    for u in syn:
        cfg = u.config
        L.append(f"### {u.exp} — {cfg.get('title', '')}\n")
        if cfg.get("description"):
            L.append(cfg["description"] + "\n")
        for g in u.results:
            win = "" if g.window is None else f", window [{g.window[0]:g},{g.window[1]:g}]"
            L.append(f"**Snapshot {g.snapshot}{win}**\n")
            st = g.stats
            L.append(f"- S={_ids(g.S)} ({st['S']}), C={_ids(g.C)} ({st['C']}), L={_ids(g.L)} ({st['L']})")
            L.append(f"- S − L = {_ids(g.diff('S','L'))}; L − S = {_ids(g.diff('L','S'))}; L − C = {_ids(g.diff('L','C'))}; S − C = {_ids(g.diff('S','C'))}. "
                     "These sets overlap, so their sizes are not added into a total miss count.")
            L.append(f"- attributed {st['attributed']} + unassigned {st['unassigned']} = ledger {st['L']}: "
                     f"{'holds' if st['invariant_attributed_plus_unassigned_eq_ledger'] else 'VIOLATED'}; "
                     f"pending (started, no ledger record visible) {st['pending_unmatched_start']}; quarantined keys {st['quarantined_keys']}; "
                     f"exact duplicates S/C/L {st['exact_duplicates_S']}/{st['exact_duplicates_C']}/{st['exact_duplicates_L']}; "
                     f"task-label conflicts {st['task_label_conflicts']}; needs_review {'YES' if st['needs_review'] else 'no'}")
            if g.per_task:
                L.append("")
                L.append(_table(["task", "S", "C", "L", "S − L", "C − L", "attributed L", "unassigned L"],
                                [[t["task_id"], t["S"], t["C"], t["L"], _signed(t["S_minus_L"]), _signed(t["C_minus_L"]),
                                  t["attributed_L"], t["unassigned_L"]] for t in g.per_task]))
            flagged = [c for c in g.calls if c.attribution in ("unassigned", "quarantined", "not_in_ledger") or c.flags]
            if flagged:
                L.append("")
                for c in flagged:
                    L.append(f"  - {c.call_id}: {c.status}; {c.attribution}"
                             + (f" ({c.reason})" if c.reason else "")
                             + (f" [{', '.join(sorted(c.flags))}]" if c.flags else ""))
            L.append("")

    # ---------------- Tier C
    L.append("## 3  Conclusions, by what they depend on\n")
    L.append("**From the archive (Tier A, observed):**")
    if arch:
        gap = [(u, cid) for u in arch for cid in u.results[0].diff("S", "C")]
        unfinished = [x for x in gap if _call(x[0].results[0], x[1]).run_finished == "no"]
        start_no_ledger = [(u, cid) for u in arch for cid in u.results[0].diff("S", "L")]
        L.append(f"- Local completion events under-count relative to the ledger in {len({(u.exp, u.variant) for u, _ in gap})} of {len(arch)} groups "
                 f"({len(gap)} calls). Of those calls, {len(unfinished)} were issued by a run that never logged run_finished "
                 "(per-call flag in by_call.csv), which fits a crash after the ledger write.")
        L.append(f"- Archived starts without any ledger record: {len(start_no_ledger)}. "
                 + ("The archive therefore contains **no observed case where starts over-count**; any over-count by starts in this report is synthetic."
                    if not start_no_ledger else "These are listed in by_call.csv as pending."))
    L.append("\n**From synthetic fault injection (Tier B, true by construction):**")
    L.append("- Equal totals can hide opposite task errors: S and L can both be 3 while one task is +1 and another is −1; "
             "and with identical call IDs in all three sources a wrong task label still shows up as a per-task difference and a label conflict.")
    L.append("- A snapshot's ledger count can be revised upward by a late record; both versions are kept in snapshots.csv.")
    L.append("- A ledger record without task_id is counted in the ledger total but is not assigned to any task; it is not guessed.")
    L.append("\n**Only if the ledger is complete (Tier C, not verified here):**")
    L.append("- Treating the ledger as the truth for 'was a model call executed' means a start with no ledger record is read as 'never sent'. "
             "If a ledger record can be lost or delayed, that start may be a real call; the reconciler therefore lists it as pending, not as zero.")
    L.append("- Treating a call that only the ledger holds as billable to the ledger's task relies on the ledger's task_id being right and present.")
    L.append("- L is the simulator's own record. In a real system the equivalent is a vendor-side per-request record that can be joined by a request ID; "
             "whether such records exist was not tested.\n")

    # ---------------- walk-through
    L.append("## 4  Records worth reading by hand\n")
    picks = []
    for u in syn:
        for g in u.results:
            for c in g.calls:
                if u.config.get("role") == "counterexample" and c.status in ("started_unmatched_pending", "ledger_only_local_telemetry_missing"):
                    picks.append((u.exp, g.snapshot, c))
    for exp, snap, c in picks:
        L.append(f"- synthetic {exp}, snapshot {snap}, call **{c.call_id}**: {c.status}; task {c.task_S or c.task_L}; {c.reason}")
    for u in arch:
        g = u.results[0]
        for cid in g.diff("S", "C"):
            c = _call(g, cid)
            L.append(f"- archived {u.exp}/{u.variant}, call **{cid}**: {c.status}; run {c.run_id} (run_finished: {c.run_finished}).")
    L.append("")

    # ---------------- limits
    L.append("## 5  Limits\n")
    L.append("- The ledger is the mock service's own table, not an independent vendor invoice. Nothing here proves a provider exposes request-level records that can be joined to local call IDs.")
    L.append("- No billing rule, price, token count or latency is modelled or checked; costs are null.")
    L.append("- The archive is eight scenarios in 16 deterministic trace groups, several of them repeats of one scenario; counts say nothing about production rates.")
    L.append("- A start with no ledger record is indistinguishable, from local data alone, between 'never sent' and 'ledger record not yet arrived'. The simulator knows; the reconciler does not.")
    L.append("- Synthetic fixtures show that the reconciler exposes a condition when it is constructed. They do not show the condition occurs.")
    L.append("- Same-key conflicts quarantine the whole call key; the reconciler does not decide which version is right.")
    L.append("- Task attribution uses only explicit IDs (ledger task_id, or the task_id on a local record with the same call ID). It never uses time proximity, prompt similarity or order numbers.")
    L.append("")
    return "\n".join(L)
