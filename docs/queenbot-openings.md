# Replay openings for QueenBot

Use one QueenBot participant on Ares. A replay specifies which units to produce, which upgrades to finish and where to place the buildings during the opening. QueenBot keeps its economy and unit managers. The [QueenBot preset](queenbot.md) still uses the separate Dark opening. Use [Play → Replay](replay-opponents.md) for a selectable opening.

**Use only verified 12-Drone starts.** Check the Zerg player's distinct frame-zero tracker births before research, reproduction, tests or analysis. Exclude eight-Drone games and any other or unknown start from selections and aggregate results. Never adapt an eight-Drone build by offsetting workers or times. Check the live start separately.

For Replay opponents, check both sides for exactly 12 starting workers. QueenBot can rebuild a lost Hatchery after handoff. Recovery of every lost base under attack remains outside this opening milestone.

For a Spine or Spore Crawler, try the recorded tile first. At the planned start, a blocked tower near a ready base can use a nearby 2×2 footprint within three tiles. The search excludes overlaps with resources or town halls and keeps previously clear mining routes clear. Ares and SC2 still check placement and worker access. Wait until two game seconds after the planned start before trying a wider fallback. Any placement beyond three tiles misses the target.

## First push and home defense

The private worker can opt into [combat decisions](../tools/queenbot_combat.py) through the [Ares adapter](../tools/queenbot_combat_ares.py). Use a new controller for each match. The replay determines the opening's production and gives the attack its units. When the source selection identifies a first push, its order supplies the departure time. Movement, targets and disengagement are bot decisions.

- **Ground push** — Wait for the planned Roaches and Ravager morphs. Gather the surviving units and keep the group together on the way to the enemy main. Focus nearby threats, then workers. Aim available Corrosive Bile at stationary targets where possible and check nearby allies and pending casts. Pull back on a decisive predicted loss, an unreachable flying threat, heavy damage or a failed rally.
- **Mutalisk raid** — Use the first eight seconds of Mutalisk completions when the opening has fewer than three Roaches. An early defensive pair stays behind. Raid the main mineral line, avoid visible anti-air, check the natural if the main is dangerous or empty and return home when both lines are exhausted.
- **Corruptors** — Guard ready bases. For visible aircraft closing from within 48 tiles, move up to 16 tiles out to meet them. Engage within 24 tiles and return when the threat leaves. A recent sighting of an armed aircraft or air support can justify at most two extra orders per game. Require a completed Spire, reserve unstarted opening costs and let QueenBot spend first. Keep 100 minerals, two supply and a Larva free. Check deaths on every observation, even between decisions. Expire other sightings after 35 game seconds.

After QueenBot initializes, set `self.opening = ReplayOpening(self, plan, emit)` and `self.combat = ReplayCombat(self.opening)`. Preserve the existing QueenBot managers and worker contract below. In each step, call `await self.combat.update()` after `await super().on_step(iteration)` and before Ares executes its queued behaviors. The controller binds the attack to confirmed product tags once. Production returns to QueenBot on the usual handoff, even during an attack. Stop on disruption or after 100 additional game seconds. Keep supplementary orders separate in the score.

## Combat trials on 16 December 2026

Of 389 distinct verified 12-Drone games screened, ten produced five or more Mutalisks by 7:30. Elazer's game from HomeStory Cup XXVI in the [SC2ReSet archive](https://zenodo.org/records/14963356) provided the full first wave and a verified local copy of its map. The original opponent names below identify the source replays.

| Source opening | Steps observed | Exact sites | First private match on SC2 build 98745 |
| --- | ---: | ---: | --- |
| Reynor vs Maru, Ultralove | 31/31 | 4/4 | Two Roaches and one Ravager killed 12 SCVs and the Command Center. Eight Bile effects appeared. Seven matched damage at impact before the game ended. |
| Elazer vs BabyMarine, Ley Lines | 142/142 | 16/16 | The eleventh Mutalisk arrived 16.74 seconds late. All 11 raided, killed 12 SCVs, checked the empty natural and returned alive. |
| Serral vs HeroMarine, 10000 Feet LE | 196/196 | 23/24 | Two Corruptors appeared. Queens killed all three Vikings before the Corruptors could shoot. |

