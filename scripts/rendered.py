"""Import rendered WCL English tables captured through the browser adapter."""
import argparse, csv, json, re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from wcl import parse, normalize

AURAS={"Apply Buff":"APPLIED","Refresh Buff":"REFRESH","Remove Buff":"REMOVED",
       "Apply Buff Stack":"APPLIED_DOSE","Remove Buff Stack":"REMOVED_DOSE"}
SLOTS="head neck shoulder shirt chest waist legs feet wrist hands finger1 finger2 trinket1 trinket2 back main_hand off_hand tabard".split()

def stamp(value):
    m,s=value.split(":")
    if not re.fullmatch(r"\d+:[0-5]\d\.\d{3}",value): raise ValueError(value)
    return int(m)*60000+int(s.replace(".",""))

def gear(meta,spec):
    result={}
    pieces=None
    for (level,label),link in meta["items"]:
        u=urlsplit(link)
        if u.hostname not in ("www.wowhead.com","wowhead.com"):raise ValueError("unexpected item host")
        item=int(re.search(r"/item=(\d+)$",u.path)[1])
        q=parse_qs(u.query)
        if int(q["spec"][0])!=spec:raise ValueError("wrong specialization")
        items=list(map(int,q["pcs"][0].split(":")))
        if len(items)!=18 or (pieces and pieces!=items):raise ValueError("inconsistent equipment")
        pieces=items
        slot=next((k for k,v in zip(SLOTS,items) if v==item and k not in result),None)
        if not slot: raise ValueError("unmatched item")
        fields={"id":str(item),"ilevel":str(int(level))}
        for key,dest in [("ench","enchant_id"),("gems","gem_id"),("bonus","bonus_id")]:
            if key in q:fields[dest]="/".join(str(int(x)) for x in q[key][0].split(":"))
        result[slot]=fields
    if not pieces or any(v and k not in result for k,v in zip(SLOTS,pieces)):raise ValueError("incomplete equipment")
    return {k:v for k,v in result.items() if k not in ("shirt","tabard")}

def profile(meta,url,spec):
    items=gear(meta,spec)
    talents=meta["talents"]
    if not re.fullmatch(r"[a-zA-Z0-9+/]{10,512}={0,2}",talents):raise ValueError("invalid talent export")
    status="unavailable"
    if meta.get("export"):
        text=meta["export"]
        try:
            head=re.search(r"^# Warcraft Logs: (\S+)",text,re.M)[1]
            base,q=parse(head)
            if base!=parse(url)[0] or q.get("fight")!=parse(url)[1]["fight"]:raise ValueError("different fight")
            if "talents="+talents not in text.splitlines():raise ValueError("different talents")
            for slot,fields in items.items():
                line=re.search("^"+slot+r"=([^\r\n]+)",text,re.M)[1]
                obs=dict(s.split("=",1) for s in line.split(",") if "=" in s)
                if obs!=fields:raise ValueError("item mismatch "+slot)
            status="matched fight, talents and item fields"
        except (ValueError,TypeError,KeyError) as err:status="rejected: "+str(err)
    return {"slots":items,"talents":talents,"clipboard":status,"stats":meta["stats"],
            "item_level":int(re.search(r"Item Level: (\d+)",meta["gear"])[1])}

