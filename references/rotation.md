# Check the kit and the rotation

For a whole fight check both uses and omissions. Script output is a search aid. A long interval, missing cast or empty list cannot establish a mistake or clean play.

## Start with the rotation

- Identify talents, overrides, baseline abilities, racials, gear and consumables. Separate triggered effects and off-GCD actions. Locate pulls, priority targets, vulnerability windows and forced downtime. Carry resources across pulls. Reset state correctly at life boundaries.
- Check burst timing, offensive cooldowns and items against useful targets, planned holds, the next pull and the end of the fight. Include the periods before the first and after the last cast.
- Compare every rotational decision against available alternatives. Examine even a single filler, a spender, a high priority action that pushes another past its deadline, or a gap with no cast. Check target access, effects per enemy, expiring buffs, resource waste, priority damage and the next few actions.
- Use [episode checks](episodes.md) to test whether group duties or incoming danger justify the choice. Keep necessary actions intact. Investigate deaths and utility separately only where relevant or explicitly requested.

## Using a verified replay

1. Read replay.json. Inspect gaps, counts, overlaps, starts, interruptions and timing conflicts. For a full [Guardian](guardian.md) WCL review use the [full capture](replay.md), including Rage, melee and outcome tables.
2. Run `python scripts/rotation.py RESULT --kit kit.json --capture INBOX` and save the large JSON privately. Build kit.json as a mapping of verified spell ID strings to names and evidence including usable spells with no cast. Omit --kit when unknown. Omit --capture for local or non-Guardian input. Start with buttons.decisions for Guardian and the ability history for all specs. Check offensive leads and omissions independently of event markers. Work in slices by time or line. Use equivalent event comparisons when scripts are unavailable. Guardian has built-in comparisons. Other specs need verified rules for their buttons and proc windows or manual event review.
3. Reconcile buttons.decisions with gcd.csv. Use the `before` and `compare` fields to reconstruct what the player could see. Verify charges, haste, talents, cast queue, original proc and later refresh. An empty witness list means unknown. The 450 ms search margin is a heuristic. A nominal_gcd_edge is a timing question only. Read boundary separately. Nearby swings suggest access only to their own target and time. Check instance, facing, movement and target_basis.
4. Inspect buttons.leads and buttons.refreshes alongside after. Walk back from a refresh to the first replaceable action. Check consumption, stacks, the next reset and what the alternative displaces. A successful consumer can still be late. Check unflagged decisions too. Never use a later proc as a reason the player should have acted earlier.
5. Use `python scripts/moments.py RESULT --at SECONDS` to verify a disputed decision and any competing duties. The event index without --at is supplemental. Its order does not rank rotation mistakes.
6. Group by root cause across abilities and pulls. Compare consequences using the priorities in [SKILL.md](../SKILL.md). A single missed reset followed by two fillers is one episode. For each distinct lesson keep the clearest time, visible cue, feasible response and consequence. Leave unresolved trade-offs out of the advice.

## Whole-fight pass

Run the full audit before choosing lessons. Its overview is also available with `--overview` for triage. Read history and decisions in slices. Do not equate an omitted stream with zero. For every spec, compare the combatant's talents, items, aura IDs, damage, resource and failed attempts with the inventory. Add missing sources even if no button consumed them. Use a manual timeline for unmodeled effects, forms, charges, stacks and specs.