All 44 foundations started in source order. One Infestation Pit moved one tile on retry. The two attacks faced a passive Terran. The third match used scripted Vikings with normal resources and fog. A few independent Queen creep-tumor orders failed to reach their targets. All three openings finished without excess production before handoff.

The original defense missed a one-observation death and bought Corruptors based on the dead Viking. The corrected central test waited for a live contact. Queens still killed the Vikings first. Keep verification runs separate from the original three scores.

In a second verification match with the same corrected controller, Zerg spawned on the opposite side. The third Viking departed at 8:31 and flew along the map edge toward the main. Both Corruptors intercepted it, fired six shots between them and returned home. A Spore Crawler got the kill at 9:30. Both verification matches completed all 196 goals and placed all 24 foundations exactly.

### Separate checks against prepared defenses

- On Ultralove the squad approached a Marine defense. The observation nearest the turn showed 11 Marines. All three units retreated at 3:59 and were back at the starting base by 4:39 with full health.
- On Ley Lines a Missile Turret triggered evasion. The first check stopped at 7:27 because the logger could not serialize Ares' NumPy grid coordinates. The adapter now converts waypoints to native floats for SC2 and the event log. In the next match, with the spawns reversed, all 11 Mutalisks turned away, checked the empty natural and returned by 8:01 without taking damage.

The original scores exclude these follow-ups. QueenBot also had some rejected creep-tumor orders and one failed Nydus Network placement after handoff. The next Nydus foundation started about a second later. The pinned Ares simulator separately kept the ground group pushing against one Marine and withdrew against 25. Offline tests cover insufficient resources, hidden contacts and the missed death. The live checks used scripted defenses. Performance against a human player remains untested.

## Earlier production trials

On 15 December 2026 the private experiment ran ten different tournament ZvTs once each on seven maps. Each match used SC2 build 98745, an idle Terran, normal resources and normal fog. This tested construction and production. It did not test attacks, drops, response to pressure or rebuilding after losses.

| What the game reported | Result |
| --- | --- |
| Openings that produced every target | 9/10 |
| Openings that also had no extra products | 8/10 |
| Planned production steps confirmed | 735/742 |
| Completed buildings | 70/70 |
| Exact sites, adjusted for spawn | 66/70 |
| Sites within three tiles, including exact | 68/70 |
| Games with every foundation in source order | 8/10 |
| Median absolute difference in foundation start times | 1.02 game seconds |

The completed openings included a fast Pool, Spine defense, three Roaches into a Ravager, early Burrow, three-base Roaches, transport Overlords, a fourth base with double Evolution Chamber, Hydralisks and Infestors.

- The first game made two extra Drones and two extra Zerglings. Matching the actual Egg to its order prevented a retry when SC2 selected another Larva. The following nine games had no excess production before handoff.
- The Ling/Bane opening reached 68/75. Its Nest finished and all 64 Lings appeared. The pinned command 4121 mapped to an Observer action on this build. A later live check matched the available Zergling command to the server's morph name. Seven distinct Zerglings became Cocoons and then Banelings. The check ran after the final opening and earned no credit in either game.
- A Hydralisk Den landed 17.46 tiles from its intended site. Three pairs of buildings started in reverse order across two games. Those pairs were less than 2.4 seconds apart in the sources. Offline revisions rank alternatives across bases by distance, give earlier sites time to start, and allow work to continue past a blocked site. These revisions still need a live comparison.
- QueenBot produced more Drones, Queens and Overlords after all ten handoffs. No autonomous Ling/Bane follow-up appeared in the observation windows. An unsupported Nydus cargo-panel request ended the Hydra game's follow-up about 72 seconds after handoff. The final game's follow-up skipped that UI action.

The [desktop relay](../companion/play/queenbot.py) also accepts only raw unit actions. Before exposing more openings in Play, check Nydus handling in real time. The ten-game experiment did not exercise the desktop relay.

Offline checks covered both spawn positions for the ten openings and 13 additional tournament ZvTs with local maps, for 46 completed simulations. The extra replays were limited to their first six minutes or the final full game second if earlier. One required an additional Overlord when the simulated army survived. These tests use simulated resources and observations. They cannot verify a site's legality in a live game.

## Compile a plan offline

