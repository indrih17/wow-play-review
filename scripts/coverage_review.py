"""Compact entry point for a whole-fight review. No automatic blame."""
from collections import Counter, defaultdict
from bisect import bisect_left
from windows import sec
from math import isfinite


def dot_gaps(events, actor, actions):
    """Observed removal to reapplication on the very same enemy, never an inferred expiry."""
    closed = {}
    gaps = []
    times = [d["seconds"] for d in actions]
    for e in events:
        if e["target"]==actor and e["event"] in ("UNIT_DIED","SPELL_RESURRECT"):
            closed.clear()
        if e["source"]!=actor or e["id"] not in ("164812","192090","451177"):
            continue
        if not e["target"].startswith(("Creature-","Vehicle-")):
            continue
        pair = e["id"],e["target"]
        if e["event"]=="SPELL_AURA_REMOVED":
            closed[pair]=e
        elif e["event"] in ("SPELL_AURA_APPLIED","SPELL_AURA_REFRESH"):
            earlier=closed.pop(pair,None)
            if not earlier or e["event"]!="SPELL_AURA_APPLIED":
                continue
            start,end = sec(earlier),sec(e)
            # Separate the applying cast at the end and recheck same-batch events.
            between = actions[bisect_left(times,start):bisect_left(times,end-.075)]
            gaps.append(dict(id=e["id"],target=e["target"],start=start,end=end,
                             removed=earlier["line"],applied=e["line"],
                             lines=[x["line"] for x in between],
                             ravage_up=[x["line"] for x in between if e["id"]=="451177"
                                         and x["before"].get("Ravage")=="1"]))
    return gaps


def insertions(casts, end, cooldowns, start=0):
    """Single-charge fixed cooldowns only. Keep both adjacent uses unchanged."""
    gcd = sorted((sec(x),float(x.get("success_s") or sec(x)),x["line"])
                 for x in casts.values() if x["kind"]=="gcd")
    results = {}
    for sid,cd in cooldowns.items():
        if not (sid.isdigit() and int(sid)>0 and type(cd) in (float,int) and isfinite(cd) and cd>0):
            raise ValueError("use positive spell IDs and finite cooldowns in seconds")
        used = sorted(float(x.get("success_s") or sec(x)) for x in casts.values()
                      if x["id"]==sid and x["kind"]!="companion")
        spans = []
        for prev,nxt in zip([None]+used,used+[None]):
            left = round(prev+cd,4) if prev is not None else start
            right = round(nxt-cd,4) if nxt is not None else end
            if left is None or right is None or left>right:
                continue
            gaps = []
            for (_,finish,a),(begin,_,b) in zip(gcd,gcd[1:]):
                # Conservative interior for a 1.5 s GCD on either side.
                lo,hi = round(max(left,finish+1.5),4),round(min(right,begin-1.5),4)
                if lo<=hi:
                    gaps.append(dict(first=lo,last=hi,between=[a,b]))
            spans.append(dict(first=left,last=right,previous=prev,following=nxt,
                              check_initial_ready=prev is None,interior_gaps=gaps,
                              gcd_lines=[k for t,_,k in gcd if left<=t<=right]))
        short=any(v-u<cd-.075 for u,v in zip(used,used[1:]))
        missing=[k for k,v in (("start",start),("end",end)) if v is None]
        results[sid]=dict(assumed_seconds=cd,windows=spans,shorter_observed=short,
                          missing_bounds=missing, uses=len(used),
                          status=("variable_or_wrong_cooldown" if short else
                                  "incomplete_bounds" if missing else
                                  "inspect" if spans else "no_fixed_slot"))
    return results

