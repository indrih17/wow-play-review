"""Read the recorded loadout and saved JSON2 only. No execution or network."""
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path

import actor

RATINGS = ("Crit", "Haste", "Mastery", "Versatility", "Leech", "Speed", "Avoidance")
PAIRS = (("finger1", "finger2"), ("trinket1", "trinket2"))
SLOTS = set(actor.SLOTS) - {"shirt", "ranged"}
# v22 retail 12.x only. Validate the layout before interpreting any indices.
FIELDS = dict(Strength=3, Agility=4, Stamina=5, Intellect=6, Crit=11, Haste=16,
              Mastery=20, Versatility=21, Leech=15, Speed=14, Avoidance=19, Armor=24)


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def number(x):
    return type(x) in (float, int) and math.isfinite(x) and x >= 0


def piece(raw):
    result = {}
    for key in ("id", "ilevel", "enchant_id", "gem_id", "bonus_id"):
        value = raw.get(key)
        if value is None:
            continue
        if key in ("gem_id", "bonus_id"):
            if not re.fullmatch(r"\d+(?:/\d+)*", str(value)):
                raise ValueError("invalid gem or bonus ID")
            values = sorted(int(v) for v in str(value).split("/") if int(v))
            if values:
                result[key] = values
        elif str(value).isdigit() and int(value):
            result[key] = int(value)
        elif str(value) != "0":
            raise ValueError("non-numeric item field")
    if not result.get("id"):
        raise ValueError("missing item ID")
    return result


def snapshot(raw, run):
    parts = raw.split(",[",1)[0].split(",")
    if parts[:2] != ["COMBATANT_INFO",str(run["guid"])] or int(parts[-1])!=int(run["spec"]):
        raise ValueError("snapshot scope")
    stats = {}
    if (len(parts)==26 and run.get("version","").startswith(
            "COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,BUILD_VERSION,12.")
            and all(x.isdigit() for x in parts[3:])):
        stats = {k:int(parts[i]) for k,i in FIELDS.items()}
        for name in ("Crit","Haste","Versatility"):
            i=FIELDS[name]
            if len(set(parts[i:i+3]))!=1:
                del stats[name]
    traits,equipment = actor.fields(raw)
    if len(equipment)!=18:
        raise ValueError("unrecognized equipment layout")
    slots = {}
    for slot,(item,level,ench,bonus,gems) in zip(actor.SLOTS,equipment):
        if not item or slot not in SLOTS:
            continue
        if len(gems)%2:
            raise ValueError("unknown gem layout")
        slots[slot] = piece(dict(id=item,ilevel=level,enchant_id=ench[0] if ench else None,
                                 bonus_id="/".join(map(str,bonus)) or None,
                                 gem_id="/".join(map(str,gems[::2])) or None))
    ranks = {str(entry):rank for node,entry,rank in traits if rank>0}
    return slots, ranks, stats


def recorded(run):
    result = dict(source="unknown", slots={}, stats={}, issues=[], talents=None)
    try:
        if run.get("profile_issue"):
            raise ValueError("unreconciled profile")
        if "profile" in run:
            data = run["profile"]
            result.update(source="WCL Summary", listed_ilvl=data.get("item_level"))
            stats = {}
            for line in data.get("stats","").splitlines():
                key,sep,val = line.strip().partition(":")
                if sep and key in (*RATINGS,"Strength","Agility","Intellect","Stamina","Armor"):
                    if re.fullmatch(r"\s*(?:\d+|\d{1,3}(?:,\d{3})+)\s*",val):
                        stats[key] = int(val.replace(",",""))
            slots = {k:piece(v) for k,v in data.get("slots",{}).items() if k in SLOTS}
            result.update(slots=slots,stats=stats,talents=data.get("talents") or None)
        elif run.get("snapshots"):
            obs = [snapshot(x,run) for x in run["snapshots"]]
            result.update(source="COMBATANT_INFO",snapshots=len(obs))
            if any(row[:2]!=obs[0][:2] for row in obs):
                result["issues"].append("loadout changed: split the fight")
                return result
            slots,ranks,_=obs[0]
            series = {k:sorted({row[2][k] for row in obs}) for k in FIELDS
                      if all(k in row[2] for row in obs)}
            result.update(slots=slots,talents=ranks or None,
                          stats={k:v[0] for k,v in series.items() if len(v)==1},
                          variable_stats={k:v for k,v in series.items() if len(v)>1})
        else:
            raise ValueError("no loadout evidence")
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,SyntaxError) as err:
        result["issues"].append("profile unavailable: "+str(err)[:100])
        return result
    if not result["talents"]:
        result["issues"].append("unknown talents")
    if not set(RATINGS[:4])<=result["stats"].keys():
        result["issues"].append("missing or changing secondary ratings")
    if not (SLOTS-{"off_hand"})<=result["slots"].keys() or any(
            "ilevel" not in v for v in result["slots"].values()):
        result["issues"].append("incomplete gear or levels")
    result["by_listed_level"] = sorted((v["ilevel"],k) for k,v in result["slots"].items() if "ilevel" in v)
    return result