Use the repository environment and a private folder outside the checkout. Choose a Faster, 12-Drone ZvT on a supported build (5.0.14.93272, 5.0.14.94137 or 5.0.15.95841). Set the endpoint in game seconds, up to 450. Stop once the defining units or tech have appeared. The compiler needs the exact map archive for this game. Omit `--map` to look in the local SC2 map cache.

```powershell
$env:SC2_COMPANION_HOME = Join-Path $env:TEMP 'SC2 Companion opening experiment'
uv run --locked python -m tools.queenbot_plan "$HOME\Replays\example.SC2Replay" --until 240 --map "$HOME\Replays\example.SC2Map" --out "$HOME\Replays\opening.json"
```

The [compiler](../tools/queenbot_plan.py) checks the replay's map digest and both starts. It creates a new file, refuses to overwrite an existing one and never starts SC2 or downloads a map. Keep replays, map payloads and plan coordinates local. Compiling a file does not register it in Play.

## What the plan means

- The [extractor](../tools/queenbot_replay.py) follows the Zerg participant. It uses tracker ownership for births and the resolved player object for game commands. An Egg's creator tag includes its recycle counter. Two Zerglings from one Egg count as one step. A subsequent Baneling or Ravager is a separate morph.
- Require completed units, morphs and upgrades by the cutoff. Include foundations started by then if the source replay confirms they finish, even if they finish later. Exclude cancelled Extractors, failed expansions and creep tumors. Match the requested site to the foundation tile, including repeated target updates. Count the buildings in the order construction started.
- Compare timings at 22.4 game loops per second. Queen starts are inferred from the supported patches' training duration. A command alone cannot confirm completion. The bot can advance a planned Overlord to avoid a supply block when it skips a cancelled Extractor.
- The [scheduler](../tools/queenbot_opening.py) handles ordered production, independent work during tech or Larva waits, supply and morph parents. A new Egg can use a sibling Larva on the same base. Associate it with one order by the observed training ability and tag. Count the completed units separately.
- If more units survive than in the replay, production can hit the supply cap. First advance the next planned Overlord. After all planned Overlords finish, count the supply that unfinished bases and Drone construction will free. If a due order is blocked and the plan still falls short, allow an extra Overlord. Log it separately and exclude it from the goal count. This recovery was tested offline.

## Private worker contract

The [Ares adapter](../tools/queenbot_ares.py) uses the existing private runtime and the [pinned dependencies](../THIRD_PARTY_NOTICES.md#optional-local-queenbot-pilot). The desktop process has no dependency on Ares. In the trial, the host verifies the map, game version, race, spawn and 12 starting Drones, then constructs `ReplayOpening(ai, plan, emit)` after QueenBot initializes a fresh build runner. Keep one controller per match. The event sink accepts an event name and keyword data.

The controller supplies the active runner's production callback. Leave QueenBot's step and manager updates active. The trial host keeps the pilot's early Queen inject assignments, caps the existing Mining behavior at the controller's requested workers per gas, and calls `finish("disruption")` if QueenBot ends the build early. The opening reserves Overlords when transport morphs are required and postpones independent Overseer production. At handoff QueenBot's ordinary macro resumes.

Prefer the replay site for the actual spawn. The compiler compares neutral geysers to select rotation or diagonal reflection. For reflected maps, align expansions with nearby resource clusters. Use the actual neutral unit for gas. Ares and SC2 check the building footprint and the chosen Drone's route. If a location fails, search near the intended site before looking farther away. Keep pending worker costs reserved. Retry missing assignments after checking the worker job and orders.

A stall or deadline returns control with an explicit reason. A successful handoff requires the requested products to have appeared. Measure building starts, completed structures by tag, cumulative units and excess production independently of the runner. A matched transport, research upgrade or army composition says nothing about tactical execution.

## Verification

Run the [combat tests](../tests/test_queenbot_combat.py), [synthetic opening tests](../tests/test_queenbot_opening.py) and [original placement tests](../tests/test_queenbot_placement.py).

```powershell
uv run --locked pytest -q tests/test_queenbot_combat.py tests/test_queenbot_opening.py tests/test_queenbot_placement.py
```

For a live comparison, freeze the selected targets in advance, keep the first attempt and record any human input separately. Use the existing client ownership and settings protections. Do not mix the original manual Terran Game 5 with passive trials.
