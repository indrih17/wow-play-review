"""Compare individual Guardian decisions. Witnesses are leads, never verdicts."""
import json
from bisect import bisect_left, bisect_right
from collections import defaultdict
import windows
from windows import SPEND, CORE, REACTION, sec

MANGLE, THRASH, MOON, SWIPE = "33917", "77758", "8921", "213771"
PROCS = {**{k:v[0] for k,v in windows.SIGNALS.items()}, **windows.BURSTS}


def audit(actor, events, casts, swings=()):
    deaths = sorted(sec(e) for e in events if e["target"] == actor
                    and e["event"] in ("UNIT_DIED", "SPELL_RESURRECT"))
    life = lambda t: bisect_right(deaths, t)
    procs, uses, autos = defaultdict(list), defaultdict(list), defaultdict(list)
    for e in events:
        if e["target"] != actor or e["id"] not in PROCS:
            continue
        if e["event"] in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_REMOVED"):
            procs[life(sec(e)), PROCS[e["id"]]].append((sec(e), e["event"][11:], e["line"]))
    for seq in procs.values():
        seq.sort()
    for ms, target, _ in swings:
        autos[life(ms/1000)].append((ms/1000, target))
    rows = sorted(casts.values(), key=sec)
    for x in rows:
        t = float(x.get("success_s") or sec(x))
        if x["kind"] != "companion":
            uses[life(t), x["id"]].append(t)
    for seq in uses.values():
        seq.sort()
    gcd = [x for x in rows if x["kind"] == "gcd"]
    decisions, leads = [], []
    for i, x in enumerate(gcd):
        t, sid = sec(x), x["id"]
        n = life(t)
        snap = float(x.get("snapshot_s") or t)
        pre = {k: x.get(k, "?") for k in (*PROCS.values(), "Ironfur", "Bear",
               "rage_before_estimate", "rage_confidence", "rage_warning","rage_age_ms","rage_line",
               "targets_hit_previous_2s", "target_basis", "review")}
        ages = json.loads(x.get("aura_age_s") or "{}")
        pre["aura_age_s"] = ages
        after = dict(next_gcd=[y["line"] for y in gcd[i+1:i+4]
                              if life(sec(y)) == n and sec(y)-t <= 6])
        boundary = {}
        item = dict(line=x["line"], seconds=t, actual=sid, spell=x["spell"], target=x["target"],
                    before=pre, boundary=boundary, after=after, compare={})
        decisions.append(item)
        for u, target in autos[n]:
            if abs(u-t) <= 1.5:
                bucket = pre if u < snap else boundary if u <= t else after
                bucket.setdefault("swings", []).append(dict(offset_s=round(u-t, 4), target=target))
        if sid not in CORE:
            item["route"] = "inspect purpose separately"
            continue
        if (pre["Bear"] != "1" or x.get("form_boundary") == "True"
                or x.get("inc_boundary") == "True" or life(snap) != n
                or "life-boundary" in pre["review"]):
            item["route"] = "check form or boundary"
            continue
        item["route"] = "bear"
        checks = item["compare"]
        # Reconstruct each reset since the last use, including an earlier usable
        # reset when the latest refresh fell in the queue. No future inputs here.
        for button, key in ((MANGLE, "mangle"), (THRASH, "thrash")):
            if sid == button:
                continue
            age = x.get(key+"_age_s")
            last = t-float(age) if age not in (None, "") else None
            evidence = []
            if last is not None and t-last >= 6:
                evidence.append("base elapsed")
            sources = ["AnsweredCalling", "Incarnation"]
            if button == MANGLE:
                sources.append("Gore")
            for name in sources:
                for u, kind, line in reversed(procs[n, name]):
                    if u >= snap:
                        continue
                    if last is not None and u <= last+.015:
                        break
                    if kind == "REMOVED":
                        break
                    if kind == "REFRESH" and name != "Gore":
                        continue
                    if t-u > REACTION and pre[name] == "1":
                        evidence.append(name+" "+line)
                        break
            # At the nominal hasted cooldown edge the server can still be
            # several ms short. Keep this separate from reset evidence.
            cadence = None
            if last is not None and not evidence and pre["Incarnation"] in ("0", "1"):
                steps = 2 if pre["Incarnation"] == "1" else 4
                recent = gcd[max(0, i-steps):i]
                if (len(recent) == steps and abs(sec(recent[0])-last) < .001
                        and life(last) == n and recent[0]["id"] == button
                        and all(y.get("Incarnation") == pre["Incarnation"] and
                                y.get("inc_boundary") != "True" for y in recent)):
                    cadence = steps
            checks[button] = dict(age_s=age, witnesses=evidence, nominal_gcd_edge=cadence)
        for button, name in ((MOON, "GalacticGuardian"), ("spender", "DreamConduit")):
            if (button == "spender" and sid in SPEND) or sid == button:
                continue
            checks[button] = dict(proc=pre[name], age_s=ages.get(name))
        reasons = []
        if sid!="441605":
            checks["441605"]=dict(proc=pre["Ravage"],age_s=ages.get("Ravage"),
                                  rage=windows.resource(x))
            if pre["Ravage"]=="1" and ages.get("Ravage",0)>REACTION and windows.resource(x)=="at_least_40":
                reasons.append("Ravage vs current button and next mitigation")
        if sid != THRASH and checks[THRASH]["witnesses"]:
            reasons.append("Thrash")
        if sid in SPEND | {MOON, SWIPE} and checks[MANGLE]["witnesses"]:
            reasons.append("Mangle")
        if sid in (MOON, SWIPE, MANGLE) and pre["DreamConduit"] == "1" and (
                pre["AnsweredCalling"] == "0" and ages.get("DreamConduit", 0) > REACTION
                and pre["rage_confidence"] == "estimated" and not pre["rage_warning"]
                and float(pre["rage_before_estimate"] or 0) >= 40):
            reasons.append("Dream Conduit spender")
        if sid == SWIPE and pre["GalacticGuardian"] == "1" and ages.get("GalacticGuardian", 0) > REACTION:
            reasons.append("Moonfire")
        if (sid in (SWIPE,MOON) and pre["GorestainedClaws"]=="1"
                and ages.get("GorestainedClaws",0)>REACTION and checks[MANGLE]["witnesses"]):
            reasons.append("empowered Mangle")
        if sid in SPEND and (pre["DreamConduit"] == "0" or pre["AnsweredCalling"] == "1"):
            reasons.append("check spender vs saving Rage or Ironfur")
        if sid in SPEND | {MOON, SWIPE}:
            for b, label in ((THRASH, "Thrash"), (MANGLE, "Mangle")):
                if checks[b]["nominal_gcd_edge"]:
                    reasons.append(label+" timing only")
        if reasons:
            leads.append(dict(line=x["line"], seconds=t, actual=sid, inspect=reasons))
        # Later evidence must not decide whether an alternative was available.
        for button in (MANGLE, THRASH, MOON, *sorted(SPEND)):
            times = uses[n, button]
            j = bisect_right(times, t)
            if j < len(times) and times[j]-t <= 12:
                after.setdefault("next_use", {})[button] = times[j]
        for name in PROCS.values():
            seq = procs[n, name]
            j = bisect_left(seq, (snap,))
            while j < len(seq) and seq[j][0] <= t:
                boundary.setdefault("aura_events", []).append((name, *seq[j]))
                j += 1
            if j < len(seq) and seq[j][0]-t <= 12:
                after.setdefault("aura_events", {})[name] = seq[j]
    signals = windows.index(actor,events,casts,decisions)
    refreshes = [dict(proc=name,line=w["end_line"],seconds=w["end"],since=w["start"],inspect=w["inspect"])
                 for name,signal in signals.items() for w in signal["windows"] if w["outcome"]=="refresh"]
    return dict(decisions=decisions, leads=leads, signals=signals,
                refreshes=sorted(refreshes, key=lambda a:a["seconds"]))
