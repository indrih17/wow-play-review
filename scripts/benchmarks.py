"""Read-only comparisons against reviewed ranking replays and saved SimC JSON2."""
import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

import moments
import wcl
import evidence
from profile_review import recorded, differences, saved_model, number, signature
from windows import SIGNALS, CORE

# These fields are checked by the agent against the fight and leaderboard, not inferred.
MATCH = ("mode","patch","season","encounter","difficulty","role","hero","tier",
         "phase","targets","burst","ranking_metric","conditions")
SIM_ACTIONS = {"33917":"mangle","77758":"thrash","204066":"lunar_beam",
               "192081":"ironfur","1269658":"wild_guardian","213771":"swipe_bear",
               "102558":"incarnation_guardian_of_ursoc"}
STREAMS = {"441602":"ravage","93622":"gore","1301286":"claws",
           "1308176":"dream","213708":"galactic"}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def replay(folder):
    run,report,events,casts=moments.load(Path(folder))
    profile=recorded(run)
    base=run.get("attempt_sha256")
    if run.get("url"):
        url,q=wcl.parse(run["url"])
        if q.get("source")!=str(run["guid"]) or q.get("fight")!=str(run["fight"]):
            raise ValueError("inconsistent WCL scope")
        base=url.rstrip("/").split("/")[-1]+"/"+q["fight"]+"/"+q["source"]
    return dict(run=run,events=events,casts=casts,profile=profile,report=report,
                identity=base, fingerprint=signature(report["files_sha256"]))


def known(x):
    return (isinstance(x,str) and "<" not in x and x.strip().lower() not in
            ("","?","unknown","n/a","unverified","none specified"))


def check(data,meta):
    run,report=data["run"],data["report"]
    if not data["identity"] or meta.get("fingerprint")!=data["fingerprint"]:
        raise ValueError("context does not match replay fingerprint")
    if not all(known(meta.get(k)) for k in (*MATCH,"player","evidence")):
        raise ValueError("incomplete encounter or selection context")
    if meta["mode"] not in ("Live","PTR"):
        raise ValueError("unknown mode")
    start,end=meta["window"]
    if not (number(start) and number(end) and start<end):
        raise ValueError("invalid window")
    if run.get("url"):
        _,q=wcl.parse(run["url"])
        if set(q)-{"source","fight","type","view"} or report.get("counts_match") is not True:
            raise ValueError("use full reconciled capture before selecting a window")
    elif not run.get("success") or end>run["duration_s"]:
        raise ValueError("unverified local fight or bounds")
    if run.get("gaps",{}).get("casts") or report.get("page_overlaps") or report.get("timing_conflicts"):
        raise ValueError("incomplete or overlapping evidence")
    if meta.get("verified") is not True or meta.get("success") is not True:
        raise ValueError("unverified window or result")
    patch=run.get("patch") or (run.get("version","").split(",")+[""]*6)[5]
    if patch!=meta["patch"]:
        raise ValueError("patch differs from replay")
    if not number(meta.get("effective_ilvl")) or not meta["effective_ilvl"]:
        raise ValueError("unknown effective item level")
    if type(meta.get("level"))!=int or meta["level"]<=0:
        raise ValueError("unknown character level")
    if not isinstance(meta.get("shared_buttons"),list) or not meta["shared_buttons"] or not all(
            isinstance(k,str) and k.isdigit() and int(k)>0 for k in meta["shared_buttons"]):
        raise ValueError("specify verified shared button IDs")
    right=run.get("duration_s") or meta.get("fight_seconds")
    if not number(right) or end>right or not any(start<=float(e["seconds"])<end for e in data["events"]):
        raise ValueError("window outside verified fight")
    if run.get("header",[""])[0]=="CHALLENGE_MODE_START" and (
            meta["difficulty"]!="+"+str(run["header"][4]) or meta["encounter"]!=str(run["header"][2])):
        raise ValueError("key differs from log")
    if any(start<=float(e["seconds"])<end and e["target"]==str(run["guid"])
           and e["event"] in ("UNIT_DIED","SPELL_RESURRECT") for e in data["events"]):
        raise ValueError("split at life boundary")
    return start,end


