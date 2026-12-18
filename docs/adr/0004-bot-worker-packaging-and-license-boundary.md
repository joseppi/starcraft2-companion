# Bot worker packaging and license boundary

`Ares` and `QueenBot` depend on `SC2MapAnalysis` and `cython-extensions-sc2`, which are licensed under GPLv3, whereas SC2 Companion is MIT-licensed (with dynamically linked LGPLv3 Qt). To keep `SC2Companion-Windows-x64.zip` lean and free of GPLv3 dependencies while still offering one-click bot sparring, the experimental bot worker is packaged separately as `SC2Companion-BotWorker-Windows-x64.zip` on the same GitHub Release and executed strictly as an isolated child process over standard input/output pipes. Users install it on demand into `<profile>/bot-worker/` after SHA-256 verification.

## Consequences

- `Play` vs Built-in AI works out of the box in the main portable ZIP with zero GPLv3 dependencies.
- `Companion Bot` and `Watch Bots` remain separated across an OS process and pipe boundary, preserving the MIT/LGPLv3 licensing of the main distribution while shipping full GPLv3 notices and source links with the optional bot worker.
- Installing `<profile>/bot-worker/` under `%LOCALAPPDATA%\SC2 Companion\bot-worker\` (or `$SC2_COMPANION_HOME\bot-worker\`) lets the bot runtime survive main app ZIP updates.
