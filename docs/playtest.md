# First-session playtest

Can a new player choose an opening, predict which one will play and follow it in StarCraft II?

Keep this sheet with the observer. Give one prompt at a time. Let the player try before offering a hint and record their prediction before revealing the result.

**Session**  Build or ZIP __________  Window size and Windows scale __________  SC2 available __________

Mark **I** (independent), **H** (needed help), **B** (blocked) or **S** (skipped). Note the first hesitation and any hint. Record missing downloads or game access separately from usability problems.

Use a fresh Windows account or point `SC2_COMPANION_HOME` at a new, empty folder with an absolute path. Extracting another ZIP alone keeps the existing profile.

## Find and start the app

- [ ] Ask the player to find the Windows download from the [project page](../README.md). If the release is unavailable or lacks **Game Plan → Multiplayer**, supply the test ZIP and record the switch.
- [ ] Watch them extract the ZIP and open **SC2Companion.exe** with the folder intact.
- [ ] Ask which opening would play. ByuN’s 2-1-1 vs Dark is the only **Library → Practice builds** entry and the **Default**. Each matchup inherits it under **From Default**.
- [ ] Ask them to resize **Getting Started** and explain **0 / 11**. In narrow windows it opens over the page. Can they reopen it after following a shortcut?

## Your first match

Read only the middle column aloud. The IDs match the [panel goals](../companion/getting_started.py). Watch whether players follow the gold ball after using a **↗** shortcut and click the highlighted control.

| Result / goal | Ask the player | What to watch for |
| --- | --- | --- |
| ___ `find` | “Find One-Base Tank Drop and add it to your practice builds. Which opening would play now?” | The shortcut opens **Discover → Practice catalog** and clears **Hide patch conflicts**. Do they notice the patch warning? **Add and select build** completes this goal. ByuN stays active. |
| ___ `default` | “Make Tank Drop your usual opening. What happened to ByuN?” | **Use One-Base Tank Drop** points to **Use this Build Order**. Clicking that Library button opens **Game Plan → Multiplayer**, enables **Automatic practice** and puts Tank Drop above ByuN in **Default**. |
| ___ `matchups` | “Keep Tank Drop first against each race even if you change the default. What happens against Random?” | With **Terran** and **Automatic practice** on, use **+** or drag from Library to put it first in **TvP**, **TvZ** and **TvT**. Each indicator needs an explicit assignment. Inherited cards and **Strategy** choices don’t count. Random uses **Default**. |
| ___ `overlay` | “Show me what you’ll see during the game.” | In **Settings → Customization → In-game overlay**, the check appears once **Customize in-game overlay** displays the strip. |
| ___ `placement` | “Move or resize the strip. Keep that layout.” | Choose **Apply** after changing the strip’s position or size. Reopen the preview to check the layout. |
| ___ `picker` | “Try the loading screen. Which build will play now?” | Opening **Customize loading screen** completes the goal. Its ByuN sample leaves Tank Drop active. Exit with **Done** or **Esc**. |
| ___ `match` | “Play a Faster 1v1 as Terran with Tank Drop. When should you start the next structure?” | The Tank Drop strip must appear in a regular SC2 game with the game in front. Manual practice, replays and Companion’s **Play** tab don’t qualify. Skip if SC2 is unavailable. |

Watch two cues. Can the player read the strip without losing sight of the game? **READY** gives advance notice. **NOW** marks the start as the icon’s left edge reaches the timing line. Check that the strip follows the clock and hides at the score screen. Can the player return from the tray?

## Explore Companion

Expand the second section. On narrow layouts **Practice catalog** and **Practice builds** may read **Practice** and **Builds**.

| Result / goal | Ask the player | What to watch for |
| --- | --- | --- |
| ___ `discover` | “Find a tournament game and inspect how a player opened.” | Preview a replay or opening in **Discover**. Did the first preview load and earn the check automatically? |
| ___ `save` | “Keep one player’s opening and show me where to find it again.” | **Discover → Openings → Save opening** saves one side to **Library → Openings**. **Save replay** alone doesn’t count. Check that Tank Drop stays the default. |
| ___ `practice` | “Rehearse without a game, restart the clock, then return to automatic timing.” | **Ctrl+Alt+F8** starts manual practice. **Ctrl+Alt+F9** resets it. Reset alone earns no check. Use **Exit manual** in the tray menu. |
| ___ `drill` | “Test your memory of a build. What would you retry?” | In **Library → Practice builds**, finish **Recall**. Any score counts. Can the player inspect a missed step or choose **Try again**? |

**Without a replay file**, use **Discover → Practice catalog** for `discover` and `save`. Preview a bundled tournament entry such as Clem’s **3 Mines + Medivac**, choose **Add and select build** and reopen it in **Library → Practice builds**. Record which route the player took.

## Return and debrief

- [ ] Hide the panel with **×**, choose **Quit SC2 Companion** from the tray and relaunch. Check that the panel stays hidden.
- [ ] Restore it with **Getting Started** beside **Settings**. Check width, saved builds and progress. Expect **10 / 11** if only `match` was skipped, **11 / 11** if all goals were completed.
- [ ] Drag the divider right to hide it, then try **Settings → Getting Started → Show the Getting Started checklist → Apply**.
- [ ] Ask which step took the most effort, what the player would do differently next game and which feature they would use again.

## Notes for the next panel revision

Record one observation per row. Include cases where a goal turned green before the player understood it, or stayed incomplete after they achieved what they wanted.

| Goal ID | What the player expected or said | What they did and when the check appeared | Hint given or change to try |
| --- | --- | --- | --- |
| | | | |

Pay particular attention to inherited matchup choices and the two ways to save an opening. The current `match` hint says “The Play tab uses ByuN.” [Play has its own opening selection](practice.md#play-against-the-ai). Check whether the player understands which kind of match advances the guide.
