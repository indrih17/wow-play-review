"""Build a provisional actor from combatant info. Never execute log-provided text."""
import argparse, ast, json, re
from collections import defaultdict
from pathlib import Path


SLOTS="head neck shoulder shirt chest waist legs feet wrist hands finger1 finger2 trinket1 trinket2 back main_hand off_hand ranged".split()
def fields(raw):
    match=re.search(r",(\[.*?\]),\(.*?\),(\[.*?\]),\[",raw)
    if not match or not re.fullmatch(r"[\d,()\[\] ]+",''.join(match.groups())): raise ValueError("unknown combatant layout")
    return tuple(ast.literal_eval(s) for s in match.groups())

def actor(run,dbc,identity,level):
    data=dbc.read_text(encoding="utf-8")
    traits={int(e):(int(t),int(node)) for t,e,node in re.findall(r"^\s*\{\s*(\d+),\s*\d+,\s*(\d+),\s*(\d+),",data,re.M)}
    print(run["version"],data.splitlines()[0])
    if run["version"].split(",")[5]+"." not in data.splitlines()[0]: print("WARNING: patch mismatch, exploratory only")
    export=None
    if "loadout" in run:
        info=run["loadout"]
        export=info.get("talents")
        if export and not re.fullmatch(r"[A-Za-z0-9+/]{10,512}={0,2}",export): raise ValueError("invalid talent export")
        if not re.fullmatch(r"[0-9,\[\] ]+",json.dumps([info.get("traits",[]),info["gear"]])): raise ValueError("numeric loadout required")
        snapshots=[(info.get("traits",[]),info["gear"])]
    else:
        snapshots=[fields(raw) for raw in run["snapshots"]]
    if any(x!=snapshots[0] for x in snapshots): raise ValueError("different loadouts, segment manually")
    talents,equipment=snapshots[0]
    if not (talents or export) or len(equipment)!=18: raise ValueError("incomplete loadout")
    cls,spec,role=identity.split("/")
    if not all(re.fullmatch("[a-z_]+",s) for s in (cls,spec,role)): raise ValueError("bad actor")
    result=[cls+"=Review","spec="+spec,"role="+role,f"level={level}"]
    if export:
        if talents: raise ValueError("choose a single talent representation")
        result.append("talents="+export)
    groups=defaultdict(list)
    for node,entry,rank in talents:
        tree,expected=traits.get(entry,(0,None))
        if expected!=node or tree not in (1,2,3,4): raise ValueError(f"unresolved talent {node}/{entry}")
        if tree!=4: groups[tree].append(f"{entry}:{rank}")
    for tree,key in enumerate(["class","spec","hero"],1):
        if groups[tree]: result.append(key+"_talents="+"/".join(groups[tree]))
    for slot,(item,ilvl,ench,bonus,gems) in zip(SLOTS,equipment):
        if not item or slot in ("shirt","ranged"): continue
        line=f"{slot}=,id={item}"
        if type(ilvl) != int or ilvl < 0:
            raise ValueError(f"invalid listed level for {slot}")
        if ilvl:
            line+=f",ilevel={ilvl}"
        if ench and ench[0]: line+=f",enchant_id={ench[0]}"
        for key,vals in (("bonus_id",bonus),("gem_id",gems[::2])):
            if vals: line+=","+key+"="+"/".join(map(str,vals))
        result.append(line)
    return "\n".join(result)+"\n"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--dbc",type=Path,required=True)

    p.add_argument("--actor",help="class/spec/role for another specialization")
    p.add_argument("--level",type=int,default=90)
    a=p.parse_args()
    run=json.loads((a.folder/"review.json").read_text(encoding="utf-8"))
    guardian=run["spec"]==104
    identity="druid/guardian/tank" if guardian else a.actor
    enum=a.dbc.with_name("sc_specialization_data_ptr.inc" if "_ptr" in a.dbc.name else "sc_specialization_data.inc")
    if not identity and enum.exists():
        match=re.search(r"^\s*([A-Z_]+)\s*=\s*"+str(run["spec"])+r",",enum.read_text(),re.M)
        if match:
            name=match[1].lower().replace("death_knight","deathknight").replace("demon_hunter","demonhunter")
            cls,spec=name.split("_",1)
            role="tank" if spec in ("protection","blood","brewmaster","vengeance") else "heal" if spec in ("holy","discipline","restoration","mistweaver","preservation") else "attack" if run["spec"] in (71,72,70,253,254,255,259,260,261,251,252,263,269,103,577) else "spell"
            if cls not in ("pet","spec"): identity=f"{cls}/{spec}/{role}"
    print("Actor:",identity)
    if not identity: p.error("resolve spec ID and pass --actor class/spec/role")
    print("Use upstream built-in APL")
    text=actor(run,a.dbc,identity,a.level)
    with (a.folder/"actor.simc").open("x",encoding="utf-8") as file: file.write(text)