def check_view(url, kind, stream):
    base, scope = parse(url)
    origin, wanted = parse(stream["view"])
    fixed = {"fight","source","target","phase","start","end"}
    if (origin != base or any(wanted.get(k)!=scope.get(k) for k in fixed)
            or any(wanted.get(k)!=v for k,v in scope.items())
            or wanted.get("view") != "events"):
        raise ValueError("wrong view scope: "+kind)
    required = {"casts":"casts", "death":"deaths", "rage":"resources", "incoming":"damage-taken"}
    if kind in required and wanted.get("type") != required[kind]:
        raise ValueError("wrong table: "+kind)
    if kind == "rage" and wanted.get("spell") != "101":
        raise ValueError("wrong resource")
    # Reserved adapter labels must agree with the captured table, even on manual import.
    buffs = {"inc":"102558", "gore":"93622", "ironfur":"192081", "bear":"5487",
             "barkskin":"22812", "survival":"61336","dream":"1308176","calling":"1308647","claws":"1301286","galactic":"213708","ravage":"441602"}
    hits = {"swipe":"213771", "thrash":"77758", "mangle":"33917","ravage_hit":"441605","raze_hit":"400254"}
    if kind in buffs or kind in hits:
        table = "auras" if kind in buffs else "damage-done"
        if wanted.get("type") != table or wanted.get("ability") != (buffs | hits)[kind]:
            raise ValueError("wrong ability or table: "+kind)
    if kind in required or kind in buffs or kind in hits:
        allowed = set(scope) | {"type","view"}
        if kind == "rage": allowed.add("spell")
        if kind in buffs or kind in hits: allowed.add("ability")
        if set(wanted)-allowed:
            raise ValueError("unexpected view filters: "+kind)
    cursors = stream.get("cursors", [stream["view"]])
    if len(cursors)!=len(stream["pages"]) or len(set(cursors))!=len(cursors):
        raise ValueError("cursor gap "+kind)
    seen = set()
    positions = set()
    previous_start = -1
    for cursor, page in zip(cursors, stream["pages"]):
        fingerprint = json.dumps(page, separators=(",",":"))
        if fingerprint in seen:
            raise ValueError("repeated page: "+kind)
        seen.add(fingerprint)
        current, params = parse(cursor)
        position = tuple((k,params.pop(k)) for k in ("page","cursor","eventstart") if k in params)
        if bool(position) != (len(seen)>1) or position in positions:
            raise ValueError("missing, repeated or unexpected page cursor: "+kind)
        positions.add(position)
        start = dict(position).get("eventstart")
        if start is not None:
            if not re.fullmatch("[0-9]+", start) or int(start)<=previous_start:
                raise ValueError("invalid eventstart")
            previous_start = int(start)
        if current != base or params != wanted or not page:
            raise ValueError("wrong page scope or empty page: "+kind)
    return wanted


def normalized_items(meta):
    spec = int(parse_qs(urlsplit(meta["items"][0][1]).query)["spec"][0])
    return spec, gear(meta, spec)


def load(folder,url):
    streams={}
    for file in sorted(folder.glob("batch-*.json")):
        data=json.loads(file.read_text(encoding="utf-8"))
        for part in data["pages"] if data.get("kind")=="bundle" else [data]:
            if parse(part["url"])!=parse(url):continue
            k=part["kind"]
            if part.get("gap") and k not in ("summary","counts","casts"):
                if k in streams: raise ValueError("conflicting coverage "+k)
                streams[k] = part
                continue
            if part.get("terminal") is not True or not part["pages"]:raise ValueError("incomplete "+k)
            if k not in ("summary","counts","rage_graph"):
                check_view(url,k,part)
            if k in streams and streams[k].get("gap"):
                raise ValueError("conflicting coverage "+k)
            if k=="summary" and len(part["pages"]) != 1:
                raise ValueError("ambiguous profile")
            if k=="counts" and len(part["pages"]) != 1:
                raise ValueError("ambiguous cast totals")
            if k=="summary" and k in streams and streams[k]["pages"]==part["pages"]:
                continue
            if k in streams and streams[k]["pages"]!=part["pages"]:
                if k!="summary":raise ValueError("conflicting batches "+k)
                previous=streams[k]["pages"][0]
                current=part["pages"][0]
                if previous.get("deaths") != current.get("deaths"):
                    raise ValueError("conflicting deaths")
                conflict = any(previous.get(key)!=current.get(key) for key in ("stats","talents","gear"))
                if "items" in previous and "items" in current:
                    try:
                        conflict |= normalized_items(previous) != normalized_items(current)
                    except (KeyError, ValueError, TypeError, IndexError, AttributeError):
                        conflict = True
                if conflict or streams[k].get("profile_conflict"):
                    streams[k]["profile_conflict"] = True
                    continue
                if "items" in previous and "items" not in current:continue
            streams[k]=part
    return streams

