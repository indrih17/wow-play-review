"""Replay observed events strictly before each decision. No simulated data in observed state."""
import csv,hashlib,json
from bisect import bisect_left,bisect_right
from pathlib import Path
from collections import Counter,defaultdict,deque

SUCCESS="SPELL_CAST_SUCCESS"
LIFE_EVENTS = ("UNIT_DIED", "SPELL_RESURRECT")
def seconds(r):return round(float(r["seconds"]),4)

def known_target(value):
    return str(value).strip().lower() not in ("", "0", "-1", "?", "nil", "none", "null", "unknown", "0000000000000000")


def classify(events, g, rules):
    casts = []
    by_spell = defaultdict(list)
    boundaries = sorted(seconds(r) for r in events if r["target"] == g and r["event"] in LIFE_EVENTS)
    for r in events:
        if r["source"] != g or r["event"] not in (SUCCESS, "SPELL_DAMAGE", "SPELL_ABSORBED"):
            continue
        t = seconds(r)
        i = bisect_left(boundaries, t)
        # A boundary batch may contain rows from either side. Never pair through it.
        r["life"] = None if i < len(boundaries) and boundaries[i] == t else i
        if r["event"] != SUCCESS:
            continue
        r["category"] = next((k for k in ("gcd", "off", "triggered")
                              if int(r["id"]) in rules.get(k, [])), "unknown")
        casts.append(r)
        if r["life"] is not None:
            by_spell[r["life"], r["id"], r["target"]].append(r)

    candidates = {}
    uses = Counter()
    for r in casts:
        main = rules.get("companions", {}).get(r["id"])
        if not main:
            continue
        r["category"] = "unpaired"
        if not known_target(r["target"]):
            continue
        matches = [m["line"] for m in by_spell[r["life"], main, r["target"]]
                   if abs(seconds(m) - seconds(r)) <= .050001]
        uses.update(matches)
        if len(matches) == 1:
            candidates[r["line"]] = matches[0]
    for r in casts:
        match = candidates.get(r["line"])
        if match and uses[match] == 1:
            r["category"] = "companion"
            r["paired"] = match
    return casts


def link_starts(events, actor):
    """Prefer a real start within the current life. Never cross an observed cancellation."""
    pending = defaultdict(dict)
    last_gcd = None
    last_start = None
    # Events from different tables do not carry a reliable within-ms order.
    stops = {seconds(r) for r in events if r["target"] == actor
             and r["event"] in (*LIFE_EVENTS, "SPELL_INTERRUPT")}
    failures = {(seconds(r), r["id"]) for r in events
                if r["source"] == actor and r["event"] == "SPELL_CAST_FAILED"}
    for r in events:
        kind, sid = r["event"], r["id"]
        t = seconds(r)
        if t in stops:
            pending.clear()
            last_start = None
            continue
        if r["source"] != actor:
            continue
        if (t, sid) in failures:
            pending.pop(sid, None)
        elif kind in ("SPELL_CAST_START", "CAST_START_ESTIMATE"):
            pending[sid][kind] = r
            if kind == "SPELL_CAST_START":
                last_start = t
        elif kind == SUCCESS:
            starts = pending.pop(sid, {})
            valid = [s for s in starts.values() if 0 < seconds(r) - seconds(s) <= 15]
            intervening = last_gcd
            if r.get("category") == "gcd":
                last_gcd = seconds(r)
            if not valid:
                continue
            observed = next((s for s in valid if s["event"] == "SPELL_CAST_START"), None)
            start = observed or valid[0]
            if intervening is not None and seconds(start) < intervening < seconds(r):
                r["timing_flag"] = "start-intervening-gcd"
                continue
            if last_start is not None and seconds(start) < last_start < seconds(r):
                r["timing_flag"] = "start-intervening-start"
                continue
            if (known_target(start["target"]) and known_target(r["target"])
                    and start["target"] != r["target"]):
                r["timing_flag"] = "start-target-conflict"
                continue
            r["start"] = start
            if observed and any(round(abs(seconds(s) - seconds(start)),4) > .015 for s in valid):
                r["timing_flag"] = "start-estimate-conflict"


