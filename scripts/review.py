"""Extract a bounded v22 attempt, including raw decision evidence. Python 3.10+."""
import argparse, csv, hashlib, json, mmap
from collections import Counter
from datetime import datetime
from pathlib import Path

import os
LOGS = os.environ.get("WOW_LOGS")
IMPACTS = {"SWING_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "RANGE_DAMAGE",
           "ENVIRONMENTAL_DAMAGE", "DAMAGE_SPLIT", "DAMAGE_SHIELD", "SPELL_ABSORBED",
           "SWING_MISSED", "SPELL_MISSED", "RANGE_MISSED", "SPELL_PERIODIC_MISSED"}
SURVIVAL = {"SPELL_HEAL", "SPELL_PERIODIC_HEAL", "SPELL_HEAL_ABSORBED", "UNIT_DIED",
            "SPELL_RESURRECT", "SPELL_CAST_FAILED", "SPELL_CAST_START", "SPELL_INTERRUPT",
            "SPELL_DISPEL", "SPELL_DISPEL_FAILED", "SPELL_STOLEN"}
EVENTS = IMPACTS | SURVIVAL | {"SPELL_CAST_SUCCESS", "SPELL_ENERGIZE"}
AFFECTED = {"SPELL_INTERRUPT", "SPELL_DISPEL", "SPELL_DISPEL_FAILED", "SPELL_STOLEN"}


def relevant(kind):
    return kind in EVENTS or kind.startswith("SPELL_AURA_")


def stamp(line):
    return datetime.strptime(line.split(b"  ",1)[0].decode(), "%m/%d/%Y %H:%M:%S.%f")

def continuous(data, start, end, mode):
    """Some keys repeat the identical header immediately after the initial roster."""
    mark = b"  COMBAT_LOG_VERSION,"
    pos = data.find(mark, start["begin"], end)
    if pos < 0:
        return True
    if mode != "key" or not start["version"] or data.find(mark,pos+1,end) >= 0:
        return False
    offset = data.rfind(b"\n",start["begin"],pos)+1
    if offset <= start["begin"] or offset-start["begin"] > 262144:
        return False
    rows = data[start["begin"]:offset].splitlines()
    if len(rows) != 6 or not all(b"  COMBATANT_INFO,Player-" in r and
                                  stamp(r)==stamp(rows[0]) for r in rows[1:]):
        return False
    if len({r.split(b",",2)[1] for r in rows[1:]}) != 5:
        return False
    data.seek(offset)
    header = data.readline()
    delay = (stamp(header)-stamp(rows[0])).total_seconds()
    if not 0 <= delay <= 2 or header.split(b"  ",1)[1].decode().strip()!=start["version"]:
        return False
    start["repeated_roster_header_s"] = delay
    return True

def scan(path, mode):
    prefix = b"CHALLENGE_MODE_" if mode=="key" else b"ENCOUNTER_"
    id_index, result_index = (2, 2) if mode == "key" else (1, 5)
    with path.open("rb") as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as data:
        start = None
        version = None
        i = pos = 0
        while True:
            pos = data.find(b"  "+prefix,pos)
            if pos < 0: break
            offset = data.rfind(b"\n",0,pos)+1
            data.seek(offset)
            line = data.readline()
            pos = data.tell()
            row = next(csv.reader([line.split(b"  ",1)[1].decode().strip()]))
            if row[0] == prefix.decode() + "START":
                if start: yield dict(start,end=None)
                i += 1
                v = data.rfind(b"  COMBAT_LOG_VERSION,",0,offset)
                if v>=0:
                    data.seek(v+2)
                    version = data.readline().decode().strip()
                start = dict(file=str(path),index=i,begin=offset,time=str(stamp(line)),version=version,header=row)
            elif start and row[0] == prefix.decode() + "END":
                # An END in a different recording cannot establish continuous coverage.
                if (len(row) > result_index and row[result_index] in ("0", "1")
                        and len(start["header"]) > id_index and row[1]
                        and row[1] == start["header"][id_index]
                        and stamp(line) > datetime.fromisoformat(start["time"])
                        and continuous(data,start,offset,mode)):
                    elapsed = (stamp(line) - datetime.fromisoformat(start["time"])).total_seconds()
                    yield dict(start,end=pos,finish=row,success=row[result_index]=="1",duration_s=elapsed)
                else:
                    yield dict(start,end=None)
                start=None
        if start: yield dict(start,end=None)

