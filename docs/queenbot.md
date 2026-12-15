# QueenBot practice opponent

**Keep QueenBot on Ares for Zerg practice.** Decision and local test results from 15 December 2026. The private pilot is an optional opponent in [Play](practice.md#play-against-the-ai). Built-in AI remains the default.

## Launching the private pilot

Choose **Play → QueenBot → Play QueenBot** to play Terran against Dark’s Game 5 opening on King Sejong Station LE. The match runs in real time until it ends or you stop it. The player inherits the installed SC2 display settings. Only the bot gets a window override. The launcher watches its process during map loading and play, minimizing its window again if SC2 restores it. A restart creates a new pair and a new bot.

The desktop owns both clients, verifies their local connections and checks the map, races, input mode and hotkeys. The [worker](../tools/queenbot_player.py) receives only the Zerg connection’s responses through its private pipes. Only that connection can send raw unit actions. Ares refreshes unit data every four loops in real time, so the worker requests observations at that interval. The opening can diverge from accelerated trials or hand off to ordinary QueenBot play after a stall.

This checkout uses a separate, local Python 3.12 environment. The practice screen offers QueenBot only when the worker script and its interpreter are present. The private install lives under the ignored `local/queenbot/` directory. Keep the recovered opening orders there. Its `worker/` subfolder holds the pinned pilot modules, runtime, vendor sources, placement hints, map archive and the two configuration templates in `opening/`. The [launcher](../companion/play/queenbot.py) checks the private pilot files and map before opening SC2. No bot runtime, map or replay data is included in the public build.
