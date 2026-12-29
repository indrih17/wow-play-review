"""Event-to-action index. A link is evidence to inspect, never a verdict."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict

# Aura, short label, possible consuming successful casts.
SIGNALS = {"441602": ("Ravage", {"441605"}),
           "93622": ("Gore", {"33917"}),
           "1301286": ("GorestainedClaws", {"33917"}),
           "1308176": ("DreamConduit", {"6807", "400254", "441605"}),
           "213708": ("GalacticGuardian", {"8921"})}
BURSTS = {"1308647":"AnsweredCalling", "102558":"Incarnation"}
SPEND = {"6807","400254","441605"}
CORE = SPEND | {"33917","77758","8921","213771","204066"}
REACTION = .45
EDGE = .075


def sec(x):
    return float(x["seconds"])


def local_rage(rows, events, actor):
    """Advanced v22 samples in tenths. Do not spend the current cast's own gain."""
    samples = []
    for e in events:
        t = sec(e)
        if e["target"] == actor and (e["event"] in ("UNIT_DIED","SPELL_RESURRECT")
                or (e["id"]=="5487" and e["event"].startswith("SPELL_AURA_"))):
            samples.append((t,None,e["line"]))
        elif e.get("power"):
            value = None
            if (e.get("power_type")=="1" and e["power"].isdigit()
                    and e.get("max_power","").isdigit()
                    and 0 <= int(e["power"]) <= int(e["max_power"]) <= 2000):
                value = int(e["power"])/10
                if e["event"]=="SPELL_CAST_SUCCESS" and e.get("cost")!="0":
                    # Spend snapshots can precede the debit. Extra costs vary.
                    value = None
                    if e["id"]=="192081" and e.get("cost")=="400" and int(e["power"])>=400:
                        value = (int(e["power"])-400)/10
            samples.append((t,value,e["line"]))
    times = [s[0] for s in samples]
    totals = Counter()
    for x in rows:
        t = sec(x)
        i = bisect_left(times,round(t-.015,4))-1
        val,age,line = "", "", ""
        warning = "missing"
        if i>=0 and x.get("Bear") in (1,"1") and x.get("form_boundary") not in (True,"True"):
            u,v,line = samples[i]
            age = round((t-u)*1000,1)
            warning = "stale" if age>1500 else "unresolved"
            if v is not None and age<=1500:
                val,warning = v,""
                if any(w!=v for _,w,_ in samples[i+1:bisect_left(times,t)]):
                    warning = "boundary"
                if any(w is None and key!=x["line"] for _,w,key in
                       samples[bisect_left(times,t):bisect_right(times,t)]):
                    warning = "boundary"
        totals[warning or "estimated"] += 1
        x.update(rage_before_estimate=val,rage_basis="v22_prior",rage_line=line,
                 rage_age_ms=age,rage_warning=warning,
                 rage_confidence="estimated" if not warning else "review")
    return dict(basis=totals)


def resource(x):
    if x.get("rage_confidence")!="estimated" or x.get("rage_warning"):
        return "unknown"
    value = x.get("rage_before_estimate")
    if value in ("",None,"?"):
        return "unknown"
    return "at_least_40" if float(value)>=40 else "below_40"


def index(actor, events, casts, decisions, signals=SIGNALS):
    """Split at each gain, refresh and life boundary. Keep open and orphan events."""
    spells = {**signals, **{k:(v,set()) for k,v in BURSTS.items()}}
    stops = sorted(sec(e) for e in events if e["target"]==actor and
                   e["event"] in ("UNIT_DIED","SPELL_RESURRECT"))
    life = lambda t: bisect_right(stops,t)
    rows = sorted(casts.values(),key=sec)
    stamps = [d["seconds"] for d in decisions]
    output = {}
    for sid,(name,consumers) in spells.items():
        gains, issues, windows = Counter(), [], []
        uses = [x for x in rows if x["id"] in consumers and x["kind"]!="companion"]
        used = set()
        active = None
        def close(end,reason,line):
            start = sec(active)
            w = dict(start=start, line=active["line"], origin=active["event"][11:],
                     end=end, end_line=line, outcome=reason, inspect=[], edge=[], other=[])
            windows.append(w)
            if reason=="removed" and consumers:
                near = [x for x in uses if abs(float(x.get("success_s") or sec(x))-end)<=EDGE
                        and life(sec(x))==life(start) and sec(x)>=start-.015
                        and life(end)==life(start) and x["line"] not in used]
                if len(near)==1:
                    w.update(consumer=near[0]["line"], outcome="paired")
                    used.add(near[0]["line"])
                elif near:
                    issues.append(dict(line=line,reason="ambiguous consumer"))
            stop = bisect_right(stamps,end) if end is not None else len(stamps)
            for d in decisions[bisect_right(stamps,start):stop]:
                t,key = d["seconds"],d["line"]
                if life(t)!=life(start) or key==w.get("consumer"):
                    continue
                if d["route"]!="bear" or d["actual"] not in CORE or d["actual"] in consumers:
                    w["other"].append(key)
                elif t-start<=REACTION or (end is not None and end-t<=EDGE) or d["before"].get(name)!="1":
                    w["edge"].append(key)
                else:
                    w["inspect"].append(key)
            if name in ("Ravage","DreamConduit"):
                w["rage"] = dict(Counter(resource(casts[k]) for k in w["inspect"]))
            return w

        for e in events:
            if e["target"]!=actor or e["id"]!=sid or not e["event"].startswith("SPELL_AURA_"):
                continue
            t,kind = sec(e),e["event"][11:]
            if active and life(sec(active))!=life(t):
                close(stops[life(sec(active))],"life",None)
                active = None
            if t in stops or kind not in ("APPLIED","REFRESH","REMOVED"):
                issues.append(dict(line=e["line"],reason="boundary or stacks"))
                continue
            gains[kind]+=1
            if active:
                close(t,{"APPLIED":"reapplied","REFRESH":"refresh","REMOVED":"removed"}[kind],e["line"])
                if kind=="APPLIED" or sec(active)==t:
                    issues.append(dict(line=e["line"],reason="reapplied or tied"))
            elif kind!="APPLIED":
                issues.append(dict(line=e["line"],reason="missing start"))
            active = None if kind=="REMOVED" else e
        if active:
            n = life(sec(active))
            if n<len(stops):
                close(stops[n],"life",None)
            else:
                close(None,"open",None)
        outcomes = Counter(w["outcome"] for w in windows)
        output[name] = dict(id=sid, events=gains, outcomes=outcomes, issues=issues,
                            consumer_ids=sorted(consumers), windows=windows)
    return output
