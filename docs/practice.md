# Practice and keyboard shortcuts

Choose an opening in **Library** to preview it. **Use this Build Order** opens **Game Plan**, moves that card to the front of **Multiplayer → Default** and enables automatic practice. Existing matchup lists and Strategy choices stay in place. Selecting another opening to study it leaves the default unchanged.

The status below **Units alive** shows the current practice clock. Turn off **Automatic practice** in **Game Plan → Multiplayer** to stop automatic selection.

The close button hides the app if a system tray is available. Click the tray icon to bring it back or right-click and choose **Quit SC2 Companion** to stop the server, polling and shortcuts.

**Ctrl+R** restarts Companion while it has focus. It restores the current tab. In Library or a saved Review it restores the preview time. Save edits first. Companion asks before discarding drafts or interrupting practice. In this checkout the desktop build reloads the latest saved Python files using the project's existing virtual environment. A portable copy outside the checkout restarts its installed executable.

Press **Ctrl+↑** to enlarge the active Companion or Review window and **Ctrl+↓** to shrink it. Each press moves one step between 1280×720, 1920×1080, 2560×1440 and 3840×2160. The window centers on its current screen when it fits. These 16∶9 sizes apply to the content in logical pixels. Windows display settings and SC2 stay unchanged.

## Getting Started

Choose **Getting Started** next to **Settings** to reopen the checklist. Use **Settings → Getting Started** to turn it on or off, see the next step or reset progress. Choose **Apply** to save those changes. Hiding the panel keeps your progress and width. Drag the divider to resize it, double-click to restore its width or drag it to the right edge to hide it. In a narrow window the checklist opens over the current view.

Choose a checklist step marked **↗** to see a gold ball guide you to the next control. It pauses inside the highlighted control so you can click it. With animations disabled, the ball appears directly at the destination.

**Find One-Base Tank Drop** searches the Discover practice catalog for a historical opening. Follow the ball to the card, then **Add and select build**. The ball points to **Use this Build Order** in Library. Your active opening stays unchanged until you click that button. Choose **Use One-Base Tank Drop** in the checklist to see the cue again.

Put Tank Drop first in each matchup under **Game Plan → Multiplayer**. The final first-match goal uses a regular SC2 match with the strip visible. Private **Play** uses its own opening selection and hides the checklist during the session.

## Play against the AI

The private Windows build includes **Play** beside **Game Plan**. It uses the installed StarCraft II client (build 98745) and a local map. Choose a Terran, Protoss or Zerg opening. Click a ticket or drag it to **Your opening** in **Custom Match**. Play uses that opening for your timeline, overlay and timing comparisons. Your saved Library selection and Game Plan stay unchanged.

1. Close SC2 and choose **Play → Custom Match → Built-in AI**. Select a cached ladder map, the computer’s race and a difficulty from Very Easy to Very Hard. If the map is missing, open it in SC2 once, close SC2 and click **Check again**.
2. **Use my hotkeys** starts on when Play finds a single compatible active SC2 profile. Play shows its name and uses a temporary copy at launch and restart. Your original stays unchanged. Turn the switch off to use offline controls for this session. If the profile is unavailable or ambiguous, Play uses SC2’s offline controls and leaves existing files alone.
3. Click **Start practice**. You control the game with normal fog at Faster speed. Companion shows the build timeline while the practice game has focus. The overlay toggle and **Ctrl+Alt+F10** control its visibility.
4. **Alt+Tab** back to Play to compare observed starts with your chosen opening. Choose **Return to game**, **Restart match** for a fresh attempt, or **End practice** to close the practice client. Display changes made in this session won’t be saved.

Gold frames mark research. Weapons, armor and shields show their level, such as **+1 Infantry Weapons**. Start the upgrade as its icon reaches the line. In a replay opening, the cue uses the player's recorded order time. For example, ByuN orders Stimpack at 2:58 and it finishes at 4:59.

Play includes an order before your cutoff even when the upgrade finishes later. It requires a single direct, unqueued order and a matching completion for the same player. If the replay only confirms completion, you can still see the upgrade in the replay. Play leaves that cue out of practice.