def latest(files,mode,index,all_runs):
    # File modification times can change when archived. Bound each file by log time.
    def last_time(path):
        with path.open("rb") as f:
            f.seek(max(0,path.stat().st_size-65536))
            for line in reversed(f.readlines()):
                try: return stamp(line)
                except (ValueError,UnicodeError): pass
            return datetime.max
    runs=[]
    best=None
    for end,f in sorted(((last_time(f),f) for f in files if f.stat().st_size),reverse=True):
        if not all_runs and best and end<best: break
        for r in scan(f,mode):
            if index and r["index"]!=index: continue
            runs.append(r)
            if r.get("success"): best=max(best or datetime.min,datetime.fromisoformat(r["time"]))
    if not all_runs and best and sum(r["time"] == str(best) for r in runs if r.get("success")) > 1:
        raise ValueError("Tied newest attempts. Use --list, then select a single file and --index.")
    return sorted(runs,key=lambda r:r["time"],reverse=True)

def lines(run):
    with open(run["file"],"rb") as f:
        f.seek(run["begin"])
        while f.tell()<run["end"]:
            line=f.readline()
            if not line: raise ValueError("truncated file")
            yield line

def extract(run,player,out):
    if not (run["version"] or "").startswith("COMBAT_LOG_VERSION,22,ADVANCED_LOG_ENABLED,1,"):
        raise ValueError("requires advanced v22")
    roster={}
    names={}
    own=set()
    for line in lines(run):
        if b"  COMBATANT_INFO," in line:
            raw=line.split(b"  ",1)[1].decode().strip()
            guid=raw.split(",",2)[1]
            roster.setdefault(guid,set()).add(raw)
        elif b",Player-" in line:
            r=next(csv.reader([line.split(b"  ",1)[1].decode()]))
            if len(r) < 9 or not relevant(r[0]):
                continue
            for idx in (1, 5):
                if r[idx].startswith("Player-") and r[idx+1] not in ("", "nil"):
                    names.setdefault(r[idx], set()).add(r[idx+1])
            if r[1].startswith("Player-"):
                try:
                    flags = int(r[3], 16)
                except ValueError:
                    continue
                if flags & 7 == 1:
                    own.add(r[1])
    # Check ambiguity before restricting to COMBATANT_INFO. Another recorder or
    # namesake can occur in the event stream without a matching snapshot.
    if player:
        ids = [player] if player in roster else [g for g, aliases in names.items() if player in aliases]
    else:
        ids = list(own)
    if len(ids)!=1 or ids[0] not in roster:
        raise ValueError(f"select --player GUID or full name from {[(g,sorted(names.get(g,()))) for g in roster]}")
    g=ids[0]
    snapshots=sorted(roster[g])
    specs={int(x.split(",[",1)[0].split(",")[-1]) for x in snapshots}
    if len(specs)!=1: raise ValueError("split by spec")
    aliases=names.get(g,set())
    run.update(guid=g,name=next(iter(aliases)) if len(aliases)==1 else None,spec=specs.pop(),snapshots=snapshots)
    t0=datetime.fromisoformat(run["time"])
    counts=Counter()
    # Retain version-specific fields verbatim. Damage offsets differ across event types.
    coverage = Counter()
    survival_counts = Counter()
    digest = hashlib.sha256()
    with ((out/"events.csv").open("x",encoding="utf-8",newline="") as stream,
          (out/"impacts.jsonl").open("x", encoding="utf-8") as impacts,
          (out/"survival.jsonl").open("x", encoding="utf-8") as survival):
        writer=csv.writer(stream)
        writer.writerow("seconds line event source target id name dose power_type power max_power affected_id affected_spell cost gain overflow".split())
        for n,line in enumerate(lines(run),1):
            digest.update(line)
            if g.encode() not in line: continue
            r=next(csv.reader([line.split(b"  ",1)[1].decode().strip()]))
            k=r[0]
            if len(r)<9 or g not in (r[1],r[5]): continue
            if not relevant(k): continue
            sec=round((stamp(line)-t0).total_seconds(),4)
            if k in IMPACTS or k in SURVIVAL:
                counts_for_type, sink = (coverage, impacts) if k in IMPACTS else (survival_counts, survival)
                counts_for_type[k] += 1
                sink.write(json.dumps(dict(seconds=sec, line=n, fields=r), ensure_ascii=False)+"\n")
            sid,name=r[9:11] if k.startswith(("SPELL_", "RANGE_", "DAMAGE_")) and k not in ("SPELL_ABSORBED","SPELL_HEAL_ABSORBED") and len(r)>10 else ("","")
            base = 9 if k=="SWING_DAMAGE" else 12
            sampled = k in ("SPELL_CAST_SUCCESS","SPELL_ENERGIZE","SWING_DAMAGE","SPELL_DAMAGE",
                            "SPELL_PERIODIC_DAMAGE","SPELL_HEAL","SPELL_PERIODIC_HEAL") and len(r)>base+13 and r[base]==g
            power=r[base+10:base+13] if sampled else ("","","")
            cost=r[base+13] if sampled and k=="SPELL_CAST_SUCCESS" else ""
            gain = r[31:33] if sampled and k=="SPELL_ENERGIZE" and len(r)>=35 and r[33]=="1" else ("","")
            affected = r[12:14] if k in AFFECTED and len(r)>13 else ("","")
            dose = r[13] if k.endswith("_DOSE") and len(r)>13 else ""
            writer.writerow([sec,n,k,r[1],r[5],sid,name,dose,*power,*affected,cost,*gain])
            if k=="SPELL_CAST_SUCCESS" and r[1]==g:
                counts[sid]+=1
    run.update(casts=counts, attempt_sha256=digest.hexdigest(),
               coverage={"local_impacts": dict(coverage), "local_survival": dict(survival_counts)})
    (out/"review.json").write_text(json.dumps(run,ensure_ascii=False,indent=2),encoding="utf-8")
    print("Selected:",run["time"],run["header"][:5],run["file"],run["index"],run["name"],run["spec"])
    print("Top casts:",counts.most_common(8))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--logs",type=Path,default=LOGS)
    p.add_argument("--mode",choices=["key","boss"],default="key")
    p.add_argument("--index",type=int)
    p.add_argument("--player")
    p.add_argument("--list",action="store_true")
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    if not a.logs: p.error("specify --logs file or directory, or set WOW_LOGS")
    files=[a.logs] if a.logs.is_file() else list(a.logs.rglob("*WoWCombatLog*.txt"))
    if a.index is not None and a.index < 1: p.error("--index is 1-based")
    if a.index is not None and len(files)!=1: p.error("use --index with one file")
    try:
        runs=latest(files,a.mode,a.index,a.list)
    except ValueError as exc:
        p.error(str(exc))
    for r in runs if a.list else runs[:3]:
        print(r["time"],r["header"][:5],r.get("success","partial"),r["file"],r["index"])
    if not a.list:
        run=next((r for r in runs if r.get("success") or (a.index and r["end"])),None)
        if not run:
            hint = " Use --mode boss for encounters." if a.mode=="key" else ""
            p.error("No matching complete attempt. Check --list, select failures with --index."+hint)
        if not a.out: p.error("specify --out NEW")
        a.out.mkdir(parents=True,exist_ok=False)
        try:
            extract(run,a.player,a.out)
        except ValueError as exc:
            p.error(str(exc))



