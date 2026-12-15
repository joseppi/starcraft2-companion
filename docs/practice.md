# Practice and keyboard shortcuts

Choose an opening in **Library**. The highlighted row controls the preview and **Manual practice**.
The row labeled **Armed** is the fallback for the next match. The name below the list stays visible even when a filter hides the armed row.
Use **Disarm** to stop automatic practice.

The close button hides the app if a system tray is available. Click the tray icon to bring it back or right-click and choose **Quit SC2 Companion** to stop the server, polling and shortcuts.

**Ctrl+R** restarts Companion while it has focus. It restores the current tab. In Library or a saved Review it restores the preview time. Save edits first. Companion asks before discarding drafts or interrupting practice. In this checkout the desktop build reloads the latest saved Python files using the project's existing virtual environment. A portable copy outside the checkout restarts its installed executable.

**Before your first match**, open **Test overlay** in the Library. Settings stays above the moving ByuN sample, which starts at 2:03 and plays for 20 seconds. Selecting a layer keeps the desktop test running while you arrange it.

- Click the timing strip, Reference panel or background. Drag inside the outline to move it, drag any corner to resize it proportionally, or double-click to reset that layer. **Preview Reference** toggles the sample panel.
- **Stop test** restores your current practice strip. **Apply** saves your edits and **Cancel** discards them. The practice clock continues independently. During play the strip and Reference panel pass clicks through to SC2.
- Add your own `overlay-preview.jpg` or `overlay-preview.png` to the data folder to replace the bundled HUD guide. Its saved position and size only affect the test. Switching to SC2 uses the game itself.

If the strip disappears over SC2, try **Options → Graphics → Windowed (Fullscreen)**. The app never changes SC2 settings. The placement test works without a match.

**First automatic run** — leave ByuN armed or select another opening and click **Arm for SC2**. Close the library to the tray and start a Faster match. The tray tooltip also shows the clock status.

| Auto status | Meaning |
| --- | --- |
| Waiting for SC2 | No usable client response yet. Manual practice works offline. |
| Waiting for match | Client connected. The strip stays hidden during menus, loading and the score screen. |
| In game | Following a positive game clock. The automatic strip requires the SC2 window in front. |
| Game paused | The reported time stopped advancing. The strip resumes automatically. |
| SC2 disconnected | Time frozen and strip hidden. Reconnection is automatic. |
| Complete | Cutoff reached. Leave the opening armed to repeat it in the next match. |