def metric(data,meta):
    start,end=check(data,meta)
    run=data["run"]
    rows=[x for x in data["casts"].values() if start<=float(x["seconds"])<end]
    if any(x["kind"] in ("overlap","unknown","unpaired") or "life-boundary" in x.get("review","")
           for x in rows):
        raise ValueError("unresolved cast classification in window")
    acts=[x for x in rows if x["kind"] in ("gcd","off")]
    if not acts:
        raise ValueError("no classified casts in window")
    counts=Counter(x["id"] for x in acts)
    out=dict(seconds=end-start,counts=counts,per_minute={k:v*60/(end-start) for k,v in counts.items()},
             actions=[dict(line=x["line"],seconds=float(x["seconds"]),id=x["id"]) for x in acts],signals={})
    if int(run["spec"])!=104:
        return out
    out["choices"]={}
    for sid,(name,_) in SIGNALS.items():
        channel=STREAMS[sid]
        if run.get("url") and (not run.get("coverage",{}).get(channel)
                              or channel in data["report"].get("gaps",{})):
            continue
        ev=[x for x in data["events"] if x["target"]==str(run["guid"]) and x["id"]==sid
            and start<=float(x["seconds"])<end]
        counts=Counter(x["event"] for x in ev)
        fresh,repeat=counts["SPELL_AURA_APPLIED"],counts["SPELL_AURA_REFRESH"]
        if fresh+repeat:
            out["signals"][name]=dict(gains=fresh+repeat,refreshes=repeat,
                refresh_fraction=repeat/(fresh+repeat))
        # Compare decisions under the same visible signal, not ability totals alone.
        eligible=[x for x in acts if x["kind"]=="gcd" and x["id"] in CORE and
                  x.get("Bear")=="1" and x.get(name)=="1" and
                  x.get("inc_boundary")!="True" and x.get("form_boundary")!="True" and
                  "boundary:" not in x.get("review","") and
                  json.loads(x.get("aura_age_s") or "{}").get(name,0)>.45]
        if name in ("Ravage","DreamConduit"):
            eligible=[x for x in eligible if x.get("rage_confidence")=="estimated"
                      and not x.get("rage_warning") and float(x.get("rage_before_estimate") or 0)>=40]
        if eligible:
            out["choices"][name]=dict(decisions=len(eligible),actions=Counter(x["id"] for x in eligible),
                lines=[x["line"] for x in eligible])
    return out


def top(base, context, peers):
    own=metric(base,context)
    result=dict(player=own,included=[],excluded=[],medians={})
    seen={base["identity"],base["fingerprint"]}
    players={context["player"].strip().casefold()}
    for other,m in peers:
        ref=other["run"].get("url")
        try:
            if other["identity"] in seen or other["fingerprint"] in seen or str(m.get("player")).strip().casefold() in players:
                raise ValueError("same player or repeated log")
            if not ref or not known(m.get("ranking_url")) or type(m.get("rank"))!=int or m["rank"]<1:
                raise ValueError("missing WCL report or ranking evidence")
            ranking=urlsplit(m["ranking_url"])
            if (ranking.scheme!="https" or ranking.netloc not in ("www.warcraftlogs.com","warcraftlogs.com")
                    or "rankings" not in ranking.path.split("/")):
                raise ValueError("expected WCL ranking link")
            if type(context.get("max_rank"))!=int or m["rank"]>context["max_rank"]:
                raise ValueError("outside declared leaderboard selection")
            if int(base["run"]["spec"])!=int(other["run"]["spec"]):
                raise ValueError("different specialization")
            mismatch=[k for k in (*MATCH,"level") if m.get(k)!=context[k]]
            if mismatch:
                raise ValueError("different "+", ".join(mismatch))
            measures=metric(other,m)
            if set(m["shared_buttons"])!=set(context["shared_buttons"]):
                raise ValueError("verify the same buttons for all players")
            gap=context.get("ilvl_tolerance",3)
            if not number(gap) or abs(m["effective_ilvl"]-context["effective_ilvl"])>gap:
                raise ValueError("unmatched effective item level")
            if abs(measures["seconds"]/own["seconds"]-1)>.100001:
                raise ValueError("different duration")
            if any(not x["profile"]["talents"] or not x["profile"]["slots"] or
                   "incomplete gear or levels" in x["profile"]["issues"] for x in (base,other)):
                raise ValueError("missing build or gear")
            diff=differences(base["profile"],other["profile"])
            if diff["same_talents"] is not True and not known(m.get("talent_equivalence")):
                raise ValueError("verify relevant talent differences")
            seen.update((other["identity"],other["fingerprint"]))
            players.add(m["player"].strip().casefold())
            result["included"].append(dict(url=ref,rank=m["rank"],ranking_url=m["ranking_url"],
                window=m["window"],evidence=m["evidence"],differences=diff,metrics=measures,
                talent_equivalence=m.get("talent_equivalence")))
        except (ValueError,TypeError,KeyError,AttributeError,IndexError) as err:
            result["excluded"].append(dict(url=ref,reason=str(err)))
    selected=[x["metrics"] for x in result["included"]]
    result["sample_size"]=len(selected)
    result["interpretation"]="individual examples only" if len(selected)<3 else "descriptive, check events"
    if len(selected)>=3:
        # Explicit common kit entries let a verified zero enter the denominator.
        shared=set(context.get("shared_buttons",[]))
        for sid in sorted(shared):
            values=[x["per_minute"].get(sid,0) for x in selected]
            result["medians"][sid]=dict(player_per_minute=own["per_minute"].get(sid,0),
                median_per_minute=median(values),range_per_minute=[min(values),max(values)])
        result["signals"]={}
        for name,signal in own["signals"].items():
            values=[x["signals"][name]["refresh_fraction"] for x in selected if name in x["signals"]]
            if len(values)>=3:
                result["signals"][name]=dict(n=len(values),player=signal,median_refresh_fraction=median(values))
        result["choices"]={}
        for name,cue in own.get("choices",{}).items():
            groups=[x["choices"][name] for x in selected if name in x.get("choices",{})]
            if len(groups)>=3:
                result["choices"][name]=dict(player=cue,n=len(groups),
                    peer_decisions=[x["decisions"] for x in groups],
                    median_fraction={k:median(x["actions"].get(k,0)/x["decisions"] for x in groups)
                                     for k in sorted(shared) if any(x["actions"].get(k) for x in [cue,*groups])})
    return result


