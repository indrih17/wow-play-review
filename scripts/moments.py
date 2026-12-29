"""Find events worth reading, then inspect one decision or a point without a cast."""
import argparse
import csv
import hashlib
import json
import math
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import review


def load(folder):
    report = json.loads((folder / "replay.json").read_text(encoding="utf-8"))
    if report["counts_match"] is False:
        raise ValueError("cast totals disagree, reconcile the source first")
    files = ["review.json", "events.csv", "decisions.csv", "gcd.csv", "rage_graph.json",
             "survival.jsonl", "impacts.jsonl"]
    hashes = {name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
              for name in files if (folder / name).is_file()}
    if report.get("files_sha256") != hashes:
        raise ValueError("missing or stale replay, run decisions.py again in the verified folder")
    run = json.loads((folder / "review.json").read_text(encoding="utf-8"))
    def rows(name):
        with (folder / name).open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))
    events = sorted(rows("events.csv"), key=lambda r: float(r["seconds"]))
    if len({r["line"] for r in events}) != len(events):
        raise ValueError("ambiguous event lines")
    return run, report, events, {r["line"]: r for r in rows("decisions.csv")}


def index(actor, report, events, casts, *, context_labels=(), include_context=False):
    """Keep the success line as the lookup key even for actions with starts."""
    groups = defaultdict(list)
    unmatched = {str(r["line"]) for r in report["unmatched_starts"]}
    spells = Counter()
    for event in events:
        kind, line = event["event"], event["line"]
        row = casts.get(line)
        markers = []
        if kind in ("UNIT_DIED", "SPELL_RESURRECT") and event["target"] == actor:
            markers.append(kind)
        if kind == "SPELL_INTERRUPT":
            markers.append("interrupt_done" if event["source"] == actor else "interrupt_received")
        if kind in ("SPELL_DISPEL", "SPELL_DISPEL_FAILED", "SPELL_STOLEN"):
            markers.append(kind)
        if kind == "SPELL_CAST_FAILED" and event["source"] == actor:
            markers.append("failed_attempt")
        if line in unmatched:
            markers.append("unmatched_start")
        if row:
            spells[row["id"]] += 1
            markers.extend(flag for flag in row["review"].split(" | ")
                           if flag and not flag.startswith("boundary:"))
            if row["kind"] in ("overlap", "unpaired", "unknown"):
                markers.append(row["kind"])
        for marker in markers:
            groups[marker].append(dict(line=line, seconds=float((row or event)["seconds"]),
                                       id=event["id"]))
    from rotation import inventory
    # A cast under a buff is ordinary context. Keep it searchable without
    # burying a late death under hundreds of proc rows in the first view.
    context = {k: len(v) for k,v in groups.items() if k in context_labels}
    first = ("UNIT_DIED", "SPELL_RESURRECT", "interrupt_received",
             "SPELL_DISPEL_FAILED", "failed_attempt", "unmatched_start")
    leads = {k: groups[k] for k in first if k in groups}
    leads.update((k, v) for k, v in groups.items() if include_context or k not in context)
    return dict(scope_note="Event anchors only. Check group outcomes, omissions and rotation separately even when leads is empty.",
                leads=leads, counts={k: len(v) for k,v in leads.items()},
                context_counts=context, observed_success_rows=spells, abilities=inventory(casts))


def group_rows(run, path, unit, left, right):
    """Include other actors only for one specified unit and the verified local attempt."""
    if "url" in run or not run.get("attempt_sha256"):
        raise ValueError("group context requires local extraction from the same advanced log")
    digest = hashlib.sha256()
    start = datetime.fromisoformat(run["time"])
    actor = str(run["guid"])
    needle = unit.encode()
    records = []
    for n, raw in enumerate(review.lines(dict(run, file=path)), 1):
        digest.update(raw)
        if needle not in raw:
            continue
        t = round((review.stamp(raw) - start).total_seconds(), 4)
        if not left <= t <= right:
            continue
        r = next(csv.reader([raw.split(b"  ", 1)[1].decode().strip()]))
        if len(r) < 9 or not review.relevant(r[0]) or unit not in (r[1], r[5]) or actor in (r[1], r[5]):
            continue
        item = dict(line=str(n), seconds=str(t), source=r[1], target=r[5], event=r[0],
                    scope="other_actors")
        if r[0].startswith(("SPELL_", "RANGE_", "DAMAGE_")) and not r[0].endswith("_ABSORBED") and len(r)>10:
            item.update(id=r[9], name=r[10])
        if r[0] in review.AFFECTED and len(r)>13:
            item.update(affected_id=r[12], affected_spell=r[13])
        records.append(item)
    if digest.hexdigest() != run["attempt_sha256"]:
        raise ValueError("group log differs from the original attempt")
    return records


