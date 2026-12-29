"""Compact inspection queue. A candidate is not a verdict or an extra cast."""
from collections import defaultdict
from bisect import bisect_right
import re
from windows import sec, REACTION, EDGE


def validate(rules,run):
    """Data only. Bind non-Guardian button and proc definitions to this spec and patch."""
    patch=run.get("patch") or (run.get("version","").split(",")+[""]*6)[5]
    if (not isinstance(rules,dict) or int(run["spec"])==104 or rules.get("spec")!=int(run["spec"])
            or not patch or patch=="unknown" or rules.get("patch")!=patch
            or not isinstance(rules.get("source"),str) or not rules["source"].strip()):
        raise ValueError("verify rule evidence, non-Guardian spec and patch")
    seen=set()
    for key in ("gcd","off","triggered"):
        ids=rules.get(key,[])
        if (not isinstance(ids,list) or any(type(i)!=int or i<=0 for i in ids)
                or len(set(ids))!=len(ids) or seen.intersection(ids)):
            raise ValueError("invalid or duplicate spell classification")
        seen.update(ids)
    if not rules.get("gcd") or set(rules)-{"spec","patch","source","gcd","off","triggered","signals","cooldowns"}:
        raise ValueError("supply verified GCD buttons and supported fields only")
    signals=rules.get("signals",{})
    if not isinstance(signals,dict):
        raise ValueError("invalid signals")
    for sid,rule in signals.items():
        if (not re.fullmatch("[1-9][0-9]*",sid) or not isinstance(rule,dict)
                or not isinstance(rule.get("name"),str) or not rule["name"].strip()):
            raise ValueError("invalid aura or label")
        for key in ("consumers","fillers"):
            ids=rule.get(key)
            if not isinstance(ids,list) or not ids or any(type(i)!=int or i not in rules["gcd"] for i in ids):
                raise ValueError("verify consumer and filler spell IDs")
        if set(rule["consumers"]) & set(rule["fillers"]):
            raise ValueError("a consumer cannot be its own filler")
    from coverage_review import insertions
    cd=rules.get("cooldowns",{})
    if not isinstance(cd,dict) or any(k not in {str(i) for i in rules["gcd"]+rules.get("off",[])} for k in cd):
        raise ValueError("unknown cooldown button")
    insertions({},None,cd)
    return rules


def custom(run,events,casts,rules):
    """Track single-charge, self-buff windows. Preserve open or interrupted cases."""
    rows=sorted((r for r in casts.values() if r["kind"]=="gcd"),key=sec)
    starts=[sec(r) for r in rows]
    out={}
    for sid,rule in rules.get("signals",{}).items():
        names={str(i) for i in rule["consumers"]}
        fillers={str(i) for i in rule["fillers"]}
        windows=[]
        issues=[]
        active=None
        def finish(end,reason):
            start=sec(active)
            selected=rows[bisect_right(starts,start):bisect_right(starts,end+EDGE) if end is not None else None]
            use=[r for r in selected if r["id"] in names]
            if reason=="removed" and len(use)==1 and abs(float(use[0].get("success_s") or sec(use[0]))-end)<=EDGE:
                reason="paired"
            windows.append(dict(line=active["line"],start=start,end=end,outcome=reason,
                consumers=[r["line"] for r in use],
                inspect=[r["line"] for r in selected if r["id"] in fillers and sec(r)>start+REACTION
                         and (end is None or sec(r)<end-EDGE) and (not use or sec(r)<sec(use[0]))]))
        for e in events:
            if e["target"]!=str(run["guid"]):
                continue
            if e["event"] in ("UNIT_DIED","SPELL_RESURRECT"):
                if active:
                    finish(sec(e),"life")
                active=None
            if e["id"]!=sid or not e["event"].startswith("SPELL_AURA_"):
                continue
            kind=e["event"][11:]
            if kind not in ("APPLIED","REFRESH","REMOVED"):
                issues.append(e["line"])
                active=None
                continue
            if active:
                finish(sec(e),{"REFRESH":"refresh","APPLIED":"reapplied","REMOVED":"removed"}[kind])
            elif kind!="APPLIED":
                issues.append(e["line"])
            active=None if kind=="REMOVED" else e
        if active:
            finish(None,"open")
        out[sid]=dict(name=rule["name"],issues=issues,windows=windows,
                      coverage="observed" if windows else "unknown")
    return out


