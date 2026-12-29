# Comparisons for a rotation review

Use the player's log first. Identify a visible cue and at least one decision that could change. Look for that cue elsewhere in the same fight. Compare like windows before consulting peers or the model. A good alternative must still work with this player's talents, resources, target access, assignments and next few actions.

## Character at the time of the fight

Read overview.loadout or run `python scripts/benchmarks.py RESULT` on a verified replay directory. The script reads local evidence only. Keep the output private. Missing fields are unknown. Do not fetch a current armory profile to fill historical gaps.

- Check secondary **ratings**, primary stat, armor and survivability separately. WCL Summary and SimC buffed_stats can include different temporary effects. Check flasks, procs, external buffs, scaling, stat conversions and item redirects before interpreting a delta. Local 12.x snapshots use the [COMBATANT_INFO field layout](https://wowcoach.gg/docs/combat-log/combatant-info). Verify the header, spec and timestamps in the source. Variable values are listed separately. Segment changed equipment or talents by encounter using the original snapshots. Never infer a haste breakpoint or universal stat weights from the top players.
- Check low-level slots against the actual equipped alternatives, weapon, trinkets and their uses. Check enchants, quality, sockets, gems, embellishment limits, tier pieces, set thresholds and any seasonal systems against matching data. A missing field cannot prove an empty socket or a missing enchant. Compare effective and listed levels separately. Do not recommend breaking a set or spending currency from item level alone.
- Verify talents and ranks against the patch. Resolve differing exports using a local matching trait table, verified talent viewer or actual talent panels. Check hero tree, choice nodes, replacements, proc sources, cooldown reductions and passive interactions. An export mismatch alone does not identify a talent. Explain one material change in button priority or cooldown timing. Separate alternatives for survival, damage and group utility.
- For each recommendation give the slot, stat or talent, the evidence, its effect on a concrete action, and a cost or uncertainty. Without a controlled comparison with the player's exact setup, avoid estimated upgrade percentages, stat targets and best-in-slot claims.

For verified temporary WCL effects, pass --evidence FILE using the [scoped profile evidence format](replay.md). State the source spell, amount and timing. Apply only to the same snapshot. The script keeps the raw rating and reports a separate adjusted value and model residual. Do not infer the buff from a convenient numerical match or remove a model warning on that basis.

## Select ranked references

1. Unless restricted to offline evidence, open the relevant Warcraft Logs ranking in an authorized browser or connector. Start from the encounter and specialization, never from a private player identifier. Choose a ranking suited to the objective. Distinguish key score, completion time, boss damage and overall damage. State the metric, date, partition and selection rule. Record the ranking page, position and matching public report links. Check the actual ranked actor and fight. Do not label an uploader, an arbitrary high key or a guide as a ranked sample.
2. Before looking at their buttons, choose a rank cutoff and target at least three distinct players, preferably five. Take one qualifying fight per player. Compare the same season, hotfix period, Live/PTR, spec, role, hero tree, tier bonuses, dungeon or boss, difficulty, route segment, objective and comparable gear. Check affixes, group composition, buffs, target life, number of reachable enemies and tank duties. Rule out deliberate padding. Record exclusions. Keep weaker matches separate as examples and explain the mismatch.
3. For each eligible reference follow [WCL](wcl.md) and [replay](replay.md). Apply the same capture scope and event checks as for the player. Select equivalent continuous active windows within full captures using local relative seconds. Align by boss phase, pack, available targets and burst state. Do not compare whole-key casts per minute across different routes. Avoid padding the window with movement. Split at control, death, resurrection and meaningful target changes. Do not reuse the same player twice for one estimate.
4. Compare the visible choice, the resource available before it, what is delayed and the next useful effect. Inspect both good and bad responses by the reference players. Examine the actual decision lines, not just averages. Procs per minute depend on opportunity count and RNG. Refreshes per observed gain are descriptive. A refresh is not necessarily a lost use. Several decisions can share one proc. Count distinct opportunities manually before claiming preventability.

If access is blocked or the sample is too small, give the verified individual examples with their limits, or compare the player's own matched pulls. Never manufacture a percentile or imply that an internal control is a top log.

## Reproducible comparison

Create temporary metadata yourself from the evidence. Never ask the player to fill JSON or run commands. Take the fingerprint from each replay's overview.replay_fingerprint or benchmarks.py output. The fingerprint binds the files. It cannot certify human annotations, ranking, access or route equivalence.

```sh
python scripts/benchmarks.py RESULT --context player.json --peer PEER1 peer1.json --peer PEER2 peer2.json --peer PEER3 peer3.json
```

Illustrative structure for one matched window. Replace all examples, including times, with observed values. Do not use placeholders as evidence.

```json
{
  "fingerprint": "<own replay fingerprint>",
  "player": "<stable character and realm key>",
  "evidence": "<fight, phase boundaries, build and target evidence>",
  "mode": "Live", "patch": "12.1.7", "season": "S2",
  "encounter": "2859", "difficulty": "+19", "level": 90,
  "role": "tank", "hero": "DotC", "tier": "S2 4p",
  "phase": "second boss, opener", "targets": "one",
  "burst": "Incarnation", "conditions": "<matching affixes, buffs, restrictions and objective>",
  "effective_ilvl": 335, "ilvl_tolerance": 3,
  "window": [20, 45], "fight_seconds": 1500,
  "ranking_metric": "<leaderboard and partition>", "max_rank": 20,
  "ranking_zone": "55",
  "ranking_filters": {"boss":"<WCL boss ID>","metric":"dps","class":"Druid","spec":"Guardian"},
  "window_evidence": {"targets":"<reachable enemies>","duties":"<role and interrupts>","buffs":"<effects>","phase":"<verified boundaries>"},
  "shared_buttons": ["33917", "77758", "441605", "213771"],
  "success": true, "verified": true
}
```

Use a stable map ID for keys. Each peer also needs a numeric rank and ranking_url pointing to the verified WCL rankings. For differing talent representations, add talent_equivalence only with concrete evidence of equal relevant mechanics. Exclude mismatched talents that change this decision. The shared_buttons list must contain only known available manual casts for **all** selected actors. Missing casts in that list can count as zero. Never include a talent that one actor lacks, passive damage or companion IDs.

The script accepts one verified window per replay per invocation. It checks matching context, a configurable item-level margin (default three), and durations within 10%. These tolerances screen candidates only. Compare per-player medians and ranges with sample sizes. Below three distinct peers it withholds aggregate benchmarks. In choices, each denominator is an eligible observed attack under the cue, not a count of procs. Check the actual target and safety before advising. For unsupported specs or incomplete captures use a manual evidence comparison with the same checks.

Copy all selected URL filters including heroTree, partition and bracket if present into ranking_filters as strings, excluding page. Use the actual zone and WCL encounter ID. The map ID and the WCL ranking boss ID may differ. Use Name-Realm-Region as player. Each peer also needs a rank_row object with player, integer rank, visible row text starting with the rank, date, linked report URL with fight, verified actor source and key (e.g. "+19"). Field names are player, rank, text, date, report, source, key. Capture window_evidence on both sides. A matching URL cannot verify the truth of manual notes. Inspect the row and linked report before using the comparison. If evidence is insufficient, give individual examples without a pooled benchmark.

Refer to excluded_boundaries for events too close to the observed cue. An unrelated aura does not discard the cast. An isolated removal at the exact success time of a known consumer with an established pre-cast aura is retained in consumer_removals. Check actual consumption separately via proc windows. The choices ratio measures attacks under a cue.

## Saved SimC results

```sh
python scripts/benchmarks.py RESULT --sim existing-report.json
```

Use a supplied or already accessible SimC JSON2. Select --actor NAME for multiple actors. The command never executes the simulator or reads options from a report as code. Check mode, game build, engine revision, spec, talents, set, gear, buffs, redirects, ratings, fight length, target schedule, action list and model warnings. A matching item ID alone does not establish a match. If the profile or scenario differs, describe the difference only. A 66-second two-target model cannot measure a whole dungeon.

For a matched model, pass --context with the player's verified window above. Include sim_sha256 from the first report inspection, sim_targets and sim_style from the verified options, and scenario_evidence describing timeline alignment, buffs, APL and target availability. For a model alone ranking_metric may be "model only". The numerical comparison requires a matching profile and scenario, several samples and durations within 5%. Automatic action matching is limited to verified Guardian IDs with single, matching SimC action names. Inspect replacements, pooled effects and child actions separately. Never equate hits, triggered Moonfires or a sample trace with mean button counts. Do not count a missing SimC statistic as zero. A saved APL alone can explain a priority in context but cannot predict DPS.

## Answer

After the main rotation lesson, give the strongest applicable comparison in a few lines. Show what the player did out of how many real opportunities, what the references did in the same situation, and which difference the player can act on. Link the evidence. Add a concrete gear or talent finding only if it changes a decision or corrects a verified issue. Mention unavailable or excluded evidence briefly. Never subtract player DPS from a leaderboard or model to price a mistake.