1. Start with [ByuN vs Dark, Game 5](https://lotv.spawningtool.com/23543/). All 21 opening cues work offline, including Stimpack at 2:58 (27 supply). The overlay ends at the 4:35 move-out.
2. Hover an icon to see its time, action, add-on parent and known supply below the preview. Click it to jump to that action. Use **Alt+Left / Right** to step through cues, including simultaneous starts, and **Ctrl+Space** to play or pause. The small ticks mark cues. **Loop 30 s** repeats the selected section. On a cue it starts five seconds earlier when possible and shifts the final section back to fit before cutoff. Choose **End loop** or scrub outside the section to stop repeating.
3. Start each action as the **left edge** of its icon reaches the white line. A ×N badge groups consecutive matching actions within two seconds of the first. Hover for all times or step through them individually. A third row fits dense bursts inside the existing overlay dimensions.
4. **Manual practice** starts at zero without SC2. **Retry** immediately restarts. **Exit manual** hands timing back to the armed opening. **Arm for SC2** follows the SC2 clock for the chosen opening. Selection and activation are independent. A reviewed preview opens on its benchmark. Other previews start at the first cue. Practice time is shown separately below it and begins at zero in manual mode.

| Default shortcut | Action |
| --- | --- |
| Ctrl+Alt+F8 | Start manual, pause or resume |
| Ctrl+Alt+F9 | Reset manual to zero, ready for F8 |
| Ctrl+Alt+F10 | Hide or show the overlay without stopping time |
| Ctrl+Alt+Shift+C | Show or hide the loading picker, or toggle click-through reference details during practice |

The default follows the game client and hides when you switch away. For a window spanning displays, placement stays inside the largest visible portion. Without SC2, manual practice uses the primary display. A specific display override uses that whole screen. All pixel values are relative to 1920 × 1080. At 6 px/s the right half gives 34 seconds of notice.

Automatic timing reads only the community `/game` and `/ui` endpoints on 127.0.0.1 port 6119. The app polls every 250 ms during a match, when a preset list is active or during a diagnostic. When waiting for a match with no presets it polls roughly once per second. Whole-second clocks first show the strip at 0:01 or later. Each integer crossing waits for confirmation, so it can lag by a poll plus response and paint time. Mid-second attachment initially lacks the fraction of a second. Fractional clocks interpolate for up to 300 ms. A pause can advance the estimate by that much, or just under a second on integer clocks. Cutoff requires confirmation. A zero resets the clock immediately. Two lower readings confirm a restart when the app misses zero.

## Game Plan and match selection

1. Choose **Game Plan → All maps** to set shared lists. Filter the Library backlog by name, unit, matchup or strategy. Drag a card into **Default** for unknown or Random opponents, or into **TvP**, **TvZ** or **TvT**. The first build (◆) is the automatic choice.
2. Drag to reorder, Ctrl-drag between groups to copy, or drag back to the backlog to remove an assignment. The Library entry stays intact. Right-click a card for the same actions. Hover for a short summary or click to open the full Library timeline.
3. For an exception, select a specific [ladder map](https://news.blizzard.com/en-us/article/24259080/starcraft-ii-5-0-16-patch-notes) and fill the relevant lists. The picker tries the map's matchup list, then the same matchup under All maps, then the map's Default and the shared Default. Empty lists ultimately fall back to the armed build.
4. Choose **Test picker** for a full-screen loading preview. Drag the dotted header to move the picker. Drag any corner to resize the whole picker, including cards, text and icons. With the header focused, use the arrows for fine adjustments or hold Shift for steps of 10 pixels. Size and position save automatically. **Reset** restores the default size and upper-right placement. Click **Done**, press Esc or try a build to leave. Testing leaves your armed build and presets unchanged.
5. Enable **Use presets** and **Arm for SC2** for real matches. Disarming stops automatic practice. Manual practice always uses the selected build.
6. On a reported loading screen, choose the map or matchup if needed. Click a build to override the automatic choice for this match only. Closing the picker keeps the current choice. The picker disappears when the game clock starts. If loading goes unreported, press **Ctrl+Alt+Shift+C** with SC2 in front to make a pending selection for up to 30 seconds.

The initial picker size adapts to your display. The live picker uses your saved size and position, shrinking to fit smaller game windows when needed. You can also drag its header while a match loads. In **Test picker**, click the background to move or resize it independently. Double-click the background to fit it to the screen again.

The preview uses the display set in Settings, falling back to Companion's current display. Its [illustrative map and portraits](loading-art.md) are placement guides. Selecting a matchup changes the opponent portrait. To check a specific layout, put your own `loading-preview.png` or `loading-preview.jpg` in the data folder and reopen the test. The background appears only during the test.

Map and race data can be missing or late. The matchup assumes a Terran player in a 1v1 game. Unknown maps use **All maps**. The **Read map locally** option is off by default. When enabled it tries Windows text recognition once on the center of the foreground SC2 loading screen. Only a unique title from the list is accepted. The image stays in memory and is never saved or uploaded. Manual choices take priority.

During practice, **Ctrl+Alt+Shift+C** shows the recorded reference counts where available, a goal and up to three upcoming cues. This panel ignores mouse input. Its counts describe the selected example, not your actual army. Change the shortcut in **Settings → Overlay & shortcuts**.

### Check the menu signal

Enable **Settings → App & updates → Check SC2 menu signals for one match** and apply. Leave manual practice off. During a match open Options for a few seconds, then return to the game. Leave Companion running for ten seconds after the score screen. Use **Open data folder** to inspect `menu-check.json`. It records the screen identifiers SC2 reports, game time and sampling gaps, then the available result, race, player type and field names at the end. It excludes player names, screenshots and raw responses. The check stops automatically and runs even when practice is disarmed. Enabling it again replaces that report.

Screen changes and a stopped clock are separate signals. If opening Options leaves the list unchanged, the report alone cannot establish that the menu opened.

## Offline icons and personal PNGs

Every Windows ZIP includes original 512×512 PNGs in the `icons` folder next to the executable. The app can also draw them from its built-in designs if a file is missing. It never needs a connection or a StarCraft II installation to load icons.

### Use one Terran screenshot

1. In SC2, open **Hotkeys → Terran**. Select **Engineering Bay**, the first structure in the second row, to show its upgrades. Move the pointer away from the icons and capture the full game window.
2. In Companion, open **Settings → Icons**. Press **Ctrl+V** to paste the screenshot or choose a PNG or JPEG with **Choose image…**.
3. Check the preview and click **Apply**. Hover over any icon to see its name and source. **Cancel** discards the preview.

The two grids provide 17 units and 17 structures. The Hellbat shares the Hellion icon. When the Engineering Bay panel is recognized, the preview also shows Infantry Weapons 1, Infantry Armor 1, Hi-Sec Auto Tracking and Neosteel Armor. Higher levels and research from other buildings keep their built-in labels. If the panel is missing, you can still use the 34 grid icons.

Companion saves only the cropped PNGs in a new `Terran-icons-…` folder under **Settings → App & updates → Open data folder**. Your original screenshot and previous packs stay untouched. Nothing is uploaded. If the grid is unrecognized, check that the full Terran menu is visible without other windows or tooltips covering it.

### Use a PNG folder

Select **Settings → Icons → Browse…**, choose your folder and click **Apply**. The app uses your files first and fills gaps with its own artwork. A dedicated `hellbat.png` takes priority over `hellion.png`. Clear the folder field and click **Apply** to use only the bundled artwork.

Keep personal files in `%LOCALAPPDATA%\SC2 Companion\icons` so they survive updates. If you set `SC2_COMPANION_HOME`, use the `icons` subfolder there instead. The app detects this folder on first launch or if your selected folder becomes unavailable. On an existing profile, you can select the folder in **Settings**. Only share artwork you have permission to distribute.

Research uses named PNGs such as `stim.png`, `Combat Shield.png` or `Infantry Weapons Level 1.png`. Missing research art gets a labeled badge. Replay imports use identifiable research commands paired with completion events. Ambiguous and queued commands stay unchecked for review. Unsupported commands are omitted.

The inline timeline also looks for `minerals.png`, `gas.png`, `mule.png`, and unit names such as `scv.png`, `marine.png`, `siegetank.png`, `hellbat.png` or `vikingfighter.png`. It draws the swap and lift symbols locally.

The reference pack uses `supplydepot.png`, `barracks.png`, `refinery.png`, `surveillancestation.png` (Orbital Command), `commandcenter.png`, `reactor.png`, `factory.png`, `techlab.png`, `starport.png` and `engineeringbay.png`. Other structure names can use spaces, underscores or hyphens, e.g. `Missile Turret.png`. Use a shared Reactor or Tech Lab icon for all parents. The reference filenames take precedence over variants. On first use, an optional ignored `icons.local` text file beside the executable or at the project root can specify the directory. Keep personal paths and graphics out of distributions.