def queue(choices,casts,custom_signals,history):
    groups=defaultdict(dict)
    controls=defaultdict(list)
    def add(label,origin,keys,outcome,alternative,priority):
        if not keys:
            return
        group=groups[label]
        item=group.setdefault(origin,dict(origin=origin,seconds=sec(casts[keys[0]]),
                              lines=[],outcome=outcome,check=alternative,priority=priority))
        item["lines"].extend(k for k in keys if k not in item["lines"])
    if choices:
        decisions={d["line"]:d for d in choices["decisions"]}
        # A nearby example for manual verification, not proof of equal conditions.
        gcd=sorted((r for r in casts.values() if r.get("kind")=="gcd"),key=sec)
        times=[sec(r) for r in gcd]
        for win in choices["signals"].get("AnsweredCalling",{}).get("windows",[]):
            pos=bisect_right(times,win["start"])
            if pos==len(gcd):
                continue
            r=gcd[pos]
            delay=sec(r)-win["start"]
            if (r["id"]!="77758" or r.get("AnsweredCalling")!="1" or r.get("Bear")!="1"
                    or not REACTION<delay<=1.6 or (win["end"] and sec(r)>=win["end"])):
                continue
            for swing in decisions.get(r["line"],{}).get("before",{}).get("swings",[]):
                if swing.get("target") and -1.5<=swing["offset_s"]<=0:
                    controls[swing["target"],r.get("Incarnation")].append(dict(
                        line=r["line"],seconds=sec(r),origin=win["line"],delay=round(delay,3)))
        for name,s in choices["signals"].items():
            if name=="AnsweredCalling":
                continue
            for win in s["windows"]:
                if win["outcome"] not in ("removed","refresh") or not s["consumer_ids"]:
                    continue
                keys=[k for k in win["inspect"] if casts[k]["id"] in ("8921","213771")
                      and (casts[k]["id"]!="8921" or casts[k].get("GalacticGuardian")=="0")]
                if name in ("Gore","GorestainedClaws"):
                    keys=[k for k in keys if decisions[k]["compare"]["33917"]["witnesses"]]
                    keys.sort(key=lambda k:(casts[k].get("Incarnation")=="1",sec(casts[k])),reverse=True)
                if name in ("Ravage","DreamConduit"):
                    from windows import resource
                    keys=[k for k in keys if resource(casts[k])=="at_least_40"]
                add(name+" / "+win["outcome"],win["line"],keys,win["outcome"],
                    sorted(s["consumer_ids"]),3 if win["outcome"]=="removed" else 2)
        prior={x["line"]:x.get("previous_gcd_line") for x in history.get("8921",[])}
        chains={}
        for d in choices["decisions"]:
            if d["route"]!="bear" or d["actual"] not in ("8921","213771"):
                continue
            if d["actual"]=="8921" and d["before"].get("GalacticGuardian")!="0":
                continue
            witnesses=d["compare"]["77758"]["witnesses"]
            for w in witnesses:
                if w.startswith("AnsweredCalling "):
                    add("AnsweredCalling / filler before Thrash",w.split()[1],[d["line"]],
                        "verify reset talent, access and next GCD",["77758"],3)
            if d["actual"]=="8921" and d["compare"]["33917"]["witnesses"]:
                old=casts.get(prior.get(d["line"]))
                if not old:
                    continue
                if old["id"]=="8921" and old.get("target") and old["target"]==d["target"]:
                    # Several repeats before the next Mangle are one decision chain.
                    anchor=chains.get(old["line"],old["line"])
                    chains[d["line"]]=anchor
                    add("Moonfire / repeated on same target",anchor,[d["line"]],
                        "verify melee and DoT",["33917"],2)
        for x in history.get("204066",[]):
            if "beam2" in x and (x["beam2"]["last_offset_ms"] or 0)<8000:
                add("Lunar Beam / short primary",x["line"],[x["line"]],
                    "verify target lifetime, area hits and priority",["target"],2)
    for sid,s in custom_signals.items():
        for win in s["windows"]:
            if win["outcome"] in ("refresh","removed","paired"):
                add(sid+" / "+s["name"],win["line"],win["inspect"],win["outcome"],
                    "check configured consumer, charges, resource and access",2)
    # One filler can have competing alternatives. Assign its line to one group only.
    ranked=sorted(groups.items(),key=lambda kv:(-max(x["priority"] for x in kv[1].values()),-len(kv[1]),kv[0]))
    result=[]
    taken={}
    for label,items in ranked:
        unique=[]
        for item in items.values():
            free=[]
            for k in item["lines"]:
                if k in taken:
                    extra=taken[k].setdefault("also_check",[])
                    if label not in extra:
                        extra.append(label)
                else:
                    free.append(k)
                    taken[k]=item
            if free:
                item["lines"]=sorted(free,key=lambda k:sec(casts[k]))
                item["focus"]=free[0]
                item["seconds"]=sec(casts[free[0]])
                item["actual"]=casts[free[0]]["id"]
                if choices:
                    decision=decisions[free[0]]
                    item["next"]=[casts[k]["id"] for k in decision["after"].get("next_gcd",[])]
                    item["target"]=decision.get("target")
                    item["review"]=decision["before"].get("review")
                    item["contact"]=any(s.get("target")==item["target"] and item["target"]
                        and -1.5<=s["offset_s"]<=0 for s in decision["before"].get("swings",[]))
                    item["next_use"]=decision["after"].get("next_use",{})
                    if label=="AnsweredCalling / filler before Thrash" and item["contact"]:
                        pool=controls[item["target"],casts[free[0]].get("Incarnation")]
                        if pool:
                            item["control_to_verify"]=min(pool,key=lambda c:abs(c["seconds"]-item["seconds"]))
                    old=casts.get(prior.get(free[0]),{})
                    item["repeated_dot"]=bool(item["target"] and old.get("id")=="8921"
                                              and old.get("target")==item["target"])
                unique.append(item)
        if unique:
            unique.sort(key=lambda i:i["seconds"])
            def evidence(i):
                return (i.get("contact",False),i.get("contact",False) and i.get("next",[])[:2]==["77758","33917"],
                        len(i["lines"])>1 and "77758" in i.get("next",[]),
                        i.get("next",[])[:2]==["77758","33917"],i.get("repeated_dot",False))
            examples=sorted(unique,key=evidence,reverse=True)[:3]
            result.append(dict(reason=label,candidates=len(unique),examples=examples,episodes=unique))
    return result
