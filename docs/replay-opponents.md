# Practice against a replay opening

**Play** supports a human Terran, Protoss or Zerg against **Companion Bot** in any of the nine matchups. You can also watch two bots play. Install the optional [QueenBot and Ares runtime](queenbot.md) in the checkout. The pilot uses Windows SC2 build 98745, a local map and a fresh bot process per player and attempt.

## Choose a matchup

Close SC2 and open **Play**. Both ways to set up a match leave your saved openings and Game Plan unchanged.

- **From Replay** keeps the original map. Search **All replays**, choose a saved game in **Library** when available, or open a local `.SC2Replay`. Choose **Play as** under either player. Their opening supplies your timeline and timing comparisons. Companion Bot follows the other player. You can switch sides before starting. **Customize matchup** copies your roles, both openings, the bot duration and the map to Custom Match. A saved game does not require separate opening saves. Use **Open in Library** to inspect the selected replay. Return to **Play** to resume setup with the same side and duration. Previewing a local file does not save it.
- **Custom Match** lets you mix two different games. Choose **Companion Bot**. Search and filter either list by player, map, unit, race or strategy. Pick an opening with a click, Enter or a drag to its slot. Repeat to replace it, use × to clear it, or choose **Swap sides** when both can be controlled. Each list scrolls independently below the selected opening and keeps its filters. **Built-in AI** keeps its own map, race and difficulty. Dark’s original **QueenBot preset** is a special Companion Bot opening on King Sejong Station LE.

The opponent’s **Opening** time defaults to its marked endpoint or 5:00. It can go up to 7:30 or the end of a shorter replay. **By** times on tickets describe cumulative production at that timestamp. They can differ from the bot duration and include units later lost or morphed. Hover over the ticket for details. Raid and push times mark recorded move orders. First contact depends on travel and resistance.

### Read the Custom Match map

**Main to main** compares the gold walking route with a direct flight in dashed blue. Change **Your opening** to compare units from its benchmark. If a ground or flying unit is missing, the preview uses an example for your race. Hover over the map for the examples and estimated arrivals if your units left at the benchmark time. On four-start maps, the times span all six pairs and the lines show the pair with the shortest walk.

**Expansions** marks a candidate natural (2) and third (3) at each start. The two rows estimate worker travel from the main to the natural and from there to the third. Short and long refer to the outer thirds of the nine maps in the 5.0.17 ladder pool, using the median distance per map.

These are estimates from starting terrain and base movement speeds. Loading a drop, boosts, upgrades, creep, traffic and cleared rocks can change the timing. A missing route estimate never blocks practice.

### Start practice

Check the preview and choose **Start practice**. Alt+Tab back to Play to compare observed starts with your opening. **Restart match** creates two fresh clients. **End practice** closes the match. **Last match** shows the last attempt while its selections are still active.