def summarize(run, events, casts, inventory, choices, cooldowns=None):
    actor = str(run["guid"])
    local = not run.get("url")
    end = run.get("duration_s")
    spans = {}
    for sid, v in inventory.items():
        lines = v["lines"]
        times = [sec(casts[k]) for k in lines]
        spans[sid] = dict(names=v["names"], count=len(lines), kinds=v["kinds"],
                          first_s=times[0] if times else None,
                          last_s=times[-1] if times else None,
                          tail_s=round(end-times[-1],4) if end and times else None,
                          kit=v["kit"])
    summary = dict(abilities=spans, duration_s=end, kit_verified_by_script=False)
    if cooldowns is None:
        cooldowns = {"204066":60} if choices and "204066" in inventory else {}
    if not isinstance(cooldowns,dict):
        raise ValueError("cooldowns must be a mapping")
    start = 0 if local else run.get("start_s")
    summary["bounds"] = dict(start=start, end=end, source=run.get("bounds_source"),
                             complete=start is not None and end is not None)
    summary["fixed_cooldowns"] = insertions(casts,end,cooldowns,start)
    if choices is None:
        return summary
    grouped = defaultdict(list)
    checks = defaultdict(list)
    for x in choices["leads"]:
        for reason in x["inspect"]:
            grouped[x["actual"]+" / "+reason].append(x["line"])
            checks[x["line"]].append(reason)
    summary["comparisons"] = grouped
    summary["signals"] = {}
    affected = defaultdict(dict)
    inc = choices["signals"]["Incarnation"]["windows"]
    for name,s in choices["signals"].items():
        by_result = defaultdict(list)
        burst = Counter()
        for w in s["windows"]:
            t = w["start"]
            if s["consumer_ids"] and w["outcome"] in ("removed","refresh","open"):
                for key in w["inspect"]:
                    affected[key][name] = dict(start=t, end=w["end"], outcome=w["outcome"])
            if any(j["start"]<t and j["end"] is not None and t<j["end"] for j in inc):
                burst[w["origin"]]+=1
            if w["outcome"]=="refresh":
                if not w["inspect"]:
                    label = "no_prior_candidate"
                elif "rage" not in w:
                    label = "prior_candidate"
                else:
                    label = next(k for k in ("at_least_40","unknown","below_40") if k in w["rage"])
                by_result[label].append(w["line"])
        summary["signals"][name] = dict(events=s["events"],outcomes=s["outcomes"],
            issues=s["issues"],in_closed_burst=burst,refresh_groups=by_result,
            coverage=("local" if local else "captured" if run.get("coverage",{}).get(
                {"441602":"ravage","93622":"gore","1301286":"claws","1308176":"dream",
                 "213708":"galactic","102558":"inc","1308647":"calling"}[s["id"]]) else "unknown"))
    # Keep one record per decision even when different effects compete for it.
    actions = choices["decisions"]
    summary["overlapping_choices"] = [
        dict(line=x["line"],seconds=x["seconds"],actual=x["actual"],
             checks=checks[x["line"]],signals=affected[x["line"]])
        for x in actions if x["line"] in affected and
        (len(affected[x["line"]])>1 or x["actual"] in ("213771","8921") and checks.get(x["line"]))]
    summary["without_direct_row"] = {
        sid:[k for k in v["lines"] if not casts[k].get("outcome_hits")]
        for sid,v in inventory.items() if sid in ("77758","33917","213771","441605","400254")
    }
    times = [d["seconds"] for d in actions]
    overflow, periodic, beam = [], defaultdict(Counter), []
    for e in events:
        t = sec(e)
        if local and e["target"]==actor and e.get("power_type")=="1" and float(e.get("overflow") or 0)>0:
            i = bisect_left(times,t-.015)
            overflow.append(dict(line=e["line"],seconds=t,amount=float(e["overflow"]),
                                 prior=[x["line"] for x in actions[max(0,i-3):i]]))
        if e["source"]!=actor:
            continue
        if e["event"]=="SPELL_PERIODIC_DAMAGE":
            periodic[e["id"]][e["target"]]+=1
        if e["event"] in ("SPELL_DAMAGE","SPELL_PERIODIC_DAMAGE") and e["id"] in ("414613","1270292"):
            beam.append(e)
    summary["rage_overflow"] = overflow if local and any(e.get("gain") for e in events) else None
    summary["ticks_by_target"] = periodic if local else None
    summary["observed_dot_gaps"] = dot_gaps(events,actor,actions) if local else None
    if local and "204066" in inventory:
        beams = {}
        for key in inventory["204066"]["lines"]:
            x = casts[key]
            t = float(x.get("success_s") or sec(x))
            hits = [e for e in beam if -.015<=sec(e)-t<14]
            beams[key]=dict(seconds=t,primary=sum(e["id"]=="1270292" and e["target"]==x["target"] for e in hits),
                            area_rows=sum(e["id"]=="414613" for e in hits),
                            area_times=len({sec(e) for e in hits if e["id"]=="414613"}),
                            area_targets=len({e["target"] for e in hits if e["id"]=="414613"}))
        summary["beam_nearby"] = beams
    summary["gaps_to_check"] = [x["line"] for x in casts.values() if x["kind"]=="gcd"
                                and float(x.get("gap_s") or 0)>1.65]
    return summary
