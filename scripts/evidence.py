"""Only structured, scoped profile evidence may enter the offline audit."""
import json
import re
from pathlib import Path


def options(parser):
    parser.add_argument("--evidence", type=Path, help="agent-generated per-fight profile evidence JSON")


def read(path, run):
    if not path:
        return {}
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if data["url"] != run["url"] or not data.get("source"):
        raise ValueError("verify evidence scope and source")
    if not re.fullmatch("[a-z][a-z0-9_]{0,80}",data.get("flask","disabled")):
        raise ValueError("invalid flask")
    for slot, item in data.get("redirects",{}).items():
        if slot not in run["profile"]["slots"] or type(item)!=int or not 0<item<10**9:
            raise ValueError("invalid redirect")
    for key, amount in data.get("temporary",{}).items():
        if key not in {"Crit","Haste","Mastery","Versatility"} or type(amount)!=int:
            raise ValueError("invalid temporary rating")
    return data
