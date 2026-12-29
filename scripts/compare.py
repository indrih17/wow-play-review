"""Run reviewed full APL variants on the same actor and encounter, paired by seed."""
import argparse, csv, hashlib, json, math, statistics, subprocess
from pathlib import Path

def read_variant(path):
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line=line.strip()
        if line and not line.startswith("#") and not line.startswith(("actions=","actions+=","actions.")):
            raise ValueError(f"{path}: expected only full action lists")
    if not any(x.strip().startswith("actions=") for x in path.read_text(encoding="utf-8-sig").splitlines()):
        raise ValueError("missing default actions")
    return path.resolve()

def paired_interval(delta):
    # Two-sided Student t quantiles at .975. Round df down for large samples.
    critical = (0,12.7062,4.3027,3.1824,2.7764,2.5706,2.4469,2.3646,2.3061,2.2622,
                2.2281,2.2010,2.1788,2.1604,2.1448,2.1315,2.1199,2.1098,2.1009,2.0930,
                2.0860,2.0796,2.0739,2.0687,2.0639,2.0595,2.0555,2.0518,2.0484,2.0452,2.0423)
    df = len(delta)-1
    scale = critical[df] if df <= 30 else (2.0003 if df >= 60 else critical[30])
    mean = statistics.mean(delta)
    se = statistics.stdev(delta)/math.sqrt(len(delta))
    return dict(mean=mean, paired_se=se, ci95=[mean-scale*se,mean+scale*se], pairs=len(delta))


def messages(entries):
    """Compare complete message multisets, independently of reporting order."""
    return sorted(entries, key=lambda x: json.dumps(x, sort_keys=True))


def scenario(data):
    # Deterministic SimC reseeds on reset. Reported seed, final iteration time
    # and sampled event duration can differ even with the same initial input.
    options = {k:v for k,v in data["options"].items() if k not in ("seed", "expected_iteration_time")}
    events = [{k:v for k,v in event.items() if k != "saved_duration"}
              for event in data.get("raid_events", [])]
    return options, data.get("overrides"), events