def window(run, report, events, casts, *, line=None, at=None, before=6, after=4,
           group_log=None, unit=None):
    actor = str(run["guid"])
    if (line is None) == (at is None):
        raise ValueError("choose a single anchor")
    if not all(math.isfinite(x) and x >= 0 for x in (before, after)):
        raise ValueError("invalid window")
    anchor = None
    if line is not None:
        anchor = next((e for e in events if e["line"] == str(line)), None)
        if not anchor:
            raise ValueError("no event on this line")
        at = float(casts.get(str(line), anchor)["seconds"])
    if not math.isfinite(at):
        raise ValueError("invalid time")
    duration = run.get("duration_s") if not run.get("url") or run.get("bounds_source") else None
    if duration is not None and not 0 <= at <= duration:
        raise ValueError("time outside selected attempt")
    guard = report["guard_ms"] / 1000
    cutoff = round(at - guard, 4)
    left, right = round(at - before, 4), round(at + after, 4)
    boundaries = [float(e["seconds"]) for e in events if e["target"] == actor and
                  e["event"] in ("UNIT_DIED", "SPELL_RESURRECT")]
    previous = max((t for t in boundaries if t < at), default=None)
    following = min((t for t in boundaries if t > at), default=None)
    if previous is not None:
        left = max(left, previous)
    if at in boundaries:
        right = at
    elif following is not None:
        right = min(right, following)
    if group_log:
        extra = group_rows(run, group_log, unit, left, right)
        events = sorted(events + extra, key=lambda e: float(e["seconds"]))
    pre, uncertain, later = [], [], []
    for e in events:
        t = float(e["seconds"])
        if t < left or t > right or t == previous:
            continue
        # Local logs can place a hit just before the success of its own spell.
        own_hit = (anchor and str(line) in casts and e["source"] == actor
                   and e["id"] == anchor["id"] and e["event"] in review.IMPACTS
                   and round(at - .015, 4) <= t <= at)
        group = pre if t < cutoff and not own_hit else uncertain if t <= at else later
        item = {key: value for key, value in e.items() if value != ""}
        # A duration inferred from a future success was not visible at the time.
        if e["event"] == "CAST_START_ESTIMATE":
            continue
        if e["line"] in casts:
            item["classification"] = casts[e["line"]]["kind"]
        group.append(item)
    return dict(anchor_line=line, seconds=at, cutoff_exclusive=cutoff, context_unit=unit,
                attempt_duration_s=duration, bounds="unknown" if duration is None else "inside",
                evidence="recorded_rows" if pre or uncertain or later else "no_rows_in_window",
                previous_boundary=previous, ends_at_boundary=right in boundaries,
                boundary_in_guard=any(cutoff <= t <= at for t in boundaries),
                before=pre, unordered_at_anchor=uncertain, after=later)


def inspect(folder, *, line=None, at=None, before=6, after=4, group_log=None, unit=None,
            include_context=False):
    if bool(group_log) != bool(unit) or (group_log and at is None and line is None):
        raise ValueError("use --group-log with --unit GUID and --at or --line")
    run, report, events, casts = load(folder)
    actor = str(run["guid"])
    data = dict(actor=actor, counts_match=report["counts_match"], gaps=report["gaps"],
                guard_ms=report["guard_ms"], incoming_rows=report["incoming_rows"])
    if line is None and at is None:
        adapter = Path(__file__).resolve().parents[1] / "references" / f"{int(run['spec'])}.json"
        rules = json.loads(adapter.read_text(encoding="utf-8")) if adapter.is_file() else {}
        labels = {label for _, _, label in rules.get("inspect", [])}
        data.update(index(actor, report, events, casts, context_labels=labels,
                          include_context=include_context))
    else:
        data.update(window(run, report, events, casts, line=line, at=at, before=before, after=after,
                           group_log=group_log, unit=unit))
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--include-context", action="store_true",
                           help="also list each ordinary cast under tracked buffs")
    selection.add_argument("--line", type=int, help="event line, success anchors use decision time")
    selection.add_argument("--at", type=float, help="fight-relative seconds, even without an action")
    parser.add_argument("--before", type=float, default=6)
    parser.add_argument("--after", type=float, default=4)
    parser.add_argument("--group-log", type=Path, help="original local log for context")
    parser.add_argument("--unit", help="ally or enemy GUID for additional events")
    args = parser.parse_args()
    try:
        print(json.dumps(inspect(**vars(args)), ensure_ascii=False))
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
