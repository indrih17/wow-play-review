"""Acquire upstream SimC in an isolated folder. No global installation."""
import argparse, datetime, json, os, re, shutil, subprocess, urllib.request, urllib.error
from pathlib import Path

def cmake():
    tool=shutil.which("cmake")
    if tool: return tool
    if os.name=="nt":
        vs=Path(os.environ.get("ProgramFiles(x86)",""))/"Microsoft Visual Studio/Installer/vswhere.exe"
        if vs.exists():
            paths=subprocess.check_output([vs,"-latest","-products","*","-find","**/cmake.exe"],text=True).splitlines()
            if paths: return paths[0]
    raise SystemExit("CMake unavailable. Use official nightly or source-only review.")

def prepare(root,day,sha,build,jobs):
    if not sha:
        date=datetime.date.fromisoformat(day)
        url=f"https://api.github.com/repos/simulationcraft/simc/commits?until={date}T23:59:59Z&per_page=1"
        try:
            with urllib.request.urlopen(url,timeout=30) as r: sha=json.load(r)[0]["sha"]
        except urllib.error.HTTPError as error:
            if error.code not in (403,429) or not shutil.which("gh"): raise
            sha=subprocess.check_output(["gh","api","--hostname","github.com",url.split("api.github.com/")[1],"--jq",".[0].sha"],text=True).strip()
    if not re.fullmatch("[a-f0-9]{40}",sha): raise ValueError("need full commit SHA")
    src=root/"upstream"
    src.mkdir(parents=True,exist_ok=False)
    def call(*args): subprocess.run(args,cwd=src,check=True)
    call("git","init","-q")
    call("git","fetch","--depth=1","https://github.com/simulationcraft/simc.git",sha)
    call("git","checkout","-q","--detach",sha)
    generated=src/"engine/dbc/generated"
    print("Candidate only",sha,(generated/"client_data_version.inc").read_text().splitlines()[3],flush=True)
    print("DBC",generated/"trait_data.inc",flush=True)
    if build:
        tool=cmake()
        if os.name=="nt": os.environ["CL"]=os.environ.get("CL","")+f" /MP{jobs}"
        call(tool,"-S",".","-B","build","-DBUILD_GUI=OFF","-DBUILD_TESTING=OFF","-DSC_NO_NETWORKING=ON","-DCMAKE_BUILD_TYPE=Release")
        call(tool,"--build","build","--config","Release","--target","simc","--parallel",str(jobs))
        exe=next(p for p in (src/"build").rglob("simc.exe" if os.name=="nt" else "simc") if p.is_file() and os.access(p,os.X_OK))
        print("CLI",exe)
        subprocess.run([exe,"display_build=1"],cwd=root)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument("--date")
    g.add_argument("--sha")
    p.add_argument("--build",action="store_true")
    p.add_argument("--jobs",type=int,default=2,choices=range(1,17))
    a=p.parse_args()
    prepare(a.folder.resolve(),a.date,a.sha,a.build,a.jobs)