With the optional bot runtime, choose **Companion Bot** to [practice against a recorded opening](replay-opponents.md). In **Custom Match**, choose openings independently. The selected map determines whether Play uses original or [adaptive placement](replay-opponents.md#practice-on-another-map). Dark’s [original QueenBot preset](queenbot.md) requires King Sejong Station LE. Switching back to **Built-in AI** restores your previous map, race and difficulty.

**From Replay** keeps the original map. Search for a game or open a local `.SC2Replay`, then choose either player. Companion Bot takes the other side. **Customize matchup** transfers both openings and their roles into Custom Match. You can change the opponent’s **Opening** duration independently of the unit counts shown on the tickets.

Both setups default to real time, normal fog and your saved SC2 display settings. To play borderless, choose **Windowed (Fullscreen)** in SC2 before starting practice.

Check map compatibility separately from **Experimental** or **Verified** status. **Needs retest** preserves the previous result when the bot or its dependencies change. Hover for the recorded move or milestone and the largest individual step difference. **Verified** requires a matching local game on this controller.

Companion Bot uses a second SC2 client. Play keeps that window minimized and directs **Return to game** to your player window. **Restart match** closes both clients and starts a fresh opponent, so expect a loading screen. **End practice** closes both clients and the bot.

Play uses the local SC2 API only for a match it launches. Only the opponent’s connection can send bot commands. Play needs no LLM and never attaches to an existing game. During practice, only Play can show an in-game overlay. The normal timing strip, loading picker and automatic reminders stay hidden even if you have another Companion profile open. Turning off the Play overlay keeps the game clear. Your normal settings take effect again when practice ends.

If SC2 closes during startup, check that your monitor is connected and awake. Open SC2 normally to check the display and any pending game updates, then close it and retry **Start practice**.

### Train ByuN’s 2-1-1

Select the original **ByuN vs Dark · Game 5** opening as Terran, either from the saved build or the replay. Use the menu beside **Show build overlay** to change coaching for this session. The trainer needs the original timings through the drop at 4:33.5. Shorter openings and other builds keep their usual timing strip.

- **Assisted** is the default. The game keeps running while the strip waits for a key action. A confirmed order releases the instruction. **ORDERED** means the start time is still pending. If the order disappears or construction is interrupted, the step reopens.
- **Guided** adds a ten-game-second grace period after a missed milestone. By default it shows the delay and lets you keep playing. Automatic pauses require stepped play and proof that a new key order can be seen during a manual pause in this attempt.
- **Challenge** keeps ByuN’s schedule and hides hints, checks and live timing scores. Turn off **Show build overlay** to play from memory. You still get a review.

The nine milestones are the first Depot, Barracks and Refinery, the second Command Center and Barracks, the Factory, starting Stim, the Starport and attaching a Reactor to it. Building the Reactor directly and swapping it from another building both count. Later Depots and individual production cycles never hold the strip.

After each milestone, the next target moves by the difference between your start and ByuN’s. If your Factory is 25 seconds late and your Starport is 15 seconds late, you recover ten seconds. Early starts can move the targets forward. The trainer remembers out-of-order starts, so placing the Starport before Stim still earns credit. **Skip step** in Play or **Ctrl+Alt+F9** on a held instruction lets you continue. Finishing a skipped step later earns credit and keeps the skip in your review.

**Last match** compares actual starts with the original targets. It shows milestone progress, skipped steps, Guided pauses and one suggestion. The drop goal counts all 16 Marines and two Medivacs produced, including units later lost. Loaded Marines keep their identity. Production continues counting after the strip ends. The separate survivor and loss counts describe the most recent observation. Restarting clears the attempt.

### Test a controlled clock

**Real time** keeps SC2 in charge of the simulation. **Stepped 1×** is an explicit input test available before launch against Built-in AI or a replay opponent. The original QueenBot preset uses real time. Stepped play requests one game loop at a time, targeting 22.4 loops per second. It may affect input responsiveness. Choose **Real time** before the next game if you notice lag.

Use **Pause** or **Resume** in Play, or **Ctrl+Alt+F8** while the practice game has focus. Guided can pause once per milestone when the overlay is visible, the required resources and tech are available, no matching order is pending and recent observations show no disruption. A matching native order, Skip or changing modes releases an automatic pause. Hiding the overlay, losing focus or losing reliable samples also releases it. If frozen input stops working, play resumes after 15 real seconds and Guided falls back to delay indicators.

The default shortcuts above follow the start/pause, reset and visibility bindings in Settings. Play keeps its coaching choices separate from saved openings, Game Plan and multiplayer.

## Review a practice game

In **Library → Practice history**, choose **Review a replay** or **Import replay**. The [replay picker](replays.md#discover) looks for the folder where you last played against another human. You can browse to any other folder to select a practice game.

You can also drop a replay into Companion. Games against a computer and supported offline recordings open in **Practice history**. To review a human ladder game as practice, open **Practice history** first. Importing it elsewhere follows the usual replay flow.

Drag the timeline to compare production, surviving units, buildings and losses. The counts come from the recorded game. The two sides are for review only. They never become opening suggestions, Play opponents or Game Plan selections.

The preview stays unsaved until you choose **Keep in history**. Companion keeps the original replay with the review. **Remove from practice history** leaves the file you dropped and any separately saved study copy intact.

## Overlay and automatic practice

The green line marks the current position in the opening. The left edge of an icon reaches the line at its scheduled start. The scroll speed setting controls the distance between icons in pixels per game second.

In **Play**, the next icon counts down over the last three game seconds. Blue means the price is unknown or something is missing. **NEED 80 M** means you need 80 more minerals. Green is advance notice. Amber **NOW** requires a confirmed game loop at or beyond the target and enough minerals. The ByuN trainer also checks gas and prerequisites for key steps. You still choose a valid site. Challenge hides these signals.

If you're late on a tracked step, a timer counts up above the icon. Starting construction freezes the delay and adds a blue check. **+0.8s** means eight tenths of a second late against your opening. Early and on-time starts get no number. Actions without a reliable game signal follow the schedule. Use **Alt+Tab** to compare the observed starts in Play, including early results. Restarting clears the attempt.

In **multiplayer**, green **READY** appears five game seconds before the target based on the clock alone. Focus advances on schedule. Amber **NOW** stays on the previous icon for one second, then a blue check marks it as passed. The multiplayer clock cannot verify construction, so this strip never shows a delay.

Play reads the human client’s game loop and divides by 22.4 for Faster seconds. It compares loops before rounding and smooths movement only between confirmed samples. The separate multiplayer poller uses Blizzard’s local `/game` display clock and stands down during Play. The first observation of construction can trail the start by a polling interval, typically around 0.1 seconds. Outside the trainer, each observed foundation counts in order even if later cancelled. Already complete buildings and extra buildings without a target get no timing score.

**Before your first match**, open **Settings → Customization → In-game overlay** and choose **Customize in-game overlay**. The timing strip and loading picker previews use the bundled ByuN opening, even with an empty Library. Settings stays above the moving ByuN sample, which starts at 2:03 and plays for 20 seconds. Selecting a layer keeps the desktop test running while you arrange it.

- Click the timing strip or background. Drag inside the outline to move it, drag any corner to resize it proportionally, or double-click to reset that layer.
- **Stop test** restores your current practice strip. **Apply** saves your edits and **Cancel** discards them. The practice clock continues independently. During play the strip and macro reminder pass clicks through to SC2.
- Add your own `overlay-preview.jpg` or `overlay-preview.png` to the data folder to replace the bundled HUD guide. Its saved position and size only affect the test. Switching to SC2 uses the game itself.

If the strip disappears over SC2, try **Options → Graphics → Windowed (Fullscreen)**. The app never changes SC2 settings. The placement test works without a match.

**Terran macro cycles** are off by default. In **Settings → Customization → Macro cycles**, enable reminders and choose an interval from 10 to 120 game seconds (default 30). Turn the entrance pulse or system sound on or off separately. Use **Customize macro cycle** to loop the preview. Drag the panel to move it, resize from a corner or double-click to reset its position and scale. **Apply** saves your edits and **Cancel** discards them.

The first reminder appears at the active opening’s cutoff. For ByuN, check SCVs, MULEs, production and supply at 4:35, 5:05, 5:35 and so on. Set **Duration** from 4 to 8 game seconds. The line crosses all four icons in 6 seconds by default, allowing 1.5 seconds per action. Changing the duration leaves the repeat interval unchanged. The macro panel has its own display, position, scale and opacity. Existing profiles start with a copy of the timing strip settings. Reminders follow the game clock and cannot tell which actions you completed. Companion assumes you are playing the Terran opening you armed.

To practice only macro cycles, hide the build order in **In-game overlay** and keep automatic practice enabled with an active opening. Manual practice still shows the strip and stops at cutoff. Replays never trigger reminders.

**First automatic run** — select an opening and click **Use this Build Order**. Check **Game Plan** for the opening that will play. Close the library to the tray and start a Faster match. The tray tooltip also shows the clock status.

| Auto status | Meaning |
| --- | --- |
| Waiting for SC2 | No usable client response yet. Manual practice works offline. |
| Waiting for match | Client connected. The strip stays hidden during menus, loading and the score screen. |
| In game | Following a positive game clock. The automatic strip requires the SC2 window in front. |
| Game paused | The reported time stopped advancing. The strip resumes automatically. |
| SC2 disconnected | Time frozen and strip hidden. Reconnection is automatic. |
| Complete | Cutoff reached with macro cycles disabled. Leave automatic practice on to repeat the setup next match. |

1. Start with [ByuN vs Dark, Game 5](https://lotv.spawningtool.com/23543/). All 21 opening cues work offline, including Stimpack at 2:58 (27 supply). The timing strip ends at the 4:35 move-out.
2. Hover a timeline icon to inspect the action, its time, add-on parent and known supply. Click to jump to it. Drag on the grid or scrubber to change the time. Use **Alt+Left / Right** to step through cues, including simultaneous starts.
3. Start each action as the **left edge** of its icon reaches the white line. A ×N badge groups consecutive matching actions within two seconds of the first. Hover for all times or step through them individually. A third row fits dense bursts inside the existing overlay dimensions.
4. For offline practice, **Ctrl+Alt+F8** starts the selected opening at zero. Use the tray menu’s **Exit manual** to return to automatic timing. The preview clock and the practice clock run independently.

| Default shortcut | Action |
| --- | --- |
| Ctrl+Alt+F8 | Start manual, pause or resume |
| Ctrl+Alt+F9 | Reset manual to zero, ready for F8 |
| Ctrl+Alt+F10 | Hide or show the overlay without stopping time |
| Ctrl+Alt+Shift+C | Show or hide the loading picker |

The default follows the game client and hides when you switch away. For a window spanning displays, placement stays inside the largest visible portion. Without SC2, manual practice uses the primary display. A specific display override uses that whole screen. All pixel values are relative to 1920 × 1080. At 6 px/s the right half gives 34 seconds of notice.

Automatic timing reads only the community `/game` and `/ui` endpoints on 127.0.0.1 port 6119. The app polls every 250 ms during a match, when a preset list is active or during a diagnostic. When waiting for a match with no presets it polls roughly once per second. Whole-second clocks first show the strip at 0:01 or later. Each integer crossing waits for confirmation, so it can lag by a poll plus response and paint time. Mid-second attachment initially lacks the fraction of a second. Fractional clocks interpolate for up to 300 ms. A pause can advance the estimate by that much, or just under a second on integer clocks. Cutoff requires confirmation. A zero resets the clock immediately. Two lower readings confirm a restart when the app misses zero.

## Recall the opening

Select **Recall** beside the scrubber in **Library → Practice builds** or **Discover → Practice catalog**. The timeline and counts disappear. You can practice a tournament opening before adding it to your library.

1. Pick the enabled actions before the cutoff in order. Recall skips Reactors, Tech Labs and Orbital Command upgrades. They remain on the timeline and in the overlay. New Command Centers, repeated structures and research still count. A grouped ×3 Supply Depot takes three picks. Actions at exactly the same timestamp are accepted in either order.
2. Pick the next icon from the same grid each time. The strip shows only steps you have already answered. There is no timer. A wrong pick leaves the step open. **Reveal** gives the answer and advances.
3. The score counts steps you got right on the first try. A wrong answer or reveal marks that step once. Select a result to inspect it on the timeline, or choose **Try again** for a fresh attempt.

**Exit drill** or **Esc** returns to the previous time. The score lasts for this attempt. Recall leaves your saved opening, default build and live practice clock alone.

## Game Plan and match selection

Use **Playing as** to switch between Terran, Protoss and Zerg. Each race has its own saved openings, matchup lists and Strategy board. Filter the Library by name, unit, matchup or tag. Drag a divider to resize a panel or double-click it to reset. With a divider focused, use the arrow keys to resize or Home to reset. The chevron beside Library hides or restores the list.

### Multiplayer

Use this view for ladder and custom games. Turn on **Automatic practice** and drag openings into a matchup or use its **+** button. Reorder the cards to set priority. Ctrl-drag between lists to copy. To remove an assignment, drag it back to Library or select it and press Delete. The opening stays in Library.

Companion uses the player races reported by SC2 and your **Playing as** choice to select a matchup. The picker shows those openings first, followed by every opening in **Default**, with duplicates removed. Edit the shared entries in the Default column. An empty matchup uses Default immediately. Unknown opponents use Default until their race is reported. An opponent reported as Random keeps Default.

The first opening starts automatically. Click another card during loading to use it for this match only. Closing the picker keeps the current choice. No map selection is needed. If loading goes unreported, press **Ctrl+Alt+Shift+C** with SC2 in front to make a pending selection for up to 30 seconds.

### Strategy

Use this view to prepare openings for individual maps.

1. In the pinned **Default** row, choose one backup per matchup. These backups belong to Strategy.
2. Drag an opening onto a map and matchup to set its first choice. The matching backup appears beneath it, or on its own if the slot is empty. Duplicate choices appear once. On small screens, use the matchup tabs.
3. Select either opening and click **Use for next game**. The banner shows the exact choice. You can change or cancel it from either view. For a single opening without a map, use the **···** menu on a Library or Multiplayer card in Game Plan.
4. During loading, the selected opening comes first. The picker offers only the other Strategy choice for that slot, if available. If you do nothing the selected opening starts, even when loading is brief. Your regular choices resume after the game.

**Use for next game** overrides automatic map selection for the next detected 1v1, regardless of the map SC2 loads. Canceled loads, replays and local Play sessions leave the choice queued. Changing your race, disabling automatic practice or restarting Companion clears it.

The board uses the [current 1v1 melee pool](https://sc2.fyi/ladder/maps). **Ground** and **Air** compare main bases. **Main → natural** and **Natural → third** compare walks between bases. **Short**, **Typical** and **Long** compare each route with the full pool, using one median per map. A tie across a boundary counts as Typical. **Varies** means possible starting positions fall into different groups. These comparisons work even when map images are unavailable. Reopen Strategy to retry missing images.

### Automatic map selection

This option is **off by default**. Blizzard’s [license agreement](https://www.blizzard.com/en-gb/legal/08b946df-660a-40e4-a072-1fbde65173b1/blizzard-end-user-license-agreement) restricts unauthorized tools that collect game information or facilitate play. Blizzard hasn’t confirmed this use for ladder play.

1. In **Game Plan → Strategy**, choose your race and assign an opening to a map and matchup. Turn on **Automatic practice**.
2. In **Settings → Customization → Loading screen**, check **Read the map name during loading** and click **Apply**. This works even if you hide the picker.
3. Keep SC2 in front while it loads. When Windows recognizes a current map title, the picker shows the map and the source of the automatic opening. For example, **Blackrock · Strategy** with **TvZ** selected uses your Blackrock TvZ opening first. Its Strategy backup and the usual Multiplayer choices follow, with duplicates removed.

If there’s no usable opening assigned to that map and matchup, Multiplayer keeps its usual order. The shared Strategy backup alone never replaces Multiplayer. An unreadable title, a missed loading screen or a missing Windows OCR language also leaves Multiplayer in control. A click during loading takes priority for that game. The reader can’t switch builds once play begins.

Companion reads a narrow strip under the map preview only when SC2 reports its loading screen. It can retry once during loading. The image stays in memory on your PC. Companion never saves or uploads it, scans the in-game minimap or sends game commands. **Customize loading screen** uses a fictional preview and does not run recognition.

### Loading picker

Choose **Settings → Customization → Loading screen → Customize loading screen**. Drag the dotted header to move the picker. Drag any corner to resize the whole picker, including cards, text and icons. With the header focused, use the arrows for fine adjustments or hold Shift for steps of 10 pixels. Size and position save automatically. **Reset** restores the default size and upper-right placement. Click **Done** or press Esc to leave. The sample leaves your presets unchanged.

The initial picker size adapts to your display. The live picker uses your saved size and position, shrinking to fit smaller game windows when needed. You can also drag its header while a match loads. In **Customize loading screen**, click the background to move or resize it independently. Double-click the background to fit it to the screen again.

The preview uses the display set in Settings, falling back to Companion's current display. Its [illustrative map and portraits](loading-art.md) are placement guides. Selecting a matchup changes the opponent portrait. To check a specific layout, put your own `loading-preview.png` or `loading-preview.jpg` in the data folder and reopen the test. The background appears only during the test.

Change bindings in **Settings → Shortcuts**. Disable **Show opening picker during loading** to keep automatic selection without showing the picker.

### Check the menu signal

Enable **Settings → App & updates → Check SC2 menu signals for one match** and apply. Leave manual practice off. During a match open Options for a few seconds, then return to the game. Leave Companion running for ten seconds after the score screen. Use **Open data folder** to inspect `menu-check.json`. It records the screen identifiers SC2 reports, game time and sampling gaps, then the available result, race, player type and field names at the end. It excludes player names, screenshots and raw responses. The check stops automatically and runs even when automatic practice is off. Enabling it again replaces that report.

Screen changes and a stopped clock are separate signals. If opening Options leaves the list unchanged, the report alone cannot establish that the menu opened.

## Offline icons and personal PNGs

The Windows ZIP includes original 512×512 PNGs for offline use. At launch, if no usable personal pack is selected, Companion looks for cached game icons and downloads missing files from Blizzard in the background. The first download uses about 82 KiB of image data for 17 structures and 18 units. These are native 76×76 textures. Practice works during the download and offline. Research keeps its built-in labels unless you supply artwork.

In **Settings → Icons**, hover over a tile to see a larger preview. Click **Apply** to use your selection. **Cancel** leaves any completed downloads cached.

- **Download or repair** checks the cache. Companion can rebuild a damaged PNG offline from its verified game texture. It requests missing or corrupt source files from Blizzard.
- **Refresh all** requests all 35 textures again for the supported SC2 build.
- **Upscale game icons 4×** smooths enlarged timeline and overlay icons on this PC. Toggle it to compare the preview. Small icons and the original files stay unchanged. Upscaling runs offline without a model and cannot recover missing detail.
- Turn off **Download at launch** for manual downloads only. **Use built-in** switches to the bundled artwork and turns off automatic icon downloads.

**Settings → App & updates → Check for updates** checks for a newer Companion release. This is separate from refreshing icons.

### Use one Terran screenshot

1. In SC2, open **Hotkeys → Terran**. Select **Engineering Bay**, the first structure in the second row, to show its upgrades. Move the pointer away from the icons and capture the full game window.
2. In Companion, open **Settings → Icons**. Press **Ctrl+V** to paste the screenshot or choose a PNG or JPEG with **Choose image…**.
3. Check the preview and click **Apply**. Hover over any icon to see its name and source. **Cancel** discards the preview.

The two grids provide 17 units and 17 structures. The Hellbat shares the Hellion icon. When the Engineering Bay panel is recognized, the preview also shows Infantry Weapons 1, Infantry Armor 1, Hi-Sec Auto Tracking and Neosteel Armor. Higher levels and research from other buildings keep their built-in labels. If the panel is missing, you can still use the 34 grid icons.

Companion saves only the cropped PNGs in a new `Terran-icons-…` folder under **Settings → App & updates → Open data folder**. Your original screenshot and previous packs stay untouched. Nothing is uploaded. If the grid is unrecognized, check that the full Terran menu is visible without other windows or tooltips covering it.

### Use a PNG folder

Select **Settings → Icons → Browse…**, choose your folder and click **Apply**. The app uses your files first and fills gaps with its own artwork. A dedicated `hellbat.png` takes priority over `hellion.png`.

Keep personal files in `%LOCALAPPDATA%\SC2 Companion\icons` so they survive updates. If you set `SC2_COMPANION_HOME`, use the `icons` subfolder there instead. The app detects this folder on first launch or if your selected folder becomes unavailable. On an existing profile, you can select the folder in **Settings**. Only share artwork you have permission to distribute.

Research uses named PNGs such as `stim.png`, `Combat Shield.png` or `Infantry Weapons Level 1.png`. Missing research art gets a labeled badge. Replay imports use identifiable research commands paired with completion events. Ambiguous and queued commands stay unchecked for review. Unsupported commands are omitted.

The inline timeline also looks for `minerals.png`, `gas.png`, `mule.png`, and unit names such as `scv.png`, `marine.png`, `siegetank.png`, `hellbat.png` or `vikingfighter.png`. It draws the swap and lift symbols locally.

The reference pack uses `supplydepot.png`, `barracks.png`, `refinery.png`, `surveillancestation.png` (Orbital Command), `commandcenter.png`, `reactor.png`, `factory.png`, `techlab.png`, `starport.png` and `engineeringbay.png`. Other structure names can use spaces, underscores or hyphens, e.g. `Missile Turret.png`. Use a shared Reactor or Tech Lab icon for all parents. The reference filenames take precedence over variants. On first use, an optional ignored `icons.local` text file beside the executable or at the project root can specify the directory. Keep personal paths and graphics out of distributions.