When several buildings start almost together, the practice strip adds rows above the usual three as needed, up to six. The readout stays below the strip. For the original ByuN Game 5 opening, [Assisted and Guided](practice.md#train-byuns-2-1-1) adjust upcoming targets as you play. Challenge and other openings keep their original schedule. Your editor layout stays unchanged.

After both clients close, the footer shows how many opponent production steps finished. If it switched to regular play, the footer shows when. A match stopped early shows the latest count and observation time. No opponent progress is displayed during play. This count cannot promote an experimental ticket.

Hover over an opponent with a previous test to see the observed step count, furthest placement and timing. **Move** compares departure to the replay order. **Milestone** compares a defining production or construction event. A positive time means the bot was later. A step more than 30 seconds early or late triggers a separate warning. This includes landings, morphs and upgrades. When the original step details are available, Play names the largest deviation on the card and lists each affected step on hover. **Earlier test** refers to a previous controller.

If a ticket changes while Play is open, choose **Check again**. Play reloads test status and keeps a compatible selection. If the opponent is gone, choose another opening.

| Ticket | What it tells you |
| --- | --- |
| Verified | This opening passed a private SC2 test with the same plan, map, game build, worker code, dependencies and step size. **Paired test** used a second active opening. **Passive test** used an idle opponent. Results can vary under pressure. |
| Experimental | The opening has no current live verification. Map compatibility is checked separately. **Needs retest** means a previous pass exists, but it does not cover this version. |
| Unsupported | The preparation dialog explains the problem. No launchable ticket is created. |
| Custom | A synthetic scenario, kept separate from replay verification. |

## Watch both players

Choose two original replay openings in **Custom Match**, or select a game in **From Replay**. Check the map and choose **Watch bots**. If the openings come from different replays, both must work on the selected map. If the current map is unavailable, the recovery button offers the opponent's original map by name. Both openings stay selected.

Both options start a fresh local match and save its replay. Both bots pay for their own units and play under normal fog. Your saved openings and Game Plan stay as they were.

- **Watch live in SC2** opens the left card’s bot in real time and hides the right bot. **Play as** only changes your practice role. To watch the other player, use **Customize matchup** and put that player on the left with **Swap sides** if needed. You see the bot's own vision. This is a player window, so use camera controls only. Giving orders can change the match.
- **Record only** hides both SC2 windows. After checking that the game clocks agree, Companion advances four game loops as soon as both bots finish their decisions. The footer shows game time and average speed since play started. Speed varies with the hardware and the action. The replay plays at the usual speed. A clock mismatch during loading can cause a retry before either bot receives control.

During live play, Alt+Tab to Companion for a read-only map of both armies. Drag or use arrow keys to pan. Scroll to zoom, hover for details and press Space to fit the map. A red cross marks a confirmed loss. Each controller receives only its own observations. Choose **Return to SC2** to go back to the left bot.

Keep SC2 closed before starting either mode. A built-in AI, an overlay-only build or a preset without two controllable replay sides cannot be watched this way. **Stop match** asks SC2 for a recording even if you finish early, though a match still loading may have no recording yet. **Review replay** opens the game in **Practice history**. **Show file** locates the original recording for playback in SC2. A stopped game has no winner. Neither player's attempt becomes a recommended opening.

Companion keeps one verified copy of each map edition used by these matches in its local profile. SC2 records the map's location in the replay. Keep the map in place for offline playback.

### Pressure openings

**Opening only** means the bot follows the recorded build, economy and unit production. You can scout the opening and practice responding to its army. The bot defends at home and skips the early raid, including air harassment. A gathered army can still attack later. The recording keeps its original **Pressure** label.

Play and Watch Bots use the strategy on each selected replay side. An older prepared ticket can have a different build style. If neither a replay card nor the original is available, the bot cannot confirm the strategy from that style alone. A **Verified** opening score covers the scripted build. It does not certify a Pressure attack.

## What happens after the opening

For supported 2026 and 2025 games, Companion reads the selected player's later army, workers, bases, production structures, tech and research from the original replay. Both players must have a verified 12-worker start. The name on the ticket has no effect on strategy. The opening time sets the end of the scripted build. A push already in progress can continue while the bot starts the next phase.

- The bot pursues the same tech and army even if you counter them. Losing workers, bases or necessary tech can delay the recorded sequence while it recovers. It still has to find a place to build and pay for replacements.
- A tournament observer can keep recording after the players leave. The strategy ends as soon as either of the two players leaves the 1v1. Leaving as an observer has no effect. If the opening itself runs longer, it finishes first. The replay file and its full duration stay available for review.
- If casualties outpace production despite a sustained mineral surplus, the bot can add more of its existing production buildings or tap extra gas at its current bases. It keeps the same unit types and attack schedule.
- Near the supply cap the bot keeps room for the first unit in an upcoming transition. If a surviving army is already at 200 supply, a new unit can still have to wait for losses.
- Once the first unit in a transition is underway, Terran and Protoss can save gas for overdue research before training replacements. Recovery, supply and missing prerequisites come first.
- Zerg uses the selected player's actual creep tumor starts to pace its spread from the beginning of the game. QueenBot chooses sites on the current map. A destroyed tumor still counts toward the pace, while a failed placement can be retried. After the replay ends, spread can continue at the recorded average rate.
- When a recorded group and its attack or move-out can be identified, the controller sends a corresponding force. It can commit to a bad fight. If unit selections become ambiguous, the controller stops deriving new attack orders from them. It can still defend, fight locally and pressure the opponent.
- A later drop needs a boarding order near home and an unload order for the same transport across the map. The bot uses available troops of the recorded types and checks the ship’s actual capacity. It looks for a legal spot near the main, the natural or a flank on the current map. A damaged transport can unload early. An attack that starts loading before the cutoff keeps the original opening squad separate.
- For Zerg, a finished forward Nydus Worm after the cutoff records the time and broad area of the exit. Boarding requires evidence that the player sent those unit types into their own Network. The bot needs its own vision, a legal site and a ready Network. It can miss the attack if the site stays dark, the Network falls or the economy needs to recover. When an exit is lost, the bot tries to unload surviving passengers at home.
- At the end of the source game, the bot keeps a recent healthy composition, trains replacements and continues attacking. If a short source leaves a small force and resources accumulate, it gradually grows that same mix within the supply cap. It can add production capacity, finish a Templar merge or build a Hatchery for extra Larvae. Workers shift back to minerals if gas piles up. After the recording ends, persistent gas shortages can justify one extra mining base if the economy can support it. After heavy losses Zerg preserves the ratio of morphed and unmorphed troops as it rebuilds.
- Escorts follow a unit near the middle of the squad. If all the fighters die, surviving escorts regroup for the next attack. When the bot chooses its own attack timing, the size of the surviving force determines how many reinforcements it waits for.
- After the opening, two or more Orbital Commands can set aside energy for one scan. When a hit has no visible attacker nearby, the bot can scan where its own unit was hit. It has no information about the location of cloaked units beyond its own detection.
- Idle Vipers can draw energy from a healthy base away from combat. Ghosts save EMP for groups with energy or shields. Spellcasters use available abilities on targets they can see, with a shared limit on individual spell orders during a fight.
- The replay bot has one strength setting. After the opening, combat decisions use a short reaction delay and alternate between fronts. Workers return to ordinary mining after the scripted build. Ares still automates routine actions, including individual worker movement during the opening. The built-in AI difficulty selector applies only to the built-in opponent.
- The actual match can end earlier or last longer. Pathing, casualties, supply, tech and available resources affect timings and which units arrive. This is an approximation of the strategy. It cannot reproduce all of the player's orders or guarantee a skill rating.

Earlier games and prepared openings without their original recordings use local follow-up decisions. The original QueenBot preset is unchanged. Personal games in Practice history supply no strategy data.

### Zerg ground attacks

Replay-based Zerglings and Banelings gather on a safe, reachable tile before leaving. A recorded small raid keeps its size. Without a recorded follow-up, a healthy economy aims for 24 Zerglings or Banelings and needs at least 20 together within six tiles of the rally. Roaches, Ravagers and Hydralisks count as four each in that decision. Fewer workers or a single remaining base lower the target. Newly hatched troops gather for another attack.

The front waits briefly for slower troops before contact. After heavy losses, a blocked route or a sustained disadvantage against visible enemies, survivors fall back. The next group can take another approach, wait for the threat to change or build a larger force. Nearby troops defend an attacked base immediately. Distant reinforcements gather behind it. Below 35% health, a Hatchery can call in nearby reserves within 30 tiles once per attack to bring the defense up to six units.

After the Opening, a follow-up squad can intercept defenders on the way to the enemy main. Once it clears that position, the survivors continue toward the known starting location. The worker records this transition as a `squad` event with phase `advance`. Recorded raids and continuation waves keep their own objectives.

#### Committed Ling–Bane attacks against Terran

For an opening without a recorded continuation, the worker can infer an all-in from the Zerg player's own Timing plan. Drone production must stop before the first Ling. Through 3:30 the plan must start at most ten new Drones and one additional Hatchery, at least 20 Lings and at least six Baneling morphs. A move into Roaches or Lair tech excludes the plan. This narrow rule can miss other all-ins. Short cutoffs can also omit the evidence it needs.

The first four Lings move toward a reachable flank and the next pair joins them. They get priority for the six morphs. The escort gathers on the enemy side. A clean assault needs six Banes, at least ten Lings and 80% of the available group together for half a second. If intercepted, the squad can go with eight survivors twelve seconds after the sixth planned Bane completion. It allows up to 20 extra seconds for a large trailing group. Troops caught on the way can fight or seek cover while distant reinforcements keep moving.

Banes get a head start of up to four seconds on the ramp, even with lowered Depots. The Lings can fight exposed defenders while they wait. Banes target a visible raised Depot blocking the ramp. A lowered Depot, a confirmed kill or a clear view of the empty position can release the escort. Losing sight of the wall sends survivors back to regroup. If the wall holds, the squad waits up to 25 seconds for two Banes before making another attempt. Each breach attempt lasts at most six seconds.

Inside the main, the attack prioritizes nearby ground defenders, then SCVs and production buildings. A healthy group can keep pressing after a favorable trade. When the main is clear it searches visible ground buildings and the natural. These decisions use the attacker's own vision.

After the Opening the bot spends on supply, Lings and limited Baneling replacements. It can replace a lost Pool. It keeps committing instead of growing the economy. New pairs move forward and join the fight in groups. After a setback the survivors wait near the approach for reinforcements, using a safer point if defenders cut the route. Smaller groups get a final attempt after 25 seconds together. Against a lone Hellion that nearby Lings can finish in one volley, they have up to two seconds to do so while the Banes hold back. Only an observed death confirms the kill.

Look for `flank`, `lead`, `escort`, `breach`, `finish`, `reinforce`, `press` and `sweep` in private squad events. Check actual movement, Depot states, engagement and losses in the replay. The all-in does not change match termination or enable automatic surrender.

In saved worker trials, inspect `squad` events for the launch reason, member tags, rally and spread. Contact means a visible ground target was within eight tiles. The arrival count tracks how many members entered that range within four game seconds of the first contact. The loss report flags Banelings last seen near a target as possible detonations. It cannot confirm which ones dealt damage.

## Practice on another map

In **Custom Match**, select the map between the openings or choose **Random map**. Play uses the original placement on the opponent’s recorded map. On another map, it checks adaptive placement for both spawns before enabling **Start practice**. Restart keeps that edition. SC2 chooses the starting side.

For example, try an Oracle raid on two maps. Compare when the Stargate finishes and when the Oracle leaves. A longer flight can delay first contact even with the same production timing.

The picker includes compatible installed ladder maps and local map editions with a previous private test. The original replay map must also be available. Each game needs two confirmed 12-worker starts. If an older ticket lacks its start record, open the original game through **From Replay** to verify both players again.

**Original map only** keeps proxies, custom scenarios and other forward production on the recorded map. Some placements require a later geometry check. If a pairing cannot be prepared, select another map or choose **Use original map**. A completed, isolated scouting Pylon can move home for supply. Adaptive does not recreate complex walls, temporary Pylons, Force Fields or worker tricks to remove blockers.

Adaptive layouts are **Experimental**. The map switch keeps your timeline, controls and saved plans unchanged. Map selections and adapted layouts last for this session. A result on the original map never certifies a different layout.

## Add an opponent

In **Custom Match**, choose **Companion Bot → Prepare opening…**. Select a game with its original file available in Discover or use **Open .SC2Replay…**. Choose either participant and set **Through** by dragging the slider or typing a time. The marks show when each new unit type appears. The counts show what that player completed by the selected time. Click **Include** to extend the opening through the next unit type. The initial suggestion is five minutes or the end of a shorter game. The production limit is 7:30. **Prepare opponent** compiles the ticket in the background.

Both participants must have a verified frame-zero economy in a Faster 1v1. Each needs one base and exactly 12 workers of the chosen race. A Zerg player also needs one Overlord. Each starting unit must have its own known ID, distinct across both sides. Eight-Drone and unknown starts are excluded even when the other side is selected. [Supported source builds](../companion/opponents/tracker.py) include specific revisions of 5.0.12 through 5.0.15 and 5.0.17.98745.

The replay must identify the precise map archive. If necessary, choose the original `.SC2Map` or `.s2ma` file. A matching name is insufficient. A three-start map, a missing build command, an unrecognized producer or an unsupported unit or upgrade can prevent preparation. If the compiler validates an earlier cutoff, choose **Shorten to** to accept it. In the preparation dialog, confirm with **Prepare opponent**. Play never shortens a selection automatically. If a replay was moved, **Locate replay…** checks the file against the original content hash.

Play flags older Cyclone openings. [Patch 5.0.12](https://news.blizzard.com/en-gb/article/24009150/starcraft-ii-5-0-12-patch-notes) removed the Tech Lab requirement. [Patch 5.0.14](https://news.blizzard.com/en-us/article/24162754/starcraft-ii-5-0-14-patch-notes) reverted that change. A Reactor cannot produce pairs of Cyclones today. The bot uses current costs and brings forward a planned Tech Lab when possible. It can pay for a new lab on a free Factory pad. If the only Factory is occupied, its planned lab arrives too late or the queue contains a long double batch, the bot can also spend 150 minerals and 100 gas on another Factory and 50 minerals and 25 gas on its lab. Additional buildings receive no credit in the opening. Expect a delay, especially in large batches.

## How the opening works

- The [compiler](../companion/opponents/compiler.py) follows this player's births, morphs, completed foundations, upgrades and production tags. The six styles describe the selected side. Imported tickets use a heuristic. Curated names and styles can reflect a review of the player's actions. A style override does not change the recorded products or placements.
- Play and the private tools share the [map layout reader](../companion/opponents/layout.py) and [Zerg opening reader](../companion/opponents/zerg.py). The portable app opens Play and reads replays independently of the developer tools. Running a replay opponent still needs the local worker and its scripts.
- The [movement reader](../companion/opponents/moves.py) reconstructs that player's selection to date the first relevant outbound order. It may look up to 100 seconds beyond the production cutoff, always stopping by 7:30. If the selection is inconclusive, the bot waits for the required units and upgrades. Each bot makes targeting decisions using its own observations under normal fog.
- A recorded Hellion, Gateway, Blink or Ling–Bane group normally limits how many units join the opening attack. In a [committed Ling–Bane attack](#committed-lingbane-attacks-against-terran), the first selection can represent the future Banelings and the escort joins them separately. Other openings can use reserves to defend home and keep training units during the wait.
- Transport orders help distinguish a ground attack from an airlift. When Marines were ordered into both Medivacs just before departure, the bot can load 12–16 Marines and fly out while Stim finishes. A Warp Prism can carry the first group of Adepts or Sentries ahead of an Immortal. A trial requires actual boarding, travel and disembarkation for these attacks.
- In 2025 and 2026 continuations, the first Mine drop counts Mines ready at dispatch. A later Factory cycle need not delay the Medivac. Ground producers check which adjacent tiles have a path out of the base. If extra survivors would block the last recorded units, the bot can pay for an additional Pylon or Supply Depot.
- The map's neutral resources determine the spawn transform. The controller checks placement in SC2, retries nearby sites and tracks actual foundations. Terran can swap add-ons and land flying producers. Protoss can use Chrono Boost, transform Gateways and warp in units. [QueenBot](queenbot-openings.md) handles Zerg behavior with opening-specific morph, injection, raid and defense logic.
- If an opening rebuilds a Nexus or Command Center on the same spot, release the first reservation once the completed base disappears from the bot's own observations. The replacement still needs a successful placement query and a worker path. A surviving base cannot earn credit for a second construction.
- Workers can clear small mineral blockers on a planned expansion. Gas and construction orders can draw workers from a six-patch gold base. At a remote Protoss geyser the builder can target a visible neutral geyser directly, then wait for the foundation. After two attempts, normal Ares handling resumes. In a Zerg opening with evidence of a cancelled Extractor, a Drone can start a temporary Extractor, free supply for a planned Drone and cancel the matching foundation after the Egg appears.
- A Zerg player can seal a ramp and destroy a building later to leave. The bot checks whether a footprint would close the last ground route and prefers an open alternative within three tiles. Terran and Protoss sometimes keep units the original player lost. If the survivors cause a long supply block, the bot can pay for one extra Depot or Pylon outside the planned sites.
- The controller can finish a structure or morph that began before the cutoff. If only structures remain after the cutoff, the bot can resume training workers and troops once every remaining foundation is visible. Extra units receive no credit for the opening. The controller still checks that those structures finish.
- A Zerg opening that used rich gas can fall behind on a map with ordinary gas. When a spare geyser, Drone and minerals are available, Adaptive can pay for one extra Extractor. This does not count toward the recorded opening. Timings can still slip.
- Production changes when the queued work finishes or a recovery limit is reached. A first push can continue independently for up to 100 seconds. A stalled opening can hand off incomplete. Without a supported continuation, Terran and Protoss use ordinary Ares production, expansion and defense behaviors after handoff.
- For a replay-based Zerg opponent, QueenBot keeps handling mining, injects and Queen control. During continuation, Companion keeps up to four injectors assigned to separate bases and reassigns them after losses. It limits new Queens and expansions, trains reinforcements from available tech and tries to replace essential structures. Banelings need a ready Nest and available Zerglings.
- Play keeps the human socket separate. The bot relay permits only its own raw actions and rejects requests to turn off fog. Human-side observations feed the timing display. Private simulations use a separate two-bot launcher.

### How Adaptive chooses positions

The [opening analysis](../companion/opponents/anchors.py) associates each site with a base, production area, ramp, add-on pad or power source. The [allocator](../companion/opponents/sites.py) finds the main, natural and later bases separately for each spawn. It protects mineral lanes and exits. The bot adjusts rallies, approaches and raid targets to the new enemy bases.

Play estimates terrain from the map's [cliff grid](https://github.com/sc2-arcade-watcher/sc2-file-format-docs/blob/main/t3synccliff.md), [pathing data](https://github.com/sebosp/s2protocol-rs/blob/main/src/cache_handles/pathing.rs), playable bounds and neutral objects. Missing or unsupported geometry stops preparation. The [worker](../tools/replay_bots/adapt.py) applies the same placement rules to observed grids and resources. It uses precomputed sites as search origins if the live layout is tighter. SC2 placement checks still apply.

Terran and Protoss consider nearby Ares placements first where possible. Terran reserves space on the right for add-ons and preserves shared landing pads through swaps. Protoss checks power, including warp-ins, and can move unissued sites after a blocked Pylon. Zerg keeps QueenBot's creep checks and retries. The opening can replace a limited number of lost prerequisites after observed destruction. Normal production takes over at handoff. Full recovery after base loss remains outside this opening controller.

When choosing Terran production sites, the bot leaves two tiles around each Barracks, Factory and Starport, including its future add-on. It checks for a two-tile route back to the rally point and protects existing routes from later construction. These checks also account for foundations assigned to workers. The original recorded opening keeps its scripted sites.

Layouts are keyed by mode, format, source plan, target map digest, spawn coordinates and controller fingerprint. Changing a map or worker invalidates that combination. Adapted layouts and their diagnostics stay separate from the original ticket and its test evidence.

## Private verification

For [regression checks](testing.md#offline-bot-experiments), append `--require-pass` to the trial command. The runner saves each active side's score and exits unsuccessfully if any active opening failed or was disrupted. Default exploratory runs still print scores without requiring a pass.

Keep maps, replay files, trial output and the bot installation local. Use a separate `SC2_COMPANION_HOME` and trial folder outside the checkout. The following example assumes a compatible original 1v1 and its exact map. Only the trial command launches SC2.

```powershell
$trial = Join-Path $env:SC2_COMPANION_HOME 'trials'
.\.venv\Scripts\python.exe -m tools.replay_bots.prepare $trial pair01 $replay $map --seconds 300 300
.\.venv\Scripts\python.exe -m tools.replay_bots.trial $trial pair01 first --tail 160
.\.venv\Scripts\python.exe -m tools.replay_bots.trial $trial pair01 isolate --passive 2 --tail 160
```

To see how a bot follows through on its own, use `--tail` to allow 1–300 game seconds after the last planned goal or move. The default is 105. This leaves both Openings and their scoring rules unchanged.

### Compare a reviewed attack

A slot classified as Pressure retains its source label and appears in the trial result’s `opening_only` list. Exclude these slots from raid comparisons. Use an All-in, Timing, Standard or Macro reference for army execution.

The private [trial runner](../tools/replay_bots/trial.py) accepts `group_dispatch` and `group_until` as Python arguments to `play`. Leave both unset for the control. This experiment runs only in stepped games, separately from wall and continuation trials. Neither side can earn verification. Ordinary Play and Watch Bots do not select it.

1. Match the recording, map, ordered plans, spawn and actual participant to the review. The same plan can appear in more than one recording. Use the **worker slot** as the string key (`"1"` or `"2"`). Bind each active slot to its `ticket` from `key_for(plan)`, `plan_sha256` from `digest(encode(plan))` and reviewed `strategy`. See [compatible openings](../tools/replay_bots/field_strategy.py). The review can differ from the saved plan's style.
2. Keep the original build cutoff. For a Macro comparison, sample the reference and the trial through 10:00. An absolute `group_until=720` leaves up to two more minutes to observe movement. Compare supply, workers, idle production and army mix. Report an early end as missing evidence for later checkpoints. A passive opponent isolates production. In that control only, the reviewed Macro Hellion raid stays home.
3. Use [the dispatch diagram](architecture/14-group-trial.puml) to follow the selected strategy. Check `group_dispatch` for actual membership and missing research. Zerg also records squad launches and reinforcement joins. Confirm travel from recorded positions. A common order alone cannot establish arrival.
4. Separate the original ground roster from reinforcements. `field_contact` anchors an encounter on the enemy half. In `field_result`, `arrived` counts original fighters near enemies on that front within four seconds. `arrival_spread` includes later arrivals. `spread` measures observed weapon cooldown increases. Both spans use game loops. A same-step death has uncertain ordering. Local deaths do not identify the attacker.

Keep the same step, seed, map, spawn and opponent when comparing candidates. Check the effective seed in `result.json` because each rejected join advances it. Compare each launch through its withdrawal or last observed frame. A unit sent again in a later wave must not give an earlier attempt credit for a crossing. A loaded unit can disappear from samples. Missing observations cannot establish a death or a crossing.

The two pinned [swarm openings](../tools/replay_bots/committed_swarm.py) have different first moves. The speed opening sends every available Ling at the rally once the recorded group is ready. The mixed attack waits one production cycle and can replace a lost Baneling from spare Lings. The six remaining escorts stay available for the attack. Neither opening expands after handoff. The first mixed attack and the grouped Gateway attack record their real departure against the original order, including any extra buildup time.

To compare two all-in waves, follow the original unit tags from release to withdrawal. A [forward regroup](../tools/replay_bots/committed_swarm.py) can combine survivors with a fresh batch on the enemy half. A safe route, a gathered force and a clear home base are required. Count the new release separately. A surviving group in active combat can continue past the normal stall timer. Losing vision, taking heavy losses or becoming outmatched still matters.

In reviewed Macro trials, the [bio research policy](../tools/replay_bots/reviewed_army.py) uses the planned Terran facilities and leaves priority purchases first. At 190 supply or after launch, a visible unarmed Overseer alone does not call back that army. The [defense selector](../tools/replay_bots/group_dispatch.py) removes it before choosing the target, so a nearby scout cannot divert a response from an actual raid. Check the visible threats in `group_wait` and the reason in `field_result`. A full army, a release, a crossing and a local fight are four different observations.

At the game limit each stepped worker receives a stop frame. A natural end can instead supply a result for that worker's own side. Check the final `ended` event and any active wave's `field_result` separately from `worker_shutdown`. A clean client exit does not prove that the worker wrote those events. If stop delivery fails, the runner attempts to save both replays before surfacing the failure. Keep missing results unknown.

### Compare a Terran wall

For a private TvZ experiment, add `--raised-wall` to a trial with both players active and no `--through`. The control omits the flag and keeps lowering ready Supply Depots. Play and Watch Bots keep their usual behavior. The experiment records the Terran slot in `raised_wall` and cannot verify either Opening.

The Terran worker tries to raise both ready main-ramp Depots when it sees a ground attacker or Baneling within 12 tiles of either corner. It waits four game seconds after the last sighting before reopening. It matches the nearest unambiguous Depot within 1.5 tiles of each ramp corner and leaves other Depots down. It skips busy Depots and waits about a second before retrying a blocked order. Missing ramp geometry leaves the control behavior in place.

Compare `ramp_wall` sites and `depot_order` requests with observed Depot state changes in both recordings. Check landing and add-on swaps, defenders caught outside, the first breach, reinforcements, worker losses and the match result separately from both production scores. Scripted checks cannot establish whether the wall closed in time or whether units could pass.

Add `--ramp-escort` to `--raised-wall` for a private comparison with a committed Ling–Bane attack. Lings close up behind the slowest Bane as the group attacks a visible Depot. After a confirmed kill, the escort checks sight and a ground route through that position. A second raised Depot alone does not close a witnessed gap. Check `escort_step` for the intended hold behind the Banes. If a witnessed opening is walkable but the ground grid still blocks the old footprint, `breach_wait` allows up to 36 loops for a refresh inside the existing six-second deadline. Check `breach_blocked` for a failed condition. Before `breach_open`, every step on the short route into the main must still be visible, walkable and clear of raised Depots. A cached path alone cannot confirm the gap. The group anchor passing inside produces `breach_crossed`. Verify individual crossings in the recording. Omit the escort flag for the original attack. This option cannot be paired with the natural experiments or used to verify an opening.

After a Ling–Bane force clears the main, it checks the natural, then the edges of both mineral lines and reachable expansion sites on the enemy half. It can attack a lowered Depot in sight during this search. It has no access to recorded enemy positions. Use the two-sided map after the game to distinguish a missed target from an unscouted location.

#### Private Terran control at the natural

Use `--natural-wall` for one Depot at the Terran natural in a stepped TvZ trial with two active players on the recorded map. It cannot be combined with `--raised-wall` or a continuation. Either experiment excludes both players from verification. Leave both flags off for the ordinary lowered control. To compare Zerg policies against the same defender, keep `--natural-wall`, both plans, spawn, seed and step fixed and vary only `--natural-bust`.

The Terran worker projects a point 12 tiles from its natural toward the opposite natural using map geometry. It selects a Depot only when exactly one observed ready Depot lies within six tiles of that point. A missing or ambiguous site gives no raise opportunity. The same visibility, range, hold and retry rules as the ramp control apply at the selected Depot. The worker rechecks the selection after a loss or replacement.

The result field `natural_wall` identifies the Terran slot. Worker events named `natural_wall` record the selected tag, site and observed raised state on changes. A lost selection has empty values. A `depot_order` is only a request. Confirm the raised state at contact and inspect the whole route before calling it a seal. A Factory waiting for a Tech Lab or Cyclones can miss the Reactor swap, shift the Barracks landing or leave an opening. Check both buildings, add-ons and alternate paths on each spawn. A raised Depot alone cannot establish that the defense held.

#### Private attack at the natural

Use `--natural-bust` only for a paired, stepped TvZ trial on the recorded map without a continuation. The flag requests an all-in at the Terran natural. It records the Zerg slot in `natural_bust` and excludes both openings from verification. Omit it for the ordinary controller. The separate `--raised-wall` experiment covers main-ramp Depots only.

The Zerg Opening must cover at least 270 seconds. It needs a speed attack order with at least 16 selected near a burst of six or more Baneling morphs within one second. The plan must include the Nest, speed, one or two new Hatcheries, a halt to Drone production after the first Lings, at least 16 potential escorts after donors are subtracted, another morph and at least eight later Lings. Earlier committed ramp builds and plans that add Roach or Lair tech are excluded. A short clip can omit the morphs even when it contains the move order.

The group stages on a reachable route toward the natural. The worker can issue several due first-wave morphs in one update if separate Lings, resources and abilities are available. Each completion still needs observation. The clean launch waits for the full cohort and a gathered escort for half a second. After a disruption it allows twelve seconds beyond planned readiness and up to twenty more for missing or trailing Banes. The recorded selection does not cap the escort.

The Banes lead at the estimated approach. A visible raised Depot can draw focused attacks while Lings wait behind it. The group reacts to observed gaps, loss of vision and reinforcements as in the committed ramp attack, then pushes through the natural to the main. Check both the actual route and the time from the first Bane to the escort. A lowered Depot near a raised one can look like a gap even when passage is blocked.

If the Depot rises behind the first wave, the worker checks which fighters it saw approach the lowered Depot and then pass its far edge. It keeps that evidence fresh while it can see them beyond the same lowered Depot. Once at least three quarters of the squad and at least eight fighters have crossed, the leaders continue to the natural and then the main. Those still outside regroup separately.

Later, the worker checks for stalled reinforcements outside the visible Depot. An order to attack a distant defender can leave a unit stuck. The group looks for a reachable rally outside enemy fire while the main attack continues. After retreating, it waits for a view of the approach and the defenders’ last positions before moving close again. Escorted Banes can focus the Depot for up to four game seconds. After a brief loss of sight they can resume within that window only with fresh vision. A confirmed opening releases the group, with a short lead for Banes still at the rally. Track each later crossing separately.

To test the later game, prepare a fresh pair with `--continuation` and run two active opponents with `--through`. The latter sets a game-time limit in seconds, after both opening cutoffs and at most 2700. Both originals must support continuation. These trials cannot grant a verification badge.

```powershell
.\.venv\Scripts\python.exe -m tools.replay_bots.prepare $trial pair02 $replay $map --seconds 300 300 --continuation
.\.venv\Scripts\python.exe -m tools.replay_bots.trial $trial pair02 later --through 1200
```

The pair defaults to the two original participants. To use different sources, pass `--second` and `--players` to preparation. Both must match the map digest and the opposing races. Use `--orientation original` or `--orientation opposite` for the first controller's recorded spawn or the other spawn. In mirrors the launcher assigns workers before orders begin. In mixed matchups SC2 chooses spawns.

The private runner checks both clocks before the first order. Even a one-loop difference during startup can stall playback on build 98745. The runner stops after four mismatched joins or eight total joins when looking for a specific spawn. It records discarded starts and checks cleanup before each retry. Keep the first attempt and use a new name for each retry.

The [scorer](../tools/replay_bots/measure.py) checks each participant independently. It matches unique observed product tags and upgrades against SC2's recorded tracker. It checks construction order, sites, add-ons, landing and warp-in locations, defining action and continued production more than 30 game seconds after handoff. Closely timed starts within three seconds can interchange. Site tolerance is three tiles and timing tolerance is 30 seconds. Moves need evidence such as a burrowed transported Mine, an actual Blink or Bile effect, an unloaded Prism group or contact near an enemy economy. Macro and proxy objectives use observed construction. A loss can interrupt a legitimate attempt. Review Disrupted and Failed results and retry ambiguous cases against a passive side.

Each match saves separate observations, scores, both recordings and a cleanup record under `games/<pair>/<attempt>`. A local pass can be installed using `python -m tools.replay_bots.verify <attempt-folder> <slot> <maps-folder> local/replay-opponents`. The verifier re-scores the match and requires agreement between recordings. Keep the original result, both plan digests, frozen source, runtime manifest and recordings. A new score on old evidence retains its original controller identity.

The [controller fingerprint](../companion/opponents/controller.py) includes the step size, the worker source snapshot, QueenBot, Ares and the private Python environment's code, native extensions and configuration. It must match before and after the trial, on installation and in Play. An absent or different fingerprint keeps a compatible historical ticket playable as Experimental. The profile's `opponents` cache uses the replay digest, participant, map digest, cutoff and plan version. An import or an offline check cannot supply verification.

Installing a replacement result for the same opening preserves the previous card and evidence in the private library's `history` directory. The old and new recordings stay under their separate content hashes. Optional files under `timings` add names and step numbers to recorded timing warnings. Play checks them against the plan and proof. They cannot change verification or affect bot behavior.

## Review saved matches offline

Use the [read-only review](../tools/replay_bots/review.py) on one or more attempt folders. It checks both input hashes and re-scores the controlled players against their observations and both recordings. It leaves the original files and Play tickets unchanged.

```powershell
.\.venv\Scripts\python.exe -m tools.replay_bots.review "$trialRoot\games\example\first" "$trialRoot\games\example\opposite"
```

The command prints one JSON record per folder. Compare `recorded_result`, `issues`, `milestone`, `departure` and individual `outliers`. A grade describes that recorded game. The `observations` counters apply today's scheduling rules to the recorded economy and pending work. They flag retries, shortages and possible stalls. Earlier versions might lack some samples. The command reports unusable archives or diagnostics and continues to the next folder. It exits unsuccessfully if the evidence could not be processed.

`departure` compares the attack’s dispatch with its reference time. `movement.half_at` is the first position sample by which at least half the group has moved three tiles from its observed starting positions. For a drop, only transports seen carrying group members count. `movement.delta` measures that sample against the same reference. A missing sample stays unknown. `compared_to` distinguishes a recorded move order from unit readiness. Displacement can include regrouping and does not establish contact by itself.

`sustained` lists units observed completing more than 30 game seconds after the bot returned to ordinary play. Check the unit types to distinguish worker production from continued army production. Both are separate from the opening’s completion count.

For Terran and Protoss training, `queues` compares the ordered producer with the unit's creator in both recordings. `different_producer` lists steps that may have been assigned to a neighboring queue. `unknown` lists missing or conflicting evidence. These diagnostics help interpret individual times when two buildings train the same unit. Only the recorded product and observations count toward completion.

### Replay the observer callbacks

With the optional private worker installed, run the [current observers](../tools/replay_bots/observe.py) against those saved unit changes. Use a new local report path. Both commands work offline.

```powershell
$report = Join-Path $env:TEMP ("sc2-observations-" + [guid]::NewGuid() + ".jsonl")
.\.venv\Scripts\python.exe -m tools.replay_bots.review "$trialRoot\games\example\first" | Set-Content -LiteralPath $report -Encoding utf8
.\local\queenbot\worker\runtime\Scripts\python.exe -I -B tools\replay_bots\observe.py $report
```

The second command checks the plan and observation hashes from the review. It reports the kind, tag and loop matches and compares exact construction sites. A control run keeps the same orders but withholds unit changes and upgrades. Expect zero `command_only_credits`. Older recordings lack producer queue lengths. Compare `same_step`, `missing_steps` and `unexpected_steps` against the original review’s creator tags when identical products differ. New stepped tests record changes in friendly producer position and queue length. This log is disabled during human practice.

Append `--squads` to the second command to compare the recorded first group with today's choice at the same game loop. Compare `squad.recorded`, `squad.current` and `squad.source_selection`. The latter can count transports without passengers. A null loop means there was no recorded group to compare. The check uses sampled positions, the friendly roster and observed tech. Older traces lack hallucination flags. It cannot predict how a fresh match would play out.

Landings reuse a building tag and are checked in the game review. Neither offline command starts SC2 or grants a badge.

## Check adaptive layouts offline

Use the [map audit](../tools/replay_bots/map_audit.py) with the local worker installed. Set `$report` to a new private JSONL filename outside the checkout. The command never launches SC2 or modifies tickets.

```powershell
.\.venv\Scripts\python.exe -m tools.replay_bots.map_audit .\local\replay-opponents $report --map "Blackrock LE" --block
```

Omit `--map` to check every offered edition. Repeat `--map` with an exact label or map digest, or repeat `--ticket` with ticket keys. Add `--replays <directory>` for original tracker balances from files named `<sha256>.SC2Replay`. Add `--costs <file.json>` for mineral and gas prices from the worker. Use `--block` to deny the first ordinary structure site and check the new layout again.

Each `checked` row represents one spawn. Inspect `review` for missing dependencies or a failed check. An `unsupported` opening is skipped before pairing. An `incompatible` edition or pairing is reported once before either spawn can be used. The audit checks order, schedule, reservations, estimated power and creep, and access to movement targets. Recorded balances describe the source game. Only live observations can establish actual production, placement and timing.

## Check a collection

The offline audit measures compile coverage and opening unit frequencies. It reads a folder of local `.SC2Replay` files and a map folder containing `<sha256>.s2ma` files. It writes one row per distinct game to a new file, including exclusion reasons. No game clients start and no tickets are installed.

```powershell
.\.venv\Scripts\python.exe -m tools.replay_bots.audit $replayFolder $mapFolder $newReport --seconds 240 300 450
```

Each cutoff stops at the last full second available. The summary counts each unit once per player who made it by 7:30. A common unit appears in at least 20% of that race's openings or 35% of a matchup with at least 20 player examples. Unsupported versions and maps still count in the denominator when both starts can be verified. Compiling a side does not verify its live behavior.

Add `--checks` to exercise the [offline scheduler checks](../tools/replay_bots/offline.py) on both sides. For resource checks add `--costs <file.json>` with prices from the worker's opening event, for example `{"MARINE": [50, 0]}`. The two entries are minerals and gas. Inspect the per-side `diagnostics` and `diagnostic_error` fields and the summary's `checks`. A diagnostic error leaves both sides in the frequency sample. Missing producers and prerequisites warrant investigation. Estimated queue overlaps can reflect Reactors or Chrono Boost. Sparse tracker balances can describe the instant after spending. Supply stress checks deliberately offer zero free supply.

For Zerg, the per-cutoff `zerg_attack` record identifies the ordinary opening controller, recorded selection, earliest dispatch loop, last planned Drone completion and eligibility for the private natural attack. Compare `wave_jobs` with `reserved_roaches` when reviewing a Roach attack. Morph jobs can reuse the same tag. Birth counts and selection sizes cannot prove arrival, and a transport morph or Nydus Network alone cannot prove a delivery.

Prefer offline checks for routine changes. Aim for roughly nine offline checks per selective live check. Reserve live matches for changed mechanics, ambiguous outcomes and representative checks for each race once SC2 is available for testing. Only an observed foundation, product or move can substantiate that outcome.

## Design references

The worker uses [Ares](https://github.com/AresSC2/ares-sc2). The division between a limited opening, ordinary macro and combat draws on the Terran [why](https://github.com/raspersc2/why/blob/main/bot/main.py#L55), Protoss [really](https://github.com/raspersc2/really/blob/main/bot/main.py#L46) and Zerg [what](https://github.com/raspersc2/what/blob/main/bot/main.py#L53) examples. The runner follows the [SC2 client protocol](https://github.com/Blizzard/s2client-proto/blob/master/docs/protocol.md). Both clients produce a recording so the local scorer can catch divergent game histories.