def no_deaths(text):
    return bool(re.fullmatch(r"(?:Name\s+Killing Blow\s+Time\s+)?No data(?: available in table)?",
                             text.strip(), re.I))


def enemy_id(targets):
    # WCL usually links the NPC, then its numbered instance. Never count both.
    if not targets or not all(re.fullmatch(r"[1-9]\d*(?:\.\d+)?", v) for v in targets):
        return ""
    if len({v.split(".")[0] for v in targets}) != 1:
        return ""
    instances = {v for v in targets if "." in v}
    if len(instances)>1:
        return ""
    return next(iter(instances), targets[0])


def legacy_label(text, kind):
    # Older captures retained names but only the attacker URL parameter.
    if kind not in ("thrash","mangle","swipe"):
        return ""
    suffix = r"\(A:.*" if "(A:" in text else r"[\d,*]+(?:\s+\(.*)?"
    match = re.fullmatch(r"\S+\s+" + kind + r"\s+(.+?)\s+" + suffix,
                         " ".join(text.split()), re.I)
    return "label:"+match[1] if match else ""


def cast_target(ids, targets, label=""):
    # NPC links can repeat source=player and carry the actual unit in target=.
    # Legacy captures may instead list source=NPC and source=NPC.instance.
    others = [v for v in ids[1:] if v not in (ids[0], "", "-1")]
    if targets:
        return enemy_id(targets + others)
    if others:
        return enemy_id(others)
    if len(ids)>1 and ids[-1]==ids[0]:
        actor, arrow, recipient = label.partition("→")
        if arrow and actor.strip() and actor.strip() == recipient.strip():
            return ids[0]
    # A repeated player filter alone cannot identify the victim.
    return ""


def page_overlap(previous, current):
    # Identical rows at the same time may be legitimate. Preserve them for review.
    for size in range(min(len(previous),len(current)), 0, -1):
        if previous[-size] == current[0] and previous[-size:] == current[:size]:
            return size
    return 0


def damage_kind(text):
    body = " ".join(text.split())
    if re.search(r"\b(?:miss(?:ed)?|dodge[d]?|parr(?:y|ied)|immune|evade[d]?|resist(?:ed)?|deflect(?:ed)?)\b",body,re.I):
        return "miss"
    if re.search(r"\b(?:tick|periodic|dot)\b",body,re.I):
        return "periodic"
    if re.search(r"\(A:|absorbed|\babsorb\b",body,re.I):
        return "absorbed"
    amount = re.search(r"\s\*?([\d,]+)\*?(?:\s+\(.*)?$",body)
    if amount and amount[1].replace(",","").isdigit() and int(amount[1].replace(",","")) > 0:
        return "direct"
    return "unknown"


def bounds_options(p):
    p.add_argument("--duration-ms",type=int,help="verified full fight length on the WCL event clock")
    p.add_argument("--bounds-source",help="where both event-clock boundaries were verified")


def fight_bounds(scope,rows,duration_ms,source):
    if duration_ms is None and source is None:
        return {}
    if (type(duration_ms)!=int or duration_ms<=0 or not isinstance(source,str) or not source.strip()
            or set(scope)-{"fight","source"} or any(row[0]>duration_ms for row in rows)):
        raise ValueError("verify full unfiltered fight duration and event-clock evidence")
    return dict(start_s=0,duration_s=duration_ms/1000,bounds_source=source.strip())


