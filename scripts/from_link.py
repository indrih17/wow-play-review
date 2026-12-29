"""Import one linked WCL actor, replay decisions and optionally audit a SimC profile."""
import evidence
import argparse
from pathlib import Path
from rendered import convert, bounds_options
from decisions import replay
from check_actor import check

def main():
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("url")
    p.add_argument("out",type=Path)
    p.add_argument("--spec",required=True,type=int)
    p.add_argument("--patch",default="unknown")
    p.add_argument("--simc",type=Path)
    p.add_argument("--actor")
    p.add_argument("--level",type=int)
    p.add_argument("--ptr",action="store_true")
    p.add_argument("--scale",type=int)
    evidence.options(p)
    bounds_options(p)
    a=p.parse_args()
    if a.simc and not a.level:p.error("verify --level for SimC")
    if a.scale and not a.simc:p.error("--scale requires --simc")
    info=convert(a.folder,a.url,a.spec,a.out,a.patch,a.duration_ms,a.bounds_source)
    replay(a.out)
    if a.simc:
        if "profile" not in info:
            p.error("event replay saved, profile unavailable: "+info["profile_issue"])
        actor=a.actor or ("druid/guardian/tank" if a.spec==104 else None)
        if not actor:p.error("verify --actor class/spec/role")
        for scale in ([None,a.scale] if a.scale else [None]):
            check(a.simc.resolve(),a.out,a.ptr,scale,a.level,actor,a.evidence)
        if a.ptr and not a.scale and max(int(v["ilevel"]) for v in info["profile"]["slots"].values())<info["profile"]["item_level"]:
            print("Check PTR key scaling. Do not equate listed gear with effective gear.")

if __name__=="__main__":main()
