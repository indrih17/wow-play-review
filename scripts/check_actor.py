"""Run independent, offline profile checks. Never execute exported option lines."""
import evidence
import argparse,json,re,subprocess
from pathlib import Path
from rendered import SLOTS

def build(run,level,scale,identity,redirects=None):
    profile=run["profile"]
    cls,spec,role=identity.split("/")
    if not all(re.fullmatch("[a-z_]+",s) for s in (cls,spec,role)):raise ValueError("invalid actor")
    if not re.fullmatch(r"[a-zA-Z0-9+/]{10,512}={0,2}",profile["talents"]):raise ValueError("invalid talents")
    lines=[cls+"=Review","level="+str(int(level)),"spec="+spec,"role="+role,"talents="+profile["talents"]]
    for slot,raw in profile["slots"].items():
        fields=dict(raw)
        if slot not in SLOTS or set(fields)-{"id","ilevel","bonus_id","enchant_id","gem_id"}:raise ValueError(slot)
        if scale:fields["ilevel"]=str(int(scale))
        if not all(re.fullmatch(r"[0-9]+(?:/[0-9]+)*",v) for v in fields.values()):raise ValueError(slot)
        if redirects and slot in redirects:fields['redirected_base_stats']=str(int(redirects[slot]))
        lines.append(slot+"=,"+",".join(k+"="+v for k,v in fields.items()))
    return "\n".join(lines)+"\n"

def check(exe,folder,ptr,scale,level,identity,path=None):
    run=json.loads((folder/"review.json").read_text(encoding="utf-8"))
    if "profile" not in run:
        raise ValueError("profile unavailable: "+run.get("profile_issue","missing Summary"))
    if run.get("spec")==104 and identity.split("/")[:2]!=["druid","guardian"]:
        raise ValueError("actor does not match Guardian")
    profile=run["profile"]
    data=evidence.read(path,run)
    redirects=data.get("redirects",{})
    out=folder/("profile-"+str(scale or "listed"))
    out.mkdir(exist_ok=True)
    actor=build(run,level,scale,identity,redirects)
    if "flask" in data:actor+="flask="+data["flask"]+"\n"
    (out/"actor.simc").write_text(actor,encoding="utf-8")
    cmd=[str(exe),"ptr="+str(int(ptr)),"optimal_raid=0","actor.simc","food=disabled",*([] if "flask" in data else ["flask=disabled"]),
         "augmentation=disabled","potion=disabled","iterations=1","threads=1","max_time=10","json2=check.json"]
    with (out/"sim.log").open("w",encoding="utf-8") as f:subprocess.run(cmd,cwd=out,check=True,stdout=f,stderr=subprocess.STDOUT)
    result=json.loads((out/"check.json").read_text(encoding="utf-8"))
    players=result["sim"]["players"]
    if len(players)!=1: raise ValueError("expected exactly one reviewed player")
    p=players[0]
    issues=[]
    cls, spec, role = identity.split("/")
    def key_name(text):
        return re.sub("[^a-z0-9]", "", text.lower())
    if key_name(p.get("specialization","")) != key_name(spec+cls):
        issues.append("specialization differs")
    if key_name(p.get("role") or "") != key_name(role):
        issues.append("role differs or unavailable")
    if p.get("level") != level: issues.append("level differs or unavailable")
    dbc = p.get("dbc", {})
    mode = "PTR" if ptr else "Live"
    if dbc.get("version_used") != mode: issues.append("DBC mode differs or unavailable")
    patch = run.get("patch","unknown")
    actual = dbc.get(mode,{}).get("wow_version","")
    if patch in ("","unknown") or not (actual == patch or actual.startswith(patch+".")):
        issues.append("verify game patch and build")
    if result.get("logs"): issues.append("inspect SimC log messages")
    if p["talents"]!=profile["talents"]:issues.append("talent string differs")
    for slot,raw in profile["slots"].items():
        item=p["gear"].get({"shoulder":"shoulders","wrist":"wrists"}.get(slot,slot),{})
        encoded=dict(x.split("=",1) for x in item.get("encoded_item","").split(",") if "=" in x)
        for k in ("id","enchant_id","gem_id","bonus_id"):
            if sorted(raw.get(k,"").split("/"))!=sorted(encoded.get(k,"").split("/")):issues.append(slot+" "+k)
        if item.get("ilevel")!=int(scale or raw["ilevel"]):issues.append(slot+" ilevel")
    stats=p["collected_data"]["buffed_stats"]["stats"]
    ratings={}
    for key,value in re.findall(r"(Crit|Haste|Mastery|Versatility|Leech|Speed|Avoidance): ([\d,]+)",profile["stats"]):
        ratings[key]=[int(value.replace(",","")),stats.get(key.lower()+"_rating")]
    residual={k:a-b-data.get("temporary",{}).get(k,0) for k,(a,b) in ratings.items() if b is not None}
    report=dict(evidence=data,residual_wcl_minus_simc_after_temporary=residual,gear_or_talent_issues=issues,ratings_wcl_then_simc=ratings,simc_revision=result.get("git_revision"),
        spec=p.get("specialization"),dbc=dbc,summary_ilvl=profile["item_level"],listed_levels=sorted({int(x["ilevel"]) for x in profile["slots"].values()}),
        simulated_levels=sorted({x["ilevel"] for x in p["gear"].values()}),scale=scale,
        status="exploratory" if issues or redirects or data.get("temporary") or not ratings or any(a!=b for a,b in ratings.values()) else "checked fields match")
    (out/"audit.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(folder.name,scale,issues,ratings,report["simulated_levels"],report["status"])
    return report

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("exe",type=Path)
    p.add_argument("--level",type=int,required=True)
    p.add_argument("--ptr",action="store_true")
    p.add_argument("--scale",type=int,help="verified effective ilvl after key start")
    p.add_argument("--actor",help="class/spec/role")
    evidence.options(p)
    a=p.parse_args()
    spec=json.loads((a.folder/"review.json").read_text(encoding="utf-8"))["spec"]
    identity=a.actor or ("druid/guardian/tank" if spec==104 else None)
    if not identity:p.error("supply verified --actor")
    for scale in ([None,a.scale] if a.scale else [None]):
        check(a.exe.resolve(),a.folder,a.ptr,scale,a.level,identity,a.evidence)

