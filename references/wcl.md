# WCL from a link

Open the supplied report in the authorized browser. No API app, client ID or local files are needed for visible data. If a configured WCL connector is available, prefer it for equivalent data. For an inaccessible report respect the access boundary. Do not copy cookies, request secrets or send reports to third parties.

1. Preserve the linked fight, source, phase, time selection and filters. Resolve last to a numeric fight. Resolve pets to their owner for player analysis. In Summary use the player link in the row with class, spec and item level, not a pet with a similar name. For an unscoped report use the requested character or the single matching spec. If several players or fights are plausible and the request gives no clue, ask only which. Never equate uploader with player. Check dates, deaths and outcome.
2. Open the selected player's Summary. Read talents including ranks, hero tree and choice nodes, equipped item links with bonus IDs, enchants, gems, set, stats and consumables. Use a displayed talent export when available. Resolve ambiguous names with spell IDs, matching trait data and rank, never guess from a generic build. Preserve unavailable details. Follow model.md for simulation.
3. Use type=auras for buffs, type=auras&spells=debuffs for debuffs, and type=resources&spell=101 for Rage. For each tested spell compare Casts table counts against Events. Collect buffs (on the player), debuffs per enemy, resources, damage, deaths, incoming hits, absorbs, interrupts and other relevant evidence. Use each tab's Events view. Clear incidental ability filters for context, preserve original scope for the verdict. Distinguish cast starts, completed casts, channels, triggered spells and hits. Use player IDs and target instances, not names alone.
4. In a browser with read-only DOM evaluation, inspect visible table rows first. For the English Casts Events layout this expression collects a page. Adapt labels for other locales. Use the same REPL session for subsequent pages and analysis. If DOM evaluation is unavailable use the visible event table and narrow the claim.

~~~js
const castPage = async tab => tab.playwright.evaluate(() =>
  Array.from(document.querySelectorAll("tr")).filter(r => r.innerText.includes("\tCast\t")).map(r => {
    const [time,,spell,actor,target] = r.innerText.split("\t").map(x=>x.trim())
    const id = r.querySelector('a[href*="spell="]')?.href.match(/spell=(\d+)/)?.[1]
    return {time,spell,id,actor,target}
  }))
~~~

Use this only after confirming the player filter. Verify clock against replay position and fight start. Reject missing IDs where identity matters. Check Next Page after the table finishes loading. Two identical links can appear above and below it. Click one visible link once, verify the cursor and first/last row change, append the new page once. Keep simultaneous events. Confirm terminal page after load and reconcile totals for relevant IDs. A transient missing button is insufficient. Report gaps. For an authorized API follow nextPageTimestamp until null with identical filters, retaining same-time events, failing on warnings or stalled cursors. Use report-relative milliseconds minus fight start. Do not merge unrelated sources by row number.

## Manual fallback

Run python scripts/wcl.py "URL" for scope and context links. It parses links offline. For filtered views preserve the exact scope in the supplied URL and data.url. Keep expanded context in a separate import. A changed ability, spell, target or time filter invalidates the association. Read the actual report in the browser or connector. For large tables keep and analyze arrays directly in the browser automation session. Transfer only verified rows needed for local review when supported. Never ask the player to prepare JSON.

To reuse the local scripts, create a temporary JSON object with url, numeric fight, source and spec ID, patch string, name, coverage and rows. Rows are [fight-relative ms, event, source ID, target ID, spell ID, name, optional dose, power type, power, maximum]. Map Cast to SPELL_CAST_SUCCESS, verified aura gains/refreshes/removals to SPELL_AURA_APPLIED/REFRESH/REMOVED and death to UNIT_DIED with spell 0. Keep unknown data unknown. Cross-table timestamp ties have uncertain order. Optional loadout contains traits as [node,entry,rank] triples and gear as 18 combatant slots [item,ilvl,[permanent enchant],[bonus IDs],[gem ID,gem ilvl,...]]. Use only complete observed slot mappings. Unrelated actors are excluded from this single-player import. Keep group events in a separate route analysis. Otherwise build the actor directly from verified exports or report evidence. Run scripts/wcl.py "URL" --data observed.json --out NEW then scripts/decisions.py NEW. Never infer absence from a sample.

For Mythic+ reconstruct pulls using full group hostile events, separate enemy instances, first/last hits, deaths, immunity, boss phases, lust, travel and player access. Track survivors across chain pulls. Validate overlaps by active IDs. Fixed windows model observed timing only. For raids include boss phases, adds, forced downtime and assignments. If only a subset is visible use local windows and bound conclusions accordingly.
