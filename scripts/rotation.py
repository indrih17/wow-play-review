"""Audit every recorded ability, optional verified kit and matching outcome tables."""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import buttons
import episodes as episode_review
import coverage_review
import profile_review
import re
import rendered
import wcl


def inventory(casts, kit=None):
    """Keep distinct IDs even if labels match. Zero is an observation, never a verdict."""
    groups = defaultdict(list)
    for row in casts.values():
        groups[row["id"]].append(row)
    result = {}
    for sid in sorted(set(groups) | set(kit or {})):
        rows = sorted(groups[sid], key=lambda x: float(x["seconds"]))
        decisions = [x for x in rows if x["kind"] != "companion"]
        definition = (kit or {}).get(sid)
        result[sid] = dict(names=sorted({x["spell"] for x in rows}), kit=definition,
                           kinds=Counter(x["kind"] for x in rows), count=len(decisions),
                           lines=[x["line"] for x in decisions],
                           disposition="review" if decisions or definition else "paired_only")
    return result


# Spell IDs below are filters for the English Guardian adapter. Timings are search windows.
DAMAGE = {"beam":414613, "beam2":1270292, "moon":164812, "bleed":192090, "wound":451177,
          "maul":6807, "morsel":1305374, "fury":211545}
HEAL = {"frenzy":22842, "resilience":1278800, "regen":8936}
VIEWS = {"auto":("damage-done","1"),
         **{k:("damage-done",str(v)) for k,v in DAMAGE.items()},
         **{k:("healing",str(v)) for k,v in HEAL.items()},
         "interrupts":("interrupts",None), "dispels":("dispels",None)}


def effects(run, folder):
    """Validate original capture scope, pagination, source links and stream IDs."""
    if not run.get("url") or int(run["spec"]) != 104:
        raise ValueError("the supplemental WCL adapter requires Guardian WCL evidence")
    streams = rendered.load(folder, run["url"])
    scope = wcl.parse(run["url"])[1]
    result, gaps = {}, {}
    for k,(table,sid) in VIEWS.items():
        name = "rotation_"+k
        stream = streams.get(name)
        if not stream or stream.get("gap"):
            gaps[k] = (stream or {}).get("gap","not collected")
            continue
        view = wcl.parse(stream["view"])[1]
        if view != dict(scope, type=table, view="events", **({"ability":sid} if sid else {})):
            raise ValueError("wrong outcome filter "+k)
        rows, prev = [], []
        for page in stream["pages"]:
            if rendered.page_overlap(prev,page):
                gaps[k] = "page overlap, inspect source"
                break
            prev = page
            for text,spell,actors,*links in page:
                t = rendered.stamp(text.split("\t")[0])
                if rows and t < rows[-1][0]:
                    raise ValueError("unordered outcome "+k)
                if k == "auto":
                    ids = links[0] if links else []
                    if (spell not in ("", "1") or actors.split("/")[0] != str(run["guid"])
                            or " Melee " not in text or not isinstance(ids, list) or not ids
                            or any(not re.fullmatch(r"[0-9]+(?:[.][0-9]+)?", v)
                                   or v.split(".")[0] != ids[0] for v in ids)
                            or len(set(v for v in ids if "." in v)) > 1):
                        gaps[k] = "check melee owner, spell and instance"
                        break
                    rows.append((t, max(ids, key=len), text))
                    continue
                if (not spell.isdigit() or (sid and spell != sid)
                        or actors.split("/")[0] != str(run["guid"])):
                    gaps[k] = "check source or effect ID"
                    break
                rows.append((t,spell,text))
            if k in gaps:
                break
        if k not in gaps:
            result[k] = rows
    if not result and not any(k.startswith("rotation_") for k in streams):
        raise ValueError("no matching supplemental streams")
    return result,gaps