def compare(exe,root,out,n,it,seed,variable_length=False,reviewed_messages=None):
    if n < 2 or it < 1 or seed < 1:
        raise ValueError("need >=2 pairs, positive seed and iterations")
    review = {}
    if reviewed_messages:
        review = json.loads(Path(reviewed_messages).read_text(encoding="utf-8-sig"))
        if not (isinstance(review,dict) and isinstance(review.get("reason"),str)
                and review["reason"].strip() and isinstance(review.get("messages"),list)
                and review["messages"] and all(isinstance(m,dict) and m.get("message")
                    and m.get("level")=="implementation_not_yet_verified" for m in review["messages"])):
            raise ValueError("review requires a reason and only implementation_not_yet_verified messages")
    approved = messages(review.get("messages",[]))
    diagnostics = {}
    variants={k:read_variant(root/(k+".simc")) for k in ("baseline","player","alternative")}
    if len({v.read_bytes() for v in variants.values()})==1: raise ValueError("all variants identical")
    inputs = [root/"options.simc", root/"actor.simc", *variants.values()]
    def fingerprints():
        return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    original = fingerprints()
    out.mkdir(parents=True,exist_ok=False)
    rows=[]
    issues=[]
    identity=None
    encounter=None
    for i in range(n):
        for name,path in variants.items():
            label=f"{name}-{seed+i}"
            cmd=[str(exe),str(root/"options.simc"),str(root/"actor.simc"),str(path),
                 "threads=1",f"iterations={it}","target_error=0",f"seed={seed+i}","deterministic=1",
                 f"json2={label}.json"]
            with (out/(label+".log")).open("w",encoding="utf-8") as log:
                subprocess.run(cmd,cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True)
            if fingerprints() != original:
                issues.append(label+": input changed during comparison")
                break
            payload=json.loads((out/(label+".json")).read_text(encoding="utf-8"))
            data=payload["sim"]
            logs = payload.get("logs") or []
            if not isinstance(logs,list):
                logs = [logs]
            entries = messages(logs)
            if entries:
                diagnostics[label] = entries
            if entries != approved:
                issues.append(label+": review SimC messages")
            if len(data["players"])!=1: raise ValueError("need one actor")
            player=data["players"][0]
            if player.get("valid_fight_style") is False:
                issues.append(label+": invalid fight style for actor")
            observed = scenario(data)
            if encounter is None: encounter=observed
            elif observed != encounter: issues.append(label+": encounter options, overrides or raid events changed")
            current=(payload.get("git_revision"),player.get("specialization"),player.get("level"),
                     player.get("talents"),player.get("dbc"),player.get("gear"),
                     player.get("race"),player.get("role"))
            if not all(current[1:]):
                issues.append(label+": incomplete actor identity")
            if identity is None: identity=current
            elif current!=identity: issues.append(label+": model or actor changed")
            c=player["collected_data"]
            samples=c["dps"]["count"]
            if samples not in (it,max(1,it-1)) or data["options"]["iterations"]!=it: raise ValueError("incomplete iterations")
            if rows and samples!=rows[0]["samples"]: raise ValueError("different sample counts")
            rows.append(dict(seed=seed+i,samples=samples,variant=name,**{k:c.get(k,{}).get("mean") for k in ("dps","prioritydps","dtps","hps","fight_length")}))
            length=rows[-1]["fight_length"]
            for metric in ("dps","prioritydps","dtps","hps"):
                value = rows[-1][metric]
                if value is None and metric != "dps": continue
                if type(value) not in (float,int) or not math.isfinite(value):
                    issues.append(label+": missing or invalid "+metric)
            if not isinstance(length,(float,int)) or not math.isfinite(length) or length<=0:
                issues.append(label+": missing or invalid duration")
            elif not variable_length and name!="baseline":
                reference=rows[3*i]["fight_length"]
                if type(reference) in (float,int) and not math.isclose(length,reference,abs_tol=.001):
                    issues.append(label+": unmatched mean fight length")
        if len(rows) < (i+1)*len(variants):
            break
    with (out/"runs.csv").open("w",newline="",encoding="utf-8") as f:
        w=csv.DictWriter(f,fieldnames="seed samples variant dps prioritydps dtps hps fight_length".split())
        w.writeheader()
        w.writerows(rows)
    summary=dict(status="blocked" if issues else "model_only",issues=issues,
                 variable_length=variable_length,interval_method="paired t across seeds, conservative df above 30",
                 simc_messages=diagnostics,warning_review=review,input_sha256=original,contrasts={})
    if review:
        print("Model assumptions under review:", review["reason"])
    result_path=out/"comparison.json"
    if issues:
        result_path.write_text(json.dumps(summary,indent=2),encoding="utf-8")
        raise ValueError("comparison withheld, inspect comparison.json and runs.csv")
    for x,y in ((1,0),(2,0),(2,1)):
        label=rows[x]["variant"]+" minus "+rows[y]["variant"]
        metrics=summary["contrasts"][label]={}
        for metric in ("dps","prioritydps","dtps","hps","fight_length"):
            if any(r[metric] is None for r in rows): continue
            delta=[rows[j+x][metric]-rows[j+y][metric] for j in range(0,len(rows),3)]
            m=metrics[metric]=paired_interval(delta)
            print(label,metric,"mean",round(m["mean"],3),"paired SE",round(m["paired_se"],3),
                  "95% CI",[round(v,3) for v in m["ci95"]])
    result_path.write_text(json.dumps(summary,indent=2),encoding="utf-8")
    print("Model deltas only. Check rule activations, priority damage, mitigation and timings before attribution.")

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("exe",type=Path)
    p.add_argument("folder",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--pairs",type=int,default=5)
    p.add_argument("--iterations",type=int,default=100)
    p.add_argument("--seed",type=int,default=14071)
    p.add_argument("--variable-length",action="store_true",help="Allow different durations for a verified variable-length scenario")
    p.add_argument("--reviewed-messages",type=Path,help="Exact reviewed model warnings and their impact, in JSON")
    a=p.parse_args()
    if a.pairs<2 or a.iterations<1 or a.seed<1: p.error("need >=2 pairs, positive seed and iterations")
    compare(a.exe.resolve(),a.folder.resolve(),a.out.resolve(),a.pairs,a.iterations,a.seed,a.variable_length,a.reviewed_messages)