- **Cooldowns and omissions.** Check all intervals, initial and final holds, not just the longest. Pass `--cooldowns fixed.json` with verified spell IDs mapped to fixed single-charge cooldowns in seconds. This replaces the Guardian Lunar Beam search default of 60. An empty object disables this model. Inspect fixed_cooldowns windows, gaps and displaced actions. Check shorter_observed, reductions, channels, faster GCDs, death, readiness before the pull and target access. The 1.5 s interior test only locates possible slots. A wide gap can be downtime. Recheck the whole schedule, especially if several changes compete.
- **Procs and burst.** Read overview.signals, including missing coverage and issues, then buttons.signals windows. Reconcile each observed application and refresh with paired consumption, another refresh, unmatched removal, reapplication, life boundary or an open end. Check raw stacks and missing starts separately. Each window is keyed by its starting line. paired means one nearby matching success within 75 ms, pending verification. Review inspect, edge and other. These are earlier candidate lines, timing or snapshot uncertainties, and competing actions. Search gaps too. A refresh restarts the accounting window, but a player may have seen the original cue sooner. Check the original time. Never assume a refresh always wastes a charge. Distinguish a timely use, avoidable delay and genuine loss.
- **Ordinary buttons.** Compare every GCD, including unflagged decisions, with the highest useful alternatives in the verified build. Group recurring choices by actual action, accessible targets, competing buttons, state and consequence. Review the contrasting correct examples and exceptions. For each spender price the next defense, extra costs and lost generator. Check off-GCD timing independently. Follow each DoT by target instance through ticks, refreshes, gaps, immunity and death. Separate manual, triggered and companion effects. Check gaps_to_check plus shorter gaps using actual haste. Inspect rage_overflow against the preceding actions and next safe spend.
- **Finish.** Record evidence, possible swaps, exclusions and unknowns for each ability and each distinct loss mechanism. Group equivalent cases programmatically, retaining the line IDs. Count one decision once across effects and compare competing fixes before ranking. Show the actionable subset and explain important exclusions. Keep the detailed breakdown short enough to use.

Read overlapping_choices as competing signals for the same press. Each row points back to the full decision. Check whether a stronger alternative was already usable on its own merits. Later events can measure consequences only. Review without_direct_row for absorption, misses, uncollected hits and target access before calling an attack wasted.

Read overview.loadout and overview.replay_fingerprint. Use [comparisons](benchmarks.md) to check equipment, build and matched references. Missing profile fields do not invalidate the event pass.

## Compact review

Use overview.inspection_queue first. The full inspection_queue retains all grouped episodes. A single observed reset with several filler casts counts once. The order prioritizes investigation, not damage or blame. Check focus, chronological lines, also_check, next_use and control_to_verify against actual hits and target access. A recent swing is evidence for its own target only. If the opening Bear application predates WCL, inferred_bear_interval marks a bracket from Mangle to the first form removal. Verify that inference before relying on it.

Revisit the raw signal windows for competing fixes, unavailable resources, unknown targets, stacked procs, unanswered refreshes and successful controls. Do not prescribe dropping an empowered action merely because a different buff later refreshed. Use a short ledger by reason with line lists, confirmed and rejected counts and exceptions. Per-line annotation is optional.

On WCL import, pass --duration-ms and --bounds-source to from_link.py or rendered.py only for a verified unfiltered start at zero and end on the event clock. A key timer including penalties and the time of the last attack are not bounds. If bounds.complete is false, investigate the missing edges manually. For variable_or_wrong_cooldown check reductions and actual readiness instead of assuming a fixed period. no_fixed_slot only rules out an insertion preserving adjacent uses. Check zero-use kit entries too.

## Other specializations

For a non-Guardian spec create a temporary rules JSON from confirmed mechanics for this patch. Run decisions.py RESULT --rules FILE before rotation.py. The replay stores the rules. Check overview.adapter, unknown_actions and custom_signals. Without verified rules the adapter reports inventory only. Reconstruct unsupported interactions manually. Never make the player provide this file.

Illustrative schema with synthetic spell IDs. Replace every ID and the source. List manually cast GCDs, off-GCDs, triggered effects and single-charge self buffs with their spenders and replaceable fillers. Add verified fixed cooldowns in seconds. Supply the corresponding aura events in the capture. Check refresh, removal, charges, resource constraints, targets and channel interruptions by hand. Missing events do not prove zero opportunities.

```json
{"spec":257,"patch":"12.1.7","source":"<mechanic and combat evidence>",
 "gcd":[22,33],"off":[44],"triggered":[55],"cooldowns":{"44":90},
 "signals":{"11":{"name":"Example","consumers":[33],"fillers":[22]}}}
```

## Optional reproducible coverage check

For machine validation use --assessment FILE with the same inputs. Copy fingerprint and supply abilities keyed by unreviewed ID, buttons by every unreviewed_buttons line (including unflagged GCDs and unknown actions), and windows by every unreviewed_windows start line. Each entry needs status (change, sound, tradeoff, effect or unknown), evidence and reason. A change also needs alternative. This checks coverage of notes against the inputs. It cannot verify the conclusions or find omissions outside the recorded streams. Never ask the player to fill these fields.