def compare_model(base, model, meta):
    if model["blockers"] or not meta:
        return
    obs=metric(base,meta)
    if (model["sha256"]!=meta.get("sim_sha256") or not known(meta.get("scenario_evidence"))
            or model["mode"]!=meta["mode"] or model["level"]!=meta["level"]
            or model["targets"]!=meta.get("sim_targets") or not number(model["targets"]) or not model["targets"]
            or not model["fight_style"] or model["fight_style"]!=meta.get("sim_style")
            or abs(obs["seconds"]/model["seconds"]-1)>.050001 or not number(model["samples"]) or model["samples"]<=1):
        model["blockers"].append("verify model identity, scenario, samples and duration")
        return
    rates={}
    for sid,name in SIM_ACTIONS.items():
        row=model["model_actions"].get(sid)
        if row and row["name"]==name and sid in meta.get("shared_buttons",[]):
            rates[sid]=dict(observed=obs["counts"].get(sid,0),mean_sim=row["mean_executes"],
                            observed_per_minute=obs["per_minute"].get(sid,0),
                            sim_per_minute=row["mean_executes"]*60/model["seconds"])
    if rates:
        model.update(comparison="action frequencies only",rates=rates,scenario_evidence=meta["scenario_evidence"])


def temporary_ratings(profile, facts):
    observed=profile["stats"]
    corrected={}
    for k,bonus in facts.get("temporary",{}).items():
        if k not in observed or observed[k]-bonus<0:
            raise ValueError("inconsistent temporary rating")
        corrected[k]=observed[k]-bonus
    return dict(source=facts["source"],without_temporary=corrected)


def audit(folder, context=None, sim=None, selector=None, peers=(), evidence_path=None):
    base=replay(folder)
    out=dict(fingerprint=base["fingerprint"],player=base["profile"],
             peer_status="no verified leaderboard sample",model_status="no saved model")
    if evidence_path:
        try:
            out["adjustment"]=temporary_ratings(base["profile"],evidence.read(evidence_path,base["run"]))
        except (ValueError,TypeError,AttributeError,OSError,KeyError) as err:
            out["adjustment_issue"]="evidence excluded: "+str(err)
    if sim:
        try:
            model=saved_model(sim,base["run"],base["profile"],selector)
            out["model"]=model
            if "adjustment" in out:
                out["adjustment"]["residual_player_minus_model"]={k:v-model["ratings"][k]
                    for k,v in out["adjustment"]["without_temporary"].items() if k in model["ratings"]}
            compare_model(base,model,context)
            out["model_status"]=model["comparison"]
        except (OSError,ValueError,KeyError,AttributeError,TypeError,IndexError) as err:
            out["model_status"]="unavailable: "+str(err)
    if peers:
        try:
            if not context:
                raise ValueError("missing player context")
            candidates=[]
            failures=[]
            for path,metadata in peers:
                try:
                    record=read(metadata)
                    if not isinstance(record,dict):
                        raise ValueError("invalid peer context")
                    candidates.append((replay(path),record))
                except (OSError,ValueError,KeyError,AttributeError,TypeError) as err:
                    failures.append(dict(reason=str(err)))
            data=top(base,context,candidates)
            data["excluded"].extend(failures)
            out["peers"]=data
            if data["sample_size"]:
                out["peer_status"]=data["interpretation"]
        except (ValueError,KeyError,TypeError,AttributeError,IndexError) as err:
            out["peer_status"]="unavailable: "+str(err)
    return out


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--context",type=Path)
    p.add_argument("--peer",type=Path,nargs=2,action="append",default=[],metavar=("REPLAY","CONTEXT"))
    p.add_argument("--sim",type=Path,help="read existing JSON2 file only")
    p.add_argument("--actor")
    evidence.options(p)
    args=p.parse_args()
    try:
        result=audit(args.folder,read(args.context) if args.context else None,args.sim,args.actor,args.peer,args.evidence)
        print(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False))
    except (ValueError,OSError,TypeError,KeyError,AttributeError) as err:
        p.error(str(err))