def outcomes(events, casts, actor, wcl):
    """Keep proximity evidence only where one success could own a given row."""
    groups = defaultdict(list)
    for r in casts:
        if r["id"] in ("77758", "33917", "213771", "441605","400254","6807") and r["life"] is not None:
            groups[r["life"], r["id"]].append(r)
    times = {key: list(map(seconds, rows)) for key, rows in groups.items()}
    counts = defaultdict(Counter)
    ambiguous = set()
    for h in events:
        if h["source"] != actor or h["event"] not in ("SPELL_DAMAGE", "SPELL_ABSORBED"):
            continue
        if h["event"] == "SPELL_ABSORBED" and not wcl:
            continue
        key = h["life"], h["id"]
        if key not in times:
            continue
        t = seconds(h)
        first = bisect_left(times[key], round(t - .250, 4))
        end = bisect_right(times[key], round(t + .015, 4))
        if end - first == 1:
            counts[groups[key][first]["line"]][h["event"]] += 1
        elif end > first:
            ambiguous.update(r["line"] for r in groups[key][first:end])
    return counts, ambiguous


def output(folder,name,rows):
    # Prevent spreadsheet formula evaluation in untrusted report strings.
    rows=[{k:("'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v) for k,v in row.items()} for row in rows]
    with (folder/name).open("w",encoding="utf-8-sig",newline="") as stream:
        if not rows:return
        writer=csv.DictWriter(stream,fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

def initial_bear(run,events):
    """Bracket an already active form between a bear-only cast and first removal."""
    if (int(run["spec"])!=104 or not run.get("url") or not run.get("coverage",{}).get("bear")
            or run.get("page_overlaps") or {"bear","casts"}.intersection(run.get("gaps",{}))):
        return None
    actor=str(run["guid"])
    anchor=None
    shift=None
    for r in events:
        if r["target"]==actor:
            if r["event"] in LIFE_EVENTS:
                return None
            if r["id"]=="5487" and r["event"].startswith("SPELL_AURA_"):
                if (anchor and r["event"]=="SPELL_AURA_REMOVED" and seconds(anchor)<seconds(r)
                        and shift in (None,seconds(r))):
                    return dict(after=seconds(anchor),until=seconds(r),lines=[anchor["line"],r["line"]])
                return None
        if r["source"]==actor and r["event"]==SUCCESS:
            if r["id"] in {"5487","768","783","24858"}:
                if r["id"]=="5487":
                    return None
                # WCL can list the Cat Form cast before Bear removal in the same batch.
                if shift is None:
                    shift=seconds(r)
            elif r["id"]=="33917" and not anchor:
                anchor=r
    return None

def replay(folder,custom=None):
    if not all((folder / f).is_file() for f in ("review.json", "events.csv")):
        raise ValueError("Missing replay inputs. Check the extraction result and --out directory. For local boss encounters use review.py --mode boss.")
    run=json.loads((folder/"review.json").read_text(encoding="utf-8"))
    g=str(run["guid"])
    spec=int(run["spec"])
    adapter=Path(__file__).resolve().parent.parent/"references"/(str(spec)+".json")
    rules=json.loads(adapter.read_text(encoding="utf-8")) if adapter.exists() else {}
    if custom is not None:
        import episodes
        rules=episodes.validate(custom,run)
    names=rules.get("auras",{})
    with (folder/"events.csv").open(encoding="utf-8-sig") as file:
        events=list(csv.DictReader(file))
    events.sort(key=seconds)
    bear_interval=initial_bear(run,events)
    casts=classify(events,g,rules)
    link_starts(events, g)
    linked = {r["start"]["line"] for r in casts if "start" in r}
    unmatched_starts = [dict(seconds=seconds(r), line=r["line"], id=r["id"])
                        for r in events if r["source"] == g and r["event"] == "SPELL_CAST_START"
                        and r["line"] not in linked]
    counts, ambiguous = outcomes(events, casts, g, run.get("url")) if spec == 104 else ({}, set())
    def target_count(spell, when):
        # A local impact can precede its own CAST_SUCCESS by a few ms.
        # Keep that hit available for the next action, not as evidence for itself.
        earliest = round(when - .015, 4)
        targets = {target for stamp,target,sid in recent if sid != spell or stamp < earliest}
        if not targets or any(not known_target(target) for target in targets):
            return "", "unknown"
        labels = sum(target.startswith("label:") for target in targets)
        if 0 < labels < len(targets):
            return "", "mixed"
        return len(targets), "labels" if labels else "ids"

    decisions=defaultdict(list)
    for r in casts:
        decisions[seconds(r.get("start",r))].append(r)
    timeline=defaultdict(list)
    # WCL effects can precede their own success by several ms. Use a blind band
    # before the decision, but measure ages against the original timestamps.
    guard=.015 if run.get("url") else 0
    for r in events:timeline[seconds(r)].append(r)
    for when in decisions:timeline[round(when-guard,4)]
    before=defaultdict(set)
    for r in events:
        if r["target"]==g and r["event"].startswith("SPELL_AURA_"):
            before[seconds(r)].add(r["id"])
    nearby=sorted(before)
    boundaries=sorted(seconds(r) for r in events if r["target"]==g
                      and r["event"] in LIFE_EVENTS)
    last={}
    last_gcd=None
    observed={}
    changed={}
    recent=deque()
    gains=deque()
    result=[]
    sample=None
    reset=None
    dead=None
    windows=[]
    interrupted=[]
    opened=None
    for tick in sorted(timeline):
        batch=timeline[tick]
        t=round(tick+guard,4)
        cutoff=round(t-2,4)
        while recent and recent[0][0]<cutoff:recent.popleft()
        while gains and gains[0][0]<cutoff:gains.popleft()
        tied=set()
        for z in nearby[bisect_left(nearby,tick):bisect_right(nearby,t)]:tied.update(before[z])
        life_boundary=bisect_left(boundaries,tick)<bisect_right(boundaries,t)
        if life_boundary and decisions[t]:
            # The snapshot predates a life boundary. Do not copy the old state
            # into this decision. The actual death still terminates its window below.
            last.clear();observed.clear();changed.clear();recent.clear();gains.clear()
            last_gcd=reset=sample=None
        overlap = (sum(x["category"]=="gcd" for x in decisions[t]) > 1
                   or (last_gcd is not None and round(t-last_gcd,4) < .72))
        for r in decisions[t]:
            sid=r["id"]
            flags = [r["timing_flag"]] if "timing_flag" in r else []
            cat=r["category"]
            if cat=="gcd" and overlap:
                cat="overlap"
                flags.append("check-shift-or-trigger")
            if dead is not None:flags.append("first-action-after-death")
            if life_boundary:flags.append("life-boundary")
            if tied:flags.append("boundary:"+"/".join(sorted(tied)))
            state={label:observed.get(key,"?") for key,label in names.items()}
            if (bear_interval and state.get("Bear")=="?" and
                    bear_interval["after"]<tick and t<bear_interval["until"] and not life_boundary):
                state["Bear"]=1
                flags.append("bear-inferred-from-mangle-and-removal")
            for spell,aura,label in rules.get("inspect",[]):
                if sid==spell and observed.get(aura,0)>0 and aura not in tied:flags.append(label)
            def age(key):
                return round(t-last[key],4) if key in last else ""
            def ready(key,base):
                if key not in last:return "?"
                if key=="33917" and reset is not None and reset>last[key] and t-last[key]<base:
                    return "reset evidence" if t-reset>.15 else "recent proc"
                if t-last[key]>=base:return "base elapsed"
                return "?"
            # Cast outcome is stored separately and never used for the pre-action state.
            hits = counts.get(r["line"], {})
            if r["line"] in ambiguous:
                flags.append("outcome-ambiguous")
            target_total, target_basis = target_count(sid, t)
            row=dict(seconds=t,success_s=seconds(r),line=r["line"],id=sid,spell=r["name"],target=r["target"],
                     kind=cat,paired_line=r.get("paired",""),clock=r.get("start",r)["event"],
                     start_line=r.get("start",{}).get("line",""),
                     snapshot_s=tick,
                     previous_gcd_s=last_gcd if last_gcd is not None else "",gap_s=round(t-last_gcd,4) if last_gcd is not None else "",
                     since_same_cast=age(sid),**state,
                     aura_age_s=json.dumps({names[k]:round(t-v,4) for k,v in changed.items() if observed.get(k)},separators=(",",":")),
                     last_power=sample[0] if sample else "?",power_age_s=round(t-sample[1],4) if sample else "",
                     power_type=sample[2] if sample else "",power_cap=sample[3] if sample else "",
                     rage_gains_2s=sum(v for _,v in gains) if not life_boundary and isinstance(run.get("coverage"), dict) and run["coverage"].get("rage") else "",
                     targets_hit_previous_2s=target_total,target_basis=target_basis,
                     outcome_hits=hits.get("SPELL_DAMAGE",""), outcome_absorbed=hits.get("SPELL_ABSORBED",""),
                     review=" | ".join(flags))
            if spec==104:
                row.update(form_boundary="5487" in tied,
                           inc_boundary="102558" in tied or life_boundary,
                           Ironfur_active=int(bool(observed["192081"])) if "192081" in observed else "?",
                           mangle_age_s=age("33917"),thrash_age_s=age("77758"),ironfur_age_s=age("192081"),
                           mangle_evidence=ready("33917",6),thrash_evidence=ready("77758",6),
                           gore_since_mangle_s=round(t-reset,4) if reset is not None else "")
            result.append(row)
        for r in decisions[t]:
            if r["category"]=="gcd" and not overlap:last_gcd=t
        t=tick
        transitions = {r["event"] for r in batch if r["target"]==g and r["event"] in LIFE_EVENTS}
        if transitions:
            death = "UNIT_DIED" in transitions
            if opened is not None:
                interrupted.append(dict(start=opened, end=t, reason="death" if death else "resurrection"))
            last.clear();observed.clear();changed.clear();recent.clear();gains.clear()
            reset=sample=last_gcd=opened=None
            if death:
                dead=t
            # Retain casts as observed actions, but carry no ambiguous state out of this batch.
            continue
        for r in batch:
            sid,k=r["id"],r["event"]
            if r["source"]==g:
                if k==SUCCESS:
                    last[sid]=t
                    dead=None
                    if sid=="33917":reset=None
                    if r["power"]:sample=(r["power"],t,r["power_type"],r["max_power"])
                if k=="SPELL_DAMAGE" and r["target"]!=g:
                    recent.append((t," ".join(r["target"].split()),sid))
            if r["target"]!=g:continue
            if k=="RAGE_GAIN":gains.append((t,int(r["dose"])))
            if sid not in names or not k.startswith("SPELL_AURA_"):continue
            if k=="SPELL_AURA_REMOVED":observed[sid]=0
            elif k.endswith("_DOSE") and r["dose"]:observed[sid]=int(r["dose"])
            elif k.endswith("_DOSE") and sid=="192081":observed[sid]="?"
            elif k=="SPELL_AURA_APPLIED":observed[sid]=1
            elif k=="SPELL_AURA_REFRESH":
                # Refresh confirms activity but cannot establish a stack count.
                observed[sid]=observed.get(sid) or ("?" if spec==104 and sid=="192081" else 1)
            else:continue
            changed[sid]=t
            if sid=="93622" and k in ("SPELL_AURA_APPLIED","SPELL_AURA_REFRESH"):reset=t
            if spec == 104 and sid=="102558":
                if k=="SPELL_AURA_APPLIED":
                    if opened is not None:
                        interrupted.append(dict(start=opened, end=t, reason="reapplied"))
                    opened=t
                if k=="SPELL_AURA_REMOVED" and opened is not None:
                    windows.append([opened,t])
                    opened=None
    gcd=[r for r in result if r["kind"]=="gcd"]
    for row in result:
        row["closed_inc_window"]=next((i for i,(start,end) in enumerate(windows,1)
            if not row.get("inc_boundary") and start < row["seconds"] < end),"")
    canonical=Counter(x["id"] for x in result if x["kind"]!="companion")
    expected=Counter(run.get("expected",{}))
    closed=Counter(x["id"] for x in gcd if x["closed_inc_window"])
    report=dict(guard_ms=round(guard*1000),raw=len(casts),categories=Counter(x["kind"] for x in result),canonical=sum(canonical.values()),
                counts_match=canonical==expected if expected else None,
                missing=expected-canonical,extra=canonical-expected if expected else {},closed_windows=windows,
                open_window=opened,in_closed_windows=closed,gcd_count=len(gcd),gcd_with_power_sample=sum(r["last_power"]!="?" for r in gcd))
    report["coverage"] = run.get("coverage", {})
    report["target_basis"] = Counter(r["target_basis"] for r in gcd)
    report["gaps"] = run.get("gaps", {})
    for key in ("page_overlaps","cast_target_issues","impact_results"):
        report[key]=run.get(key, {} if key=="impact_results" else [])
    report["life_boundary_actions"]=sum("life-boundary" in r["review"] for r in result)
    if spec==104:
        report["inferred_bear_interval"]=bear_interval
        report["uncertain_inc_gcd"]=Counter(r["id"] for r in gcd if r["inc_boundary"])
        report["ironfur_active_unknown_stacks"]=sum(r["Ironfur_active"]==1 and r["Ironfur"]=="?" for r in gcd)
    report["profile_issue"] = run.get("profile_issue")
    report["unpaired_or_unknown"] = sum(r["kind"] in ("unknown", "unpaired") for r in result)
    report["timing_conflicts"] = sum("timing_flag" in r for r in casts)
    report["unmatched_starts"] = unmatched_starts
    report["interrupted_windows"] = interrupted
    report["incoming_rows"] = sum(r["target"] == g and r["event"] in
                                  ("DAMAGE_TAKEN", "SWING_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "RANGE_DAMAGE",
                                   "ENVIRONMENTAL_DAMAGE", "DAMAGE_SPLIT", "DAMAGE_SHIELD") for r in events)
    if spec==104 and not run.get("url") and (run.get("version") or "").startswith("COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,"):
        from windows import local_rage
        report["rage"]=local_rage(result,events,g)
    if spec==104 and run.get("url"):
        from rage import annotate
        path=folder/"rage_graph.json"
        from wcl import parse
        try:
            pages=[]
            if path.exists():
                graph=json.loads(path.read_text(encoding="utf-8"))
                if parse(graph["url"])!=parse(run["url"]) or graph["terminal"] is not True:
                    raise ValueError("wrong Rage scope")
                pages=graph["pages"]
                if not isinstance(pages,list) or not pages:
                    raise ValueError("missing Rage windows")
            report["rage"]=annotate(result,events,g,pages)
            if report["rage"]["conflicting_intervals_ms"]:
                report["gaps"]["rage_graph"]="inconsistent overlapping intervals, affected estimates withheld"
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            # Keep the cast timeline but discard the entire untrusted graph.
            report["rage"] = annotate(result, events, g, [])
            if isinstance(report["coverage"],dict):report["coverage"].pop("rage_graph",None)
            report["gaps"]["rage_graph"] = str(exc)
            print("Rage graph excluded:", exc)
        print("Rage",report["rage"])
    if custom is not None:
        report["custom_rules"]=rules
    output(folder,"decisions.csv",result)
    output(folder,"gcd.csv",gcd)
    report["files_sha256"] = {
        name: hashlib.sha256((folder/name).read_bytes()).hexdigest()
        for name in ("review.json", "events.csv", "decisions.csv", "gcd.csv", "rage_graph.json",
                     "survival.jsonl", "impacts.jsonl")
        if (folder/name).is_file()
    }
    (folder/"replay.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(folder.name,len(casts),report["categories"],"counts match",report["counts_match"],
          "unmatched starts",len(unmatched_starts))
    if spec == 104:
        print("Incarnation closed",len(windows),"interrupted",len(interrupted),"open",int(opened is not None),
              "Thrash/Mangle in closed windows",closed["77758"],closed["33917"])
    if expected and canonical!=expected:raise ValueError("cast totals disagree, inspect replay.json")
    return report

if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--rules",type=Path,help="verified per-spec JSON for a non-Guardian replay")
    args = parser.parse_args()
    try:
        replay(args.folder,json.loads(args.rules.read_text(encoding="utf-8-sig")) if args.rules else None)
    except ValueError as exc:
        parser.error(str(exc))