def convert(folder,url,spec,out,patch,duration_ms=None,bounds_source=None):
    streams={k:v for k,v in load(folder,url).items() if not k.startswith("rotation_")}
    q=parse(url)[1]
    src=q["source"]
    rows=[]
    gaps={k:str(v["gap"]) for k,v in streams.items() if v.get("gap")}
    impacts=[]
    overlaps=[]
    target_issues=[]
    cast_counts=Counter()
    expected=Counter()
    for text,sid in streams["counts"]["pages"][0]:
        if not sid:continue
        expected[sid]+=int(re.search(r"%\s*([0-9,]+)\t",text)[1].replace(",",""))
    if not expected:raise ValueError("missing cast totals")
    if len(streams["summary"]["pages"])!=1:raise ValueError("ambiguous profile")
    if "casts" not in streams:raise ValueError("no casts")
    for kind,stream in streams.items():
        if kind in ("summary","counts","rage_graph") or kind in gaps:continue
        view = parse(stream["view"])[1]
        table = view["type"]
        last=-1
        previous=[]
        for page_no,page in enumerate(stream["pages"],1):
            overlap=page_overlap(previous,page)
            if overlap:
                overlaps.append(dict(kind=kind,page=page_no,rows=page[:overlap]))
                gaps[kind]="possible duplicate across pages, verify boundary"
            previous=page
            for index,record in enumerate(page):
                text,sid,actors,*extra=record
                if len(extra)>1 or (extra and not isinstance(extra[0],list)):
                    raise ValueError("invalid target links")
                targets=extra[0] if extra else []
                col=text.split("\t")
                t=stamp(col[0])
                duplicate=index < overlap
                if not duplicate:
                    if t<last:raise ValueError("unordered "+kind)
                    last=t
                elif table not in ("damage-done","damage-taken"):
                    # Preserve both observations in the input and replay diagnostics.
                    # Never silently add a second gain or proc at the seam.
                    continue
                ids=actors.split("/")
                dst=ids[-1] if len(ids)>1 and ids[-1]!="-1" else ""
                spell=int(sid or 0)
                if view.get("ability") and str(spell)!=view["ability"]:
                    raise ValueError("wrong spell for "+kind)
                if kind=="casts":
                    if col[1] not in ("Cast","Begin Cast","Begins Cast"):raise ValueError("unmapped cast: "+text)
                    if ids[0]!=src or not spell:raise ValueError("verify cast owner or spell: "+text)
                    dst=cast_target(ids,targets,col[-1])
                    if not dst and (targets or any(v not in (src,"","-1") for v in ids[1:])):
                        target_issues.append(dict(ms=t,spell=spell,actors=actors,targets=targets))
                    name=col[2].strip()
                    duration=re.search(r" ([\d.]+) sec$",name)
                    if col[1]=="Cast":
                        cast_counts[sid]+=1
                        if duration:rows.append([t-round(float(duration[1])*1000),"CAST_START_ESTIMATE",src,dst,spell,name])
                    rows.append([t,"SPELL_CAST_SUCCESS" if col[1]=="Cast" else "SPELL_CAST_START",src,dst,spell,name])
                elif kind=="death":
                    if ids[-1]!=src or col[1].strip().lower() not in ("death","dies","died","unit_died"):
                        raise ValueError("verify death event and victim: "+text)
                    rows.append([t,"UNIT_DIED",ids[0] if len(ids)>1 else "",src,0,"Death"])
                elif kind=="rage":
                    if ids[-1]!=src:raise ValueError("wrong resource recipient: "+text)
                    if col[1]!="Resource Change" or not col[3].endswith(" Rage"):raise ValueError("unknown resource row")
                    rows.append([t,"RAGE_GAIN",ids[0],src,spell,col[2].strip(),int(col[3].split()[0])])
                elif table=="auras" and col[1] in AURAS:
                    if not spell:raise ValueError("missing aura ID")
                    if dst!=src:raise ValueError("wrong buff recipient: "+text)
                    dose=re.match(r"\[(\d+)\]",col[2])
                    rows.append([t,"SPELL_AURA_"+AURAS[col[1]],ids[0],src,spell,col[2].split("\n")[-1],dose[1] if dose else ""])
                elif table in ("damage-done", "damage-taken"):
                    incoming = table=="damage-taken"
                    # Check all NPC links, including legacy source=NPC links.
                    # A conflicting instance must never enter the target count.
                    others = [v for v in (ids[:-1] if incoming else ids[1:]) if v not in (src,"","-1")]
                    enemy = enemy_id(targets + others)
                    owner = ids[0]
                    if incoming:
                        # Damage Taken links the attacker via target and the victim via source.
                        dst = ids[-1]
                        owner = enemy
                    elif extra or others:
                        dst = enemy
                    elif not dst or dst == src:
                        dst = legacy_label(col[1], kind)
                    hit = dict(ms=t, view=table, actors=actors, spell=spell, text=text,
                               target_links=targets, attacker=owner, victim=dst)
                    impacts.append(hit)
                    if duplicate:
                        hit["excluded"]="possible duplicate across pages"
                        continue
                    if (targets or others) and not enemy:
                        gaps[kind] = "conflicting or invalid enemy links, excluded rows"
                        hit["excluded"] = gaps[kind]
                        continue
                    if (dst if incoming else owner) != src or (incoming and len(ids)==1 and not enemy):
                        gaps[kind] = "unverified actor or victim, excluded rows"
                        hit["excluded"] = gaps[kind]
                        continue
                    if not incoming:
                        hit["result"]=damage_kind(" ".join(col[1:]))
                        if hit["result"]!="direct":
                            hit["excluded"]="not a verified direct hit"
                            if hit["result"]=="unknown":
                                gaps[kind]="unclassified damage, inspect impacts.jsonl"
                            event={"miss":"SPELL_MISSED","periodic":"SPELL_PERIODIC_DAMAGE",
                                   "absorbed":"SPELL_ABSORBED","unknown":"DAMAGE_UNCLASSIFIED"}[hit["result"]]
                            rows.append([t,event,owner,dst,spell,kind])
                            continue
                    rows.append([t,"DAMAGE_TAKEN" if incoming else "SPELL_DAMAGE",owner,dst,spell,kind])
                else:
                    raise ValueError("unmapped: "+text)
    meta=streams["summary"]["pages"][0]
    if no_deaths(meta.get("deaths","")) and any(r[1]=="UNIT_DIED" for r in rows):
        gaps["death"]="Summary reports no deaths but verified death rows exist. State reset conservatively."
    if not no_deaths(meta.get("deaths","")) and ("death" not in streams or "death" in gaps):
        raise ValueError("fetch exact death events before reconstructing state")
    coverage={k:len(v["pages"]) for k,v in streams.items() if k not in gaps}
    info=dict(url=url,spec=spec,source=src,fight=q["fight"],rows=rows,patch=patch,coverage=coverage,
              expected=expected,gaps=gaps,observed=cast_counts,page_overlaps=overlaps,
              cast_target_issues=target_issues,impact_results=Counter(h["result"] for h in impacts if "result" in h))
    try:
        if streams["summary"].get("profile_conflict"):
            raise ValueError("conflicting Summary profiles or item links")
        info["profile"]=profile(meta,url,spec)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
        info["profile_issue"]=str(exc) or "profile unavailable"
        print("Event review only. Verify profile:", info["profile_issue"])
    info.update(fight_bounds(q,rows,duration_ms,bounds_source))
    normalize(url,info,out)
    if impacts:
        with (out/"impacts.jsonl").open("x", encoding="utf-8") as file:
            for hit in impacts: file.write(json.dumps(hit,ensure_ascii=False)+"\n")
    if "rage_graph" in streams and "rage_graph" not in gaps:
        if spec!=104:raise ValueError("Guardian graph requires spec 104")
        (out/"rage_graph.json").write_text(json.dumps(streams["rage_graph"]),encoding="utf-8")
    if "profile" in info: print("Clipboard:",info["profile"]["clipboard"])
    print("Raw extras:",cast_counts-expected,"Missing:",expected-cast_counts)
    return info

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("url")
    p.add_argument("out",type=Path)
    p.add_argument("--spec",type=int,required=True)
    p.add_argument("--patch",default="unknown")
    bounds_options(p)
    a=p.parse_args()
    convert(a.folder,a.url,a.spec,a.out,a.patch,a.duration_ms,a.bounds_source)
