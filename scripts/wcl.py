"""Parse report links and normalize observed WCL rows. No credentials or HTTP."""
import argparse,csv,json,re
from pathlib import Path
from urllib.parse import urlsplit,parse_qs,urlencode

def parse(url):
    u=urlsplit(url)
    if u.scheme!="https" or not re.fullmatch(r"(?:[a-z0-9-]+\.)?warcraftlogs\.com",u.netloc.lower()):
        raise ValueError("expected HTTPS Warcraft Logs report")
    m=re.fullmatch(r"/reports/(?:view-anonymous/)?([A-Za-z0-9]{16})/?",u.path)
    if not m: raise ValueError("open the canonical report link")
    q=parse_qs(u.query+"&"+u.fragment.lstrip("?"), keep_blank_values=True)
    for k in q:
        if len(q[k])!=1 or not q[k][0]: raise ValueError("ambiguous "+k)
    return u._replace(query="",fragment="").geturl(),{k:v[0] for k,v in q.items()}

def views(url):
    base,q=parse(url)
    print("Scope",json.dumps(q,ensure_ascii=True))
    for k in ("fight","source"):
        if not re.fullmatch("[1-9][0-9]*",q.get(k,"")):
            print("Resolve",k,"in the report",url)
            return
    opts={k:v for k,v in q.items() if k not in ("type","view")}
    print("Summary",base+"?"+urlencode(opts))
    if set(opts)-{"fight","source","start","end","phase","target"}:
        print("Filtered scope. Verify the original view and filters manually before collecting context.")
        return
    for kind in ("casts","auras","resources","damage-taken","damage-done","deaths"):
        link=base+"?"+urlencode(dict(opts,type=kind,view="events"))
        print(link)
        if kind=="auras":print(link+"&spells=debuffs")
        if kind=="resources":print("Rage",link+"&spell=101")

def normalize(url,data,out):
    base,q=parse(url)
    if not all(re.fullmatch("[1-9][0-9]*",q.get(k,"")) for k in ("fight","source")): raise ValueError("resolve IDs first")
    origin,observed=parse(data["url"])
    if observed != q:
        raise ValueError("evidence URL scope mismatch")
    if str(data["source"])!=q["source"] or str(data["fight"])!=q["fight"] or origin!=base:
        raise ValueError("scope mismatch")
    if type(data["spec"])!=int or not data["rows"]: raise ValueError("missing spec or events")
    events=[]
    for n,row in enumerate(data["rows"],1):
        ms,kind,src,dst,sid,name,*rest=row
        if type(ms)!=int or type(sid)!=int or not re.fullmatch("[A-Z_]+",kind): raise ValueError(row)
        if q["source"] not in (str(src),str(dst)):
            raise ValueError(f"unrelated actor on event row {n}")
        if (kind.startswith("SPELL_CAST_") or kind=="CAST_START_ESTIMATE") and str(src)!=q["source"]:
            raise ValueError(f"wrong cast owner on event row {n}")
        if kind in ("UNIT_DIED","DAMAGE_TAKEN","RAGE_GAIN") and str(dst)!=q["source"]:
            raise ValueError(f"wrong recipient on event row {n}")
        target = q.get("target", "")
        if re.fullmatch(r"[1-9]\d*(?:\.\d+)?",target):
            # Damage Taken reverses the WCL source/target filters.
            other = ""
            if kind=="DAMAGE_TAKEN":
                other = str(src)
            elif str(src)==q["source"] and (kind.startswith("SPELL_CAST_") or kind in
                    ("CAST_START_ESTIMATE","SPELL_DAMAGE","SPELL_PERIODIC_DAMAGE","SPELL_MISSED","SPELL_ABSORBED")):
                other = str(dst)
            if re.fullmatch(r"[1-9]\d*(?:\.\d+)?",other) and other!=target and not other.startswith(target+"."):
                raise ValueError(f"target outside requested scope on event row {n}")
        if "ability" in q and str(sid)!=q["ability"] and kind!="UNIT_DIED":
            raise ValueError(f"ability outside requested scope on event row {n}")
        events.append([ms/1000,n,kind,str(src),str(dst),sid,name,*((rest+[""]*4)[:4])])
    events.sort(key=lambda x:x[0])
    out.mkdir(parents=True,exist_ok=False)
    with (out/"events.csv").open("w",encoding="utf-8",newline="") as f:
        w=csv.writer(f)
        w.writerow("seconds line event source target id name dose power_type power max_power".split())
        w.writerows(events)
    info={k:v for k,v in data.items() if k!="rows"}
    info.update(guid=q["source"],url=url,version="COMBAT_LOG_VERSION,WCL,ADVANCED_LOG_ENABLED,unknown,BUILD_VERSION,"+data.get("patch","unknown"))
    (out/"review.json").write_text(json.dumps(info,ensure_ascii=False),encoding="utf-8")
    print("Imported",len(events),"rows. Coverage:",data.get("coverage","unknown"))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("--data",type=Path)
    p.add_argument("--out",type=Path)
    a=p.parse_args()
    views(a.url)
    if a.data:
        if not a.out: p.error("need --out")
        normalize(a.url,json.loads(a.data.read_text(encoding="utf-8-sig")),a.out)


