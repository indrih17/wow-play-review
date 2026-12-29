"""Guardian WCL graph in fight-relative milliseconds. Never extrapolate across gaps."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict


def overlap_conflicts(traces):
    """Compare step values on shared time intervals, even with disjoint sample times."""
    conflicts = []
    for i, (a, left) in enumerate(traces):
        for b, right in traces[:i]:
            lo, hi = max(a[0], b[0]), min(a[-1], b[-1])
            if lo >= hi:
                continue
            cuts = sorted(set(a[bisect_left(a,lo):bisect_right(a,hi)]) |
                          set(b[bisect_left(b,lo):bisect_right(b,hi)]))
            for start, end in zip(cuts, cuts[1:]):
                u = left[a[bisect_right(a,start)-1]][-1]
                v = right[b[bisect_right(b,start)-1]][-1]
                if u != v:
                    conflicts.append((start, end))
    return sorted(set(conflicts))


def merge(pages, *, conflicts=None):
    points = {}
    fragments = defaultdict(list)
    spans = []
    traces = []
    for page in pages:
        a, b = page["start"], page["end"]
        if type(a) is not int or type(b) is not int:
            raise ValueError("invalid graph bounds")
        if not (0 <= a < b and b-a <= 60000):
            raise ValueError("use zoomed Rage windows")
        last = a
        local = defaultdict(list)
        for t, v in page["values"]:
            if type(t) != int or type(v) != int or not (last <= t <= b and 0 <= v <= 120):
                raise ValueError("invalid or averaged Rage graph")
            last = t
            if not local[t] or local[t][-1] != v:
                local[t].append(v)
        if not local:
            continue
        first = min(local)
        traces.append((list(local), local))
        spans.append((first, max(local)))
        for t, values in local.items():
            fragments[t].append((values, first, a, b))
    for t, samples in fragments.items():
        full = max((s[0] for s in samples), key=len)
        # Highstock can truncate a vertical step at the first *sample* of a
        # zoom, even hundreds of ms after the requested window begins.
        for values, first, a, b in samples:
            if values == full:
                continue
            boundary = t in (a,b) or (t == first and any(
                other == full and start < a and initial < t
                for other, initial, start, _ in samples))
            if not boundary or values != full[-len(values):]:
                raise ValueError("conflicting Rage graph overlap")
        points[t] = full
    disputed = overlap_conflicts(traces)
    if conflicts is not None:
        conflicts.extend(disputed)
    elif disputed:
        raise ValueError("conflicting Rage graph intervals")
    return points, spans


def annotate(rows, events, actor, pages):
    conflicts = []
    points, spans = merge(pages, conflicts=conflicts)
    keys = sorted(points)
    gains = defaultdict(list)
    ironfur, life_boundaries = set(), []
    forms = []
    for e in events:
        t = round(float(e["seconds"])*1000)
        if e["target"] == actor:
            if e["event"] == "RAGE_GAIN":
                gains[t].append((e["id"], int(e["dose"])))
            if e["event"] in ("UNIT_DIED", "SPELL_RESURRECT"):
                life_boundaries.append(t)
            if e.get("id") == "5487" and e["event"] in ("SPELL_AURA_APPLIED","SPELL_AURA_REMOVED"):
                forms.append(t)
        if e["source"] == actor and e["event"] == "SPELL_CAST_SUCCESS" and e["id"] == "192081":
            ironfur.add(t)
    timestamps = sum(len(v) for t, v in gains.items() if t in points)
    def increasing(values):
        return len(values) > 1 and all(a < b for a, b in zip(values, values[1:]))

    def decreasing(values):
        return len(values) > 1 and all(a > b for a, b in zip(values, values[1:]))

    def matched(x):
        values = points.get(x, [])
        return (increasing(values) and sum(n for _, n in gains[x]) == values[-1] - values[0])

    hits = sum(len(v) for t, v in gains.items() if matched(t))
    total = sum(map(len, gains.values()))
    if pages and total and timestamps < .8*total:
        raise ValueError("Rage graph misaligned or incomplete, check origin and zoom")
    counts = Counter()
    confidence = Counter()
    unresolved = sorted(x for x in gains if not matched(x))
    spends = sorted(ironfur)
    for r in rows:
        t = round(float(r["seconds"])*1000)
        sid = str(r["id"])
        i = bisect_left(keys,t)
        j = bisect_left(keys,t-15)
        moves = [x for x in keys[j:i] if len(points[x]) > 1]
        spend = any(x in ironfur for x in range(t-15,t))
        own = any(s == sid for x in range(t-15,t) for s,_ in gains.get(x,()))
        reason = "before_same_ms" if t in points else "stable"
        if not pages:
            reason = "no_graph"
        elif not i or not any(a < t <= b for a,b in spans):
            reason = "gap"
        elif t-keys[i-1] > 3000:
            reason = "old"
        elif str(r.get("Bear")) != "1" or r.get("form_boundary"):
            reason = "form"
        elif t in points and len(points[t]) > 1 and points[t][0] != points[keys[i-1]][-1]:
            reason = "conflicting_left_limit"
        elif t in points and len(points[t]) == 1 and points[t][0] != points[keys[i-1]][-1]:
            reason = "missing_left_limit"
        elif any(gains.get(x) and not matched(x) for x in range(t-15, t)):
            reason = "mixed"
        elif moves:
            if any(points[keys[k]][0] != points[keys[k-1]][-1] for k in range(max(j,1),i)):
                reason = "conflicting_left_limit"
            elif own and not spend and all(gains.get(x) and all(s == sid for s,_ in gains[x])
                    and matched(x) for x in moves):
                reason = "linked_gain"
                i = j
            elif sid in {"441605","400254","6807","22842"} and not spend and all(decreasing(points[x]) for x in moves):
                reason = "likely_cost"
                i = j
            elif spend and not own and sid == "213771" and all(decreasing(points[x]) for x in moves):
                reason = "after_ironfur"
            else:
                reason = "mixed"
        value = age = ""
        warning = ""
        if reason in {"stable","before_same_ms","linked_gain","likely_cost","after_ironfur"}:
            if not i or any(keys[i-1] <= z <= t for z in life_boundaries) or not any(a <= keys[i-1] < t <= b for a,b in spans):
                reason = "gap"
            elif any(keys[i-1] <= z <= t for z in forms):
                reason = "form_change"
            elif any(start < t and end >= keys[i-1] for start,end in conflicts):
                reason = "graph_conflict"
            elif t-keys[i-1] > 3000:
                reason = "old"
            else:
                value = points[keys[i-1]][-1]
                age = t-keys[i-1]
                # The last sample may itself be the disputed gain. Require a later
                # independent observation to clear the uncertainty.
                if bisect_left(unresolved, keys[i-1]) < bisect_left(unresolved, t):
                    warning = "unreconciled_gain"
                elif any(s != sid for s,_ in gains.get(t,())) or (t in ironfur and sid != "192081"):
                    warning = "same_ms_order"
                elif reason in ("likely_cost","after_ironfur"):
                    warning = reason
                # Even a flat graph can hide a cost, a free cast or an ordering
                # conflict. Never subtract an assumed Ironfur cost.
                elif (spend or bisect_right(spends, keys[i-1]) < bisect_left(spends, t)
                      or (keys[i-1] in ironfur and not decreasing(points[keys[i-1]]))):
                    warning = "ironfur_unverified"
                elif any(points[keys[k]][0] != points[keys[k-1]][-1] for k in range(max(j,1),i)):
                    warning = "guard_discontinuity"
                elif not total or r.get("rage_gains_2s") == "":
                    warning = "gain_stream_unverified"
        quality = "unknown" if value == "" else ("review" if warning else "estimated")
        r.update(rage_before_estimate=value, rage_basis=reason, rage_age_ms=age,
                 rage_confidence=quality, rage_warning=warning,
                 rage_same_ms=">".join(map(str,points.get(t,[]))))
        if r["kind"] == "gcd":
            counts[reason] += 1
            confidence[quality] += 1
    return dict(windows=len(pages), points=len(keys), timestamp_matches=timestamps,
                confidence=confidence, conflicting_intervals_ms=conflicts,
                warnings=Counter(r["rage_warning"] for r in rows if r["kind"]=="gcd" and r["rage_warning"]),
                matched_gains=hits, gains=total, unmatched_gains=total-hits,
                gcd_estimated=sum(r["kind"]=="gcd" and r["rage_before_estimate"]!="" for r in rows), basis=counts)