def timeline(actor, events, casts, streams, guardian):
    rows = sorted((x for x in casts.values() if x["kind"]!="companion"),
                  key=lambda x:float(x["seconds"]))
    uses = defaultdict(list)
    for x in rows:
        uses[x["id"]].append(round(1000*float(x["success_s"] or x["seconds"])))
    breaks = [float(x["seconds"]) for x in events if x["event"] in ("UNIT_DIED","SPELL_RESURRECT")
              and x["target"]==actor]
    candidates = []
    histories = defaultdict(list)
    last = {}
    previous_gcd = None
    for x in rows:
        sid,t = x["id"],float(x["seconds"])
        ms = round(1000*float(x["success_s"] or t))
        prior = last.get(sid)
        item = {k:x[k] for k in ("line","target","kind","seconds","success_s","review",
                "rage_before_estimate","rage_warning","rage_confidence","Ironfur","Incarnation",
                "GalacticGuardian","DreamConduit","AnsweredCalling","GorestainedClaws",
                "outcome_hits","Gore","Bear","Ravage","rage_age_ms","rage_line") if x.get(k) not in ("",None)}
        if prior is not None and not any(prior<=v<=t for v in breaks):
            item["interval_s"] = round(t-prior,4)
        last[sid]=t
        histories[sid].append(item)
        if x["kind"] in ("gcd","overlap","unknown","unpaired"):
            prev = previous_gcd
            previous_gcd = x if x["kind"]=="gcd" else None
            if prev and not any(float(prev["seconds"])<=v<=t for v in breaks):
                gap = round(t-float(prev["seconds"]),4)
                item["previous_gcd_line"] = prev["line"]
                item["gap_s"] = gap
                if guardian and sid=="8921" and prev["id"]==sid and x.get("target") and (
                        x["target"]==prev["target"] and gap<2 and x.get("GalacticGuardian")=="0"
                        and x.get("Gore")=="1" and float(x.get("gore_since_mangle_s") or 0)>.45):
                    candidates.append(dict(line=x["line"],id=sid,
                        check="repeat Moonfire, check melee access, Gore, GCD, DoT and next reset"))
        if not guardian:
            continue
        for key in {"204066":["beam","beam2"],"1297761":["morsel"],"6807":["maul"],
                    "22842":["frenzy"],"106839":["interrupts"],"2782":["dispels"],
                    "2908":["dispels"],"99":["interrupts"],"61391":["interrupts"]}.get(sid,[]):
            if key not in streams:
                continue
            width = {"beam":14000,"beam2":14000,"morsel":20000,"frenzy":4200}.get(key,300)
            start = ms-(150 if width==300 else 30)
            end = min([ms+width]+[m-30 for m in uses[sid] if m>ms]+
                      [round(v*1000) for v in breaks if v>=t])
            nearby = [(u,s) for u,i,s in streams[key] if start<=u<end and
                      (key not in ("interrupts","dispels") or i=={"106839":"93985"}.get(sid,sid))]
            item[key] = dict(nearby_rows=len(nearby),
                             last_offset_ms=nearby[-1][0]-ms if nearby else None)
            if key=="interrupts" and sid=="106839":
                item[key]["interrupt_rows"]=sum("\tInterrupt\t" in s for _,s in nearby)
            if not nearby or (key in ("beam","beam2") and nearby[-1][0]-ms < 8000):
                candidates.append(dict(line=x["line"],id=sid,check="inspect short or empty "+key))
            if key=="frenzy" and nearby and all("+0 " in s for _,s in nearby):
                item[key]["absorb_rows_in_window"] = (sum(" absorbs " in s for u,i,s in streams["resilience"]
                    if start<=u<end) if "resilience" in streams else None)
                candidates.append(dict(line=x["line"],id=sid,check="check absorbs and health despite zero direct healing"))
    if guardian:
        for e in events:
            if e["target"]!=actor or e["event"]!="SPELL_AURA_REMOVED":
                continue
            s=e["id"]
            buttons={"1308176":["6807","400254","441605"],"1301286":["33917"],
                     "213708":["8921"],"441602":["441605"],"93622":["33917"]}.get(s)
            if buttons and not any(abs(m-float(e["seconds"])*1000)<=150 for b in buttons for m in uses[b]):
                candidates.append(dict(line=e["line"],id=s,check="removal without nearby consumer, verify expiry and opportunity"))
    for sid,items in histories.items():
        if len(items)<3:
            continue
        intervals=sorted((x for x in items if "interval_s" in x),key=lambda x:x["interval_s"])
        if intervals and intervals[-1]["interval_s"]>1.5*intervals[len(intervals)//2]["interval_s"]:
            candidates.append(dict(id=sid,line=intervals[-1]["line"],
                                   check="long interval, verify cooldown, active targets and planned holds"))
    return histories,candidates


def audit(folder, kit=None, capture=None, assessment=None, cooldowns=None):
    from moments import load
    run,report,events,casts=load(folder)
    if kit is not None and (not isinstance(kit,dict) or not kit or any(
            not sid.isdigit() or int(sid)<=0 or not isinstance(v,str) or not v.strip()
            for sid,v in kit.items())):
        raise ValueError("kit must map positive spell ID strings to ability names and evidence")
    inv=inventory(casts,kit)
    if sum(x["count"] for x in inv.values())!=report["canonical"]:
        raise ValueError("canonical total mismatch")
    guardian=int(run["spec"])==104
    streams,gaps=effects(run,capture) if capture else ({},{"capture":"no supplemental evidence"} if run.get("url") else {})
    history,leads=timeline(str(run["guid"]),events,casts,streams,guardian)
    actor = str(run["guid"])
    swings = streams.get("auto",()) if run.get("url") else [
        (float(e["seconds"])*1000,e["target"],"") for e in events
        if e["source"]==actor and e["event"]=="SWING_DAMAGE"]
    choices=buttons.audit(actor,events,casts,swings) if guardian else None
    custom={}
    if report.get("custom_rules"):
        rules=episode_review.validate(report["custom_rules"],run)
        custom=episode_review.custom(run,events,casts,rules)
        if cooldowns is None:
            cooldowns=rules.get("cooldowns")
    queue=episode_review.queue(choices,casts,custom,history)
    overview=coverage_review.summarize(run,events,casts,inv,choices,cooldowns)
    overview["inspection_queue"]=[{k:v for k,v in x.items() if k!="episodes"} for x in queue]
    overview["adapter"]="Guardian" if guardian else "custom" if report.get("custom_rules") else "inventory only"
    overview["unknown_actions"]=sum(x["kind"] in ("unknown","unpaired","overlap") for x in casts.values())
    overview["custom_signals"]=custom
    overview["rules"]=report.get("custom_rules")
    overview["loadout"]=profile_review.recorded(run)
    overview["replay_fingerprint"]=profile_review.signature(report["files_sha256"])
    review_lines={x["line"] for x in casts.values() if x["kind"] in ("gcd","overlap","unknown","unpaired")}
    windows={w["line"] for signal in choices["signals"].values() for w in signal["windows"]} if guardian else set()
    windows.update(w["line"] for signal in custom.values() for w in signal["windows"])
    needed={s for s,v in inv.items() if v["disposition"]=="review"}
    fingerprint=hashlib.sha256(json.dumps([report["files_sha256"],kit,streams,gaps,choices,overview],
                                           sort_keys=True).encode()).hexdigest()
    if assessment is not None:
        if assessment.get("fingerprint")!=fingerprint:
            raise ValueError("assessment belongs to another replay, kit or capture")
        checked=assessment["abilities"]
        if set(checked)!=needed:
            raise ValueError("unaccounted or unrelated abilities: "+str(sorted(set(checked)^needed)))
        episodes=assessment.get("buttons",{})
        if not isinstance(episodes,dict) or set(episodes)!=review_lines:
            raise ValueError("unaccounted or unrelated button decisions")
        notes=assessment.get("windows",{})
        if not isinstance(notes,dict) or set(notes)!=windows:
            raise ValueError("unaccounted or unrelated proc or burst windows")
        for key,entry in list(checked.items())+list(episodes.items())+list(notes.items()):
            if entry.get("status") not in ("change","sound","tradeoff","unknown","effect"):
                raise ValueError("missing disposition "+key)
            for field in ("evidence","reason"):
                if not isinstance(entry.get(field),str) or not entry[field].strip():
                    raise ValueError("missing "+field+" for "+key)
            if entry["status"]=="change" and not str(entry.get("alternative") or "").strip():
                raise ValueError("missing alternative "+key)
    return dict(fingerprint=fingerprint,scope=run.get("url",run.get("time")),overview=overview,
                unreviewed_windows=[] if assessment is not None else sorted(windows),
                counts_match=report["counts_match"],gaps=report["gaps"],kit_supplied=bool(kit),
                supplemental_gaps=gaps,outcome_rows={k:len(v) for k,v in streams.items()},
                buttons=choices,unreviewed_buttons=[] if assessment is not None else sorted(review_lines),
                abilities=inv,history=history,leads=leads,assessment=assessment,inspection_queue=queue,
                unreviewed=[] if assessment is not None else sorted(needed))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("--kit",type=Path)
    p.add_argument("--cooldowns",type=Path,help="verified fixed cooldown seconds by spell ID, replaces defaults")
    p.add_argument("--capture",type=Path)
    p.add_argument("--assessment",type=Path)
    p.add_argument("--overview",action="store_true",help="compact ability, proc and follow-up index")
    args=p.parse_args()
    try:
        def read(path):
            return json.loads(path.read_text(encoding="utf-8-sig")) if path else None
        result=audit(args.folder,read(args.kit),args.capture,read(args.assessment),read(args.cooldowns))
        if args.overview:
            result={k:result[k] for k in ("scope","counts_match","gaps","supplemental_gaps","kit_supplied","overview")}
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,TypeError,KeyError,OSError,AttributeError) as err:
        p.error(str(err))