def differences(left, right):
    a,b = left["slots"],dict(right["slots"])
    for x,y in PAIRS:
        if all(k in a and k in b for k in (x,y)):
            def cost(u,v):
                return (u["id"]!=v["id"])*10 + (u!=v)
            if cost(a[x],b[y])+cost(a[y],b[x])<cost(a[x],b[x])+cost(a[y],b[y]):
                b[x],b[y]=b[y],b[x]
    slots = {k:{field:[a[k].get(field),b[k].get(field)]
                for field in sorted(a[k].keys()|b[k].keys()) if a[k].get(field)!=b[k].get(field)}
             for k in sorted(a.keys()&b.keys()) if a[k]!=b[k]}
    l,r=left["talents"],right["talents"]
    same = l==r if l and r and type(l)==type(r) else None
    diff = dict(changed_slots=slots, unpaired_slots=sorted(a.keys()^b.keys()), same_talents=same,
                snapshot_delta_reference_minus_player={k:right["stats"][k]-v
                for k,v in left["stats"].items() if k in right["stats"]})
    if isinstance(l,dict) and isinstance(r,dict):
        diff["talent_ranks"]={k:[l.get(k),r.get(k)] for k in sorted(l.keys()|r.keys()) if l.get(k)!=r.get(k)}
    return diff


def saved_model(path, run, player, selector=None):
    raw=Path(path).read_bytes()
    doc=json.loads(raw.decode("utf-8-sig"))
    sim=doc["sim"]
    candidates=[x for x in sim["players"] if selector is None or x.get("name")==selector]
    if len(candidates)!=1:
        raise ValueError("select one unique SimC actor with --actor")
    p=candidates[0]
    dbc=p.get("dbc",{})
    mode=dbc.get("version_used")
    build=dbc.get(mode,{}).get("wow_version","")
    data=p["collected_data"]
    stats=data.get("buffed_stats",{}).get("stats",{})
    ratings={k:stats[k.lower()+"_rating"] for k in RATINGS if number(stats.get(k.lower()+"_rating"))}
    slots={}
    redirects={}
    for slot,raw_item in p.get("gear",{}).items():
        slot={"shoulders":"shoulder","wrists":"wrist"}.get(slot,slot)
        if slot not in SLOTS:
            continue
        enc=dict(kv.split("=",1) for kv in raw_item.get("encoded_item","").split(",") if "=" in kv)
        if enc.get("redirected_base_stats"):
            redirects[slot]=enc["redirected_base_stats"]
        if enc.get("id"):
            slots[slot]=piece(dict(enc,ilevel=raw_item.get("ilevel")))
    other=dict(slots=slots,stats=ratings,talents=p.get("talents"))
    diff=differences(player,other)
    patch=run.get("patch") or (run.get("version","").split(",")+[""]*6)[5]
    blockers=[]
    if not patch or not (build==patch or build.startswith(patch+".")):
        blockers.append("different or unknown patch")
    if mode not in ("Live","PTR"):
        blockers.append("unknown game mode")
    if int(run["spec"])!=104 or p.get("specialization")!="Guardian Druid" or p.get("role")!="tank":
        blockers.append("unverified spec or role")
    if player["issues"] or diff["same_talents"] is not True or diff["changed_slots"] or diff["unpaired_slots"]:
        blockers.append("unmatched build or gear")
    if doc.get("logs") or p.get("valid_fight_style") is False:
        blockers.append("inspect SimC warnings or scenario")
    if redirects or any(diff["snapshot_delta_reference_minus_player"].get(k)!=0 for k in RATINGS[:4]):
        blockers.append("verify rating snapshots and stat redirects")
    length=data.get("fight_length",{}).get("mean")
    if not number(length) or not length:
        blockers.append("unknown duration")
    options=sim.get("options",{})
    # Per-action statistics, not hits or one sample action sequence.
    actions={}
    names=Counter(str(s.get("id")) for s in p.get("stats",[]))
    for row in p.get("stats",[]):
        sid=str(row.get("id"))
        n=row.get("num_executes",{}).get("mean")
        if sid.isdigit() and int(sid)>0 and names[sid]==1 and number(n):
            actions[sid]=dict(name=row.get("name"),mean_executes=n)
    return dict(sha256=hashlib.sha256(raw).hexdigest(),actor=p.get("name"),specialization=p.get("specialization"),
                warning_count=len(doc.get("logs") or []),gear=slots,same_export=diff["same_talents"],
                mode=mode,build=build,revision=doc.get("git_revision"),seconds=length,level=p.get("level"),
                fight_style=options.get("fight_style"),targets=options.get("desired_targets"),
                event_count=len(sim.get("raid_events",[])),samples=data.get("fight_length",{}).get("count"),
                differences=diff,redirects=redirects,ratings=ratings,blockers=blockers,
                model_actions=actions,comparison="context only until scenario and action mappings are verified")
