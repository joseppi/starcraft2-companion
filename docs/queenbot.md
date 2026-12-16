# QueenBot practice opponent

**Keep QueenBot on Ares for Zerg practice.** Decision and local test results from 15 December 2026. The private pilot is an optional opponent in [Play](practice.md#play-against-the-ai). Built-in AI remains the default.

## Launching the private pilot

Choose **Play → Custom Match → Companion Bot**. Search **All openings** for “preset” and select Dark’s **Original QueenBot preset**. Use King Sejong Station LE and choose **Start practice** to face Dark’s Game 5 opening. The match runs in real time until it ends or you stop it. The player inherits the installed SC2 display settings. Only the bot gets a window override. The launcher watches its process during map loading and play, minimizing its window again if SC2 restores it. A restart creates a new pair and a new bot.

The desktop owns both clients, verifies their local connections and checks the map, races, input mode and hotkeys. The [worker](../tools/queenbot_player.py) receives only the Zerg connection’s responses through its private pipes. Only that connection can send raw unit actions. Ares refreshes unit data every four loops in real time, so the worker requests observations at that interval. The opening can diverge from accelerated trials or hand off to ordinary QueenBot play after a stall.

This checkout uses a separate, local Python 3.12 environment. The practice screen offers QueenBot only when the worker script and its interpreter are present. The private install lives under the ignored `local/queenbot/` directory. Keep the recovered opening orders there. Its `worker/` subfolder holds the pinned pilot modules, runtime, vendor sources, placement hints, map archive and the two configuration templates in `opening/`. The [launcher](../companion/play/queenbot.py) checks the private pilot files and map before opening SC2. No bot runtime, map or replay data is included in the public build.

## What matters for practice

The opening should build the right structures in roughly the right places and order. The player should recognize the opening and get a useful practice game. Small timing differences and different combat decisions are acceptable.

Keep QueenBot’s mining, scouting, creep, defense, combat and follow-up. Retain the early Queen inject adjustment used in the comparison. Look at individual behaviors from other bots such as WilldZergBot when a specific gap appears. Switching opponents would still leave us needing a policy for replay placement.

## What changed

The reference is Dark’s Zerg opening against ByuN on King Sejong Station LE. Giving Ares the list of structures left site selection to its Zerg opening runner. Its local search near the main ran out of valid sites. The second Evolution Chamber belongs at the natural in this opening.

The pinned [Ares Zerg build runner](https://github.com/AresSC2/ares-sc2/blob/bc405fca5c4b4b680038623b9f9db79f37d8405f/src/ares/build_runner/build_order_runner.py#L667-L694) chooses one center near the starting base for each search. With a search distance of five, [python-sc2](https://github.com/august-k/python-sc2/blob/194cd34b0ac53aa387fda65c0fc3fc3ed7452697/sc2/bot_ai.py#L667-L733) checks the center and two rings at offsets of two and four tiles. That covers at most 25 distinct candidates. A retry can revisit the same blocked locations while other bases have room. This explains a possible stall. The local tests do not establish how often it happens across Ares bots.

The [placement hook](../tools/queenbot_placement.py) attaches to one initialized Ares runner in the pilot. The caller verifies the map edition and spawn, rotates the replay sites for the opposite starting position and supplies one-based `SiteHint` entries. Bind each building to its construction start in the replay. Dark issued the Chamber commands in the opposite order from the starts.

- For the Spawning Pool, both Evolution Chambers and the Baneling Nest, prefer the replay site. Check the footprint, creep, mining lanes, reservations, SC2 placement reply and the chosen Drone’s route. Try nearby cells, the open side of the base and then other ready bases. Retry lost jobs after checking the tracker, worker orders and foundations.
- For the two Extractors, prefer the replay geysers at the main and natural when free. Fall back to Ares if the preferred geyser is unavailable.
- Ares retains worker jobs, construction callbacks, step advancement, expansions and the remaining orders. Keep the existing stall timeout. Never count a timeout as a completed opening.

## What happened in StarCraft II

These runs used SC2 build 98745, QueenBot `6dd5473`, Ares `bc405fc` and the same 78-action opening. Each game ran to 7:30.

| Run | Opening | Observed construction |
| --- | --- | --- |
| Original, passive Terran | 54/78, stalled at step 55 | Ares returned no site 841 times. After 75 game seconds the pilot abandoned the opening. |
| Tech placement, passive Terran | 78/78 at 4:52.5 | Both Chambers started at the replay sites. Six of eight sites matched. Ares took both Extractors at the main. |
| Tech and gas placement, manual Terran input | 78/78 at 4:49.0 | Opposite spawn. Seven sites matched after rotation. The second Chamber moved one tile. All eight structures started in order and finished. |

In the manual game, Ares rejected the preferred second Chamber site. The alternative started at 4:00.6. Six Drone steps followed, the Nest finished at 5:27.5 and both +1 upgrades were complete by 6:34.9. Two Terran commands make this a useful placement test outside the passive comparison. The timings and the later army can differ from Dark’s. These results cover one opening on one map.

For future tests, compare identical build lists and verified map editions. Record the spawn and any human input. Match observed foundations to completed structures by unit tag, then check for resumed Drone production, both upgrades and normal handoff. Keep replays, extracted coordinates, bot packages and game logs local. The [focused tests](../tests/test_queenbot_placement.py) use synthetic positions.

## Other Zerg openings

The separate [replay opening experiment](queenbot-openings.md) tested ten more ZvTs on seven maps with a temporary production and placement controller. Nine reached all planned steps on the first attempt. All 70 buildings finished. Keep the strategy with QueenBot and use replay data for the opening. The desktop pilot above still uses Dark’s opening. The experiment adds no new Play choices.

The private [first push and home defense tests](queenbot-openings.md#first-push-and-home-defense) cover Roaches and Ravagers, Mutalisk harassment and a conditional Corruptor response. Select only replays with 12 verified starting Drones. Always exclude eight-Drone and unknown starts.
