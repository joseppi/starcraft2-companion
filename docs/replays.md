# Replays and build orders

## Discover

Choose **Replays** for a whole match or **Openings** for one player. Both tabs remember their filters, selection and page separately. A search such as `ByuN vs Dark` looks for the two participants in either order. The **TvZ** replay filter includes games listed as ZvT. In **Openings**, choose **Terran** for the opening race and **Zerg** for the opponent to get just the Terran side. A mirror has two distinct openings.

Drag in an original `.SC2Replay` up to 16 MiB or choose **Import replay**. A game needs two opposing players on Faster and 12 distinct starting workers for each player. Both sides are skipped if either count is missing or different. **Rescan** checks local replay caches and approved tournament archives. The first scan runs in the background. Stop and resume it without saving anything to Library.

**Save replay** stores the original bytes and the comparison locally. The saved match can reopen after the source moves. **Save opening** stores only that participant's recording and available production history. Save either side, both or neither. Removing a saved match leaves the source file, saved openings and practice builds intact. If an unsaved original moves, use **Locate replay** to verify its replacement by checksum.

### Replay map

Open a whole match and choose **Replay map**. The header shows the recorded winner or **Result unavailable**. Switch back to **Overview** at the same instant to inspect production. Opening another match pauses the first one.

Use **Last 60 s** to watch the finish in 7.5 seconds at the default 8× speed. Drag the bottom timeline to pause and seek. Its bars show each player's unit losses.

The side panels show living units. The player whose main base started farther left stays on the left throughout the replay. Battle reports follow the same order. If either starting position is missing or the bases line up vertically, Companion keeps the replay's original player order.

**Battle reports** track each fight separately. Match a letter on the map to its report to see the units each side lost. The first loss starts a fight. Each nearby loss or sign of combat resets a five-second game timer. The totals cover the whole fight, even when it moves.

The replay [periodically records units that dealt or took damage](https://github.com/Blizzard/s2protocol#tracker-events). These samples can extend an active fight. They don’t give the time of each hit, add to the loss count or reopen a finished fight.

Losses normally group within 10 tiles. Once two military units have fallen in the same fight, military losses within 18 tiles of a recent military loss can join it. That includes early casualties on either flank while the fight is still active. Worker raids keep the smaller range. Reports include only enemy kills with recorded locations. A worker raid names the attacker only when the replay credits the same unit with every kill.

Map labels disappear when the fight closes. Click a report title or its map label to focus the camera without changing the replay time. The selected location stays marked until you click again or use **Fit** to see the full map.

Finished reports fade after eight real seconds at any speed. Hovering over a report or focusing the fight keeps it visible. **History** pauses playback and lists completed fights up to the current time, including isolated losses that skip the notification. Select a report to show its location on the map.

Select **Replay** on a report to watch from two seconds before the first loss until the fight closes. **Back to** returns to the previous replay time. With the report list focused, Enter toggles the camera and R replays the selected report.

The map uses recorded events offline. Bases stay visible at confirmed locations. If the exact terrain is missing, a schematic shows the recorded positions.

The map uses orders to estimate movement between recorded sightings. When updates stop, combat units stay visible at their last recorded or estimated position. A recorded death removes the unit immediately. Hover over a troop to check when it was last seen or whether its position is estimated.

The side panels count all workers. The map hides routine mining and shows workers when orders send them scouting, fighting, repairing or moving away. A count beside a base shows workers ordered to repair it whose individual positions are still unknown. A direct order to gather minerals or gas hides the worker again. For queued orders, Companion estimates when the worker switches tasks. If the replay has no usable commands, workers stay off the map.

Drag either divider to resize the players and map. Companion remembers your widths. Double-click a divider or focus it and press Home to restore automatic sizing. Scroll to zoom, drag to pan and use **Fit** to reset the camera. Press Escape to leave fullscreen.

### Drawing during a review

Select **Draw** on the replay map. Drag to draw a line or click to place a dot. The arrow beside **Draw** offers yellow, white and violet. Turn **Draw** off to pan. **Undo** or **Ctrl+Z** removes the last mark. **Clear** removes them all.

Marks stay on the terrain as you play, seek, zoom or switch to **Overview** and back. They disappear when you change recordings. You can also click a map image in Play or a browsing preview to draw on an enlarged map. **Done** or **Esc** closes it and discards the marks. Companion never saves or sends your drawings.

### Practice catalog

**Practice catalog** opens the earlier Terran training view. Existing personal builds and edits remain available in **Library → Practice builds**. Paired replay verification and the reviewed examples determine which recordings are eligible. The bundled search index alone cannot establish both players' starts. The Getting Started shortcut uses the reviewed One-Base Tank Drop. **Add and select build** changes the practice selection and keeps the existing default.

The catalog draws from the [organizer pack index](https://lotv.spawningtool.com/replaypacks/), [SC2ReSet](https://zenodo.org/records/14963356) and [SC2Rep's Hangzhou All-Star games](https://sc2rep.ru/search.php?contest=Allstar_CN_HangZhou). It includes selected Terran games from HomeStory Cups XXIV through XXIX. The app checks each download against its approved digest, then matches Terran players by tournament, region and account ID in Faster human 1v1 games. Downloads and indexes stay in the local `discover` folder next to the library. Rebuilding an index reuses intact downloads. Canceling keeps the previous catalog. No personal replays are uploaded.

**Hide patch conflicts · 5.0.17** screens eligible practice recordings. Uncheck the filter to see other historical timings with a patch warning. The 12-worker requirement still applies. The filter leaves saved builds and replay timestamps unchanged.

- [Legacy of the Void](https://news.blizzard.com/en-us/article/18483059/starcraft-ii-legacy-of-the-void-beta-release-patch-notes) raised starting workers from six to twelve in 2015. The [balance timeline](https://github.com/stared/sc2-balance-timeline) shows further changes to production, tech and resources. The tournament selection starts in late 2023, after [5.0.11](https://news.blizzard.com/en-us/article/23893118/starcraft-ii-5-0-11-patch-notes) changed Raven production time and gas costs for Ravens and Liberators.
- [5.0.12](https://news.blizzard.com/en-us/article/24009150/starcraft-ii-5-0-12-patch-notes) allowed cheaper Cyclones without a Tech Lab. [5.0.14](https://news.blizzard.com/en-us/article/24162754/starcraft-ii-5-0-14-patch-notes) reverted that change. The filter checks affected openings for Cyclones, [Armory and infantry upgrade costs](https://news.blizzard.com/en-us/article/24078322/starcraft-ii-5-0-13-patch-notes), Sensor Towers, [Viking costs and Ghost supply](https://news.blizzard.com/en-us/article/24225313/starcraft-ii-5-0-15-patch-notes).
- [5.0.16](https://news.blizzard.com/en-us/article/24259080/starcraft-ii-5-0-16-patch-notes) introduced eight-worker starts. [5.0.17](https://news.blizzard.com/en-us/article/24309308/starcraft-ii-5-0-17-patch-notes) restored twelve, 400-mineral Command Centers and 15 starting supply. Discover checks actual initial SCV births and accepts versions 5.0.12–15 and 5.0.17 for further screening.

This is a fixed patch comparison. It checks observed unit births and enabled cues before the cutoff. Queued units that finish later, map geometry, scouting, combat and research timings can still affect execution.

Drag the vertical divider beside **Library** or **Tournaments** to resize the list. Each tab remembers its own width. Double-click the divider to restore automatic sizing. With the divider focused, use Left or Right to resize and Home to reset.

Library keeps your saved name above the unit target. Discover adds the tournament player to the same target. Both tabs use the same units for the title and icons. An arrow marks a later goal, so **Raven + 2 Tanks → 21 Marines** means the Marines are a follow-up. Cards show up to three unit types, or four for a reviewed group when space permits. Hover for the full target and unit list. A teal dot replaces **Auto** when space is tight.

Reviewed groups take precedence over total production. If 12 Marines joined a push while 13 were alive, the card says 12 and **Units alive** shows 13. Only reviewed follow-ups within the practice cutoff count. For automatic checkpoints, the card counts living units at that exact frame. Supporting groups qualify at 3 Hellions, 2 Cyclones, 1 Tank, 6 Marines, 2 Marauders or 3 Reapers. The card skips workers and lone scouts, and keeps mine drops and proxies focused on their target. A unit that finished later or died earlier does not count. A saved plan without a recording uses the active production queues for icons only.

The game file supplies the unit counts and timings. Strategy labels are estimates. Blue markers show observed production and, where available, the first recorded enemy kill near the opposing base by an army unit other than a Reaper. The kill can occur after first contact. The title may include supporting units alive at the checkpoint, including defenders. Gold targets require separate review.

The default filter hides games with an enemy kill of an SCV anywhere or another loss near the starting base through 5:00 or the unit checkpoint, whichever comes later. Pressure without losses can still affect execution. The comparison shows the checkpoint time relative to the median of at least three other unflagged games with matching version, matchup, strategy, unit checkpoint and sequence of Command Centers, Barracks, Factories and Starports. A negative value means earlier. The comparison does not account for every spending choice.

## Watch a game from its card

In Library and Discover, choose a provider beside **Watch VOD** or use a link on the ticket. On narrow windows, hover over a provider icon for its name. The map and opponent remain searchable.

Click the chain to open that series on SC2Links. A video icon jumps to the recorded start of the map. A small arrow means several broadcasts are available on that platform. Pick the channel and start time from the menu. Clicking a link keeps the current opening selected. Use **VOD** in Discover to limit results to games with timed videos.

Links follow the replay file across both views. Cards omit generic searches and tournament pages. Use **••• → Add video link** or **Edit video link** to save a personal YouTube, Twitch or Bilibili recording or correct an existing time. Include the start time in the link or enter it in the editor. Use **0:00** for the start of a video or Bilibili part.

## Inspect a map

Hover over a card for 650 ms, away from the links. The preview shows the map from the replay. Mint rings mark possible starts, orange diamonds mark watchtowers, blue and green dots mark minerals and gas, and gold dots mark rich resources. **Air distance** measures a straight line in tiles between starts. Multiple spawn pairs give a range. Ground travel depends on routes and obstacles.

**1v1 Ladder** and **Off ladder** compare map names with the [published nine-map pool](https://news.blizzard.com/en-us/article/24259080/starcraft-ii-5-0-16-patch-notes) used in 5.0.17. This is a versioned list. **Small**, **Medium** and **Large** compare playable area against the same pool. The smallest three have at most 18,544 square tiles and the largest three at least 21,904.

The replay's map checksum identifies the edition. For a known ladder title without a checksum, **Ladder edition** labels the reference terrain. Map previews use the local Battle.net cache first. A missing map can be fetched from Blizzard by checksum. Cached previews work offline. If the terrain is unavailable, the card still shows the map name on hover.

## Reading the timeline

**Replays** opens on **Full game**. Each player's lane shows completed construction at its recorded start time. Nearby starts of the same production building share a cumulative count at the latest start. Expansions keep separate markers. The starting base counts as one. Hover for individual start and completion times. Race-colored ticks end at each opening marker. Red ticks show unit losses through the whole game. Drag the cursor or use the arrow keys. Choose **4 min** or **2 min** and drag the overview to move the window.

The two panels below show living units and ready facilities at the cursor. Red unit losses cover the preceding ten seconds of enemy kills. A red deficit on a destroyed facility persists until its replacement finishes. A loss leaves historical construction totals unchanged.

Select **View opening** on either side to see that player's first 7:30 or the end of a shorter match. The timeline groups nearby repeats and includes supply, technology, Queens and Overlords. Combat units appear in **Production**, which opens first. Expand bases to see worker assignments. When the game lacks reliable producer IDs the history groups completions by unit. **Build order** shows individual steps, sampled supply and known completion times. **View replay** returns to the comparison.

Opening titles use recorded events and reviewed examples. **Produced by** includes units that later died or morphed. This count cannot establish a move-out or defensive commitment. In the reviewed Game 5, ByuN's ready force and departure have different times. Dark's **Group orders** describes commands recorded for that game. The evidence button explains the label. No text generation service is used.

### Practice timeline

The main window and Review remember their size, position and maximized state separately in `windows.ini` beside the library. On large desktops the first launch uses 85% of the available width and height. Use the chevron next to **Build orders** or **Tournaments** to hide the list and the arrow on the left to bring it back. Drag the divider under the timeline down to enlarge the icons and widen the time scale. Scroll horizontally with the wheel or scrollbar. **Fit build** brings the whole opening back into view. Resize the lower panels independently. Double-click a divider to restore its original proportions. Library and Discover remember their layouts separately. The game strip keeps its configured size and speed.

Prefer original tournament files and follow the [replay selection rules](../BENCHMARKS.md#replay-selection-rules). A raw replay alone does not establish a verified attack timing.

The library shows a short army or expansion title and one strategy tag for each reviewed opening. Click **Eco**, **Standard**, **Harass**, **Pressure**, **Timing** or **Proxy** above the list. Multiple tags match any selected style. Search, matchup and favorites narrow those results. Click a tag again to clear it. Search also matches the original opening name and player. A custom rename takes precedence. Supported local 1v1 imports carry recorded counts. Automatic tags require a unit checkpoint. Changing the enabled order or timings detaches those counts.

Selecting a reviewed opening starts its preview at the main benchmark. One timeline drives both panels.

- **Units alive** counts everyone alive at the playhead, including starting workers and units at home. Click a unit to pin its recorded appearances, then use **Alt+Left / Right** to step between them. Click again or press **Esc** to clear the pin.
- **Production history** keeps one row for each Barracks, Factory and Starport. The building stays on the left with its current add-on. Gray means planned, translucent color means under construction and full color means ready. Hover the building to highlight its timeline icon. Click the building to jump to its start or click a unit to jump to its completion.
- **Expand bases** opens the worker history for each Command Center. Counts exclude starting workers. Orbitals stay attached to the original base. The third base start can be shown even beyond the practice cutoff.
- **Red** marks a death until the next completion of the same unit type. The live total falls immediately. Completed icons stay in the producer row, with the lost unit marked when the recording identifies it. Scrubbing back before the loss clears the tint.

Companion only shows verified production. Some older replays lack producer IDs. A partial history can still show the buildings and live totals. For older tournament entries Companion can recover the history from a matching file in the local cache. If unavailable, the build order remains visible.

Purple **CC 2**, **CC 3** and later badges mark Command Center construction starts. Click a badge or the purple tick below the slider to jump to that start. A separate **Third CC online** benchmark marks completion. The initial base counts as CC 1. Upgrades and relocations keep their original base number.

The four archived sheets use blue unit badges for cumulative listed orders. The counts exclude starting workers and unlisted production. A dash means the quantity was unspecified. The sheets cannot establish completions or losses. Sources include [Clem](https://lotv.spawningtool.com/build/200562/), [3 Rax](https://lotv.spawningtool.com/build/98497/), [Proxy Marauder](https://lotv.spawningtool.com/build/124192/) and [Turtle Mech](https://lotv.spawningtool.com/build/47250/).

Click any empty spot on the timeline grid or its time ruler to seek. Hold the left mouse button and drag to scrub. Clicking an icon jumps to its exact start. The scrubber below the grid controls only the preview.

Choose **[Recall](practice.md#recall-the-opening)** to practice the sequence from memory. The drill skips add-ons and Orbital Command upgrades.

In **Library** and **Discover**, click a benchmark name above the timeline to jump to its time. Gold marks a reviewed practice target. An opening can have more than one, such as early Banshee harassment followed by a ground force. Blue marks secondary milestones or a saved build-sheet start, labeled **Sheet**. Hover a name for evidence. The timeline shows benchmarks inside the opening’s practice cutoff. Click a building or upgrade to seek to its start. See [the benchmark review](../BENCHMARKS.md) for all 20 openings and instructions for inspecting another replay. The in-game overlay stays focused on practice cues.

The [ByuN vs Dark Game 5 replay](https://lotv.spawningtool.com/23543/) has a seven-minute reference track. Click the gold marker in Library to see when the whole first drop force existed. The table includes later events from the recording beyond the 4:35 practice cutoff.

| Phase | Time | Replay evidence |
| --- | --- | --- |
| Ready | 4:33.53 | Both Medivacs finish. All 16 Marines in the later attack selection have finished. |
| Move out | 4:35.94 | The same two transports receive their first order across the map after the load orders. |
| Unload | 4:51.29 | Both transports receive the unload command. |
| Attack | 5:01.38 | The same 16 Marines receive their first attack command after unloading. |

These are game-loop observations. Move out and attack record commands. Physical departure and first damage can occur later. To reproduce the extraction, run `python -m tools.drop_benchmark path/to/game5.SC2Replay` in the project environment. The extractor follows load targets, transport selections, the unload location and the infantry selected for the attack. It derives counts and times from the matching unit IDs.

Army and active MULE counts reflect recorded births and losses. SCVs are grouped by their producing Command Center, including 12 starting SCVs at the main. The split does not track transfers. The Depot count uses completions. Counts are from the replay and remain independent of live practice.

Unmatched openings and edited variations retain the clickable action grid. The practice cutoff and source entry stay unchanged. To regenerate the offline count tracks from the verified replay files, run `python -m tools.export_counts path/to/replays`. The exporter matches the reviewed replay digest and player, retaining up to eight minutes per game. The existing ByuN track remains separate.

## Import and review

Select **Review / Edit** to change a timed opening. Double-click an action or select it and choose **Edit**. You can change the start time, supply, building or research, and the parent of an add-on. **Add action** starts at the preview clock. **Remove** deletes the selected row from the draft. Uncheck a row to keep it for later. The preview sorts rows by time and checks icon spacing before you save.

**Save copy** creates an independent variant and leaves the original intact. **Save** updates the selected opening, including its live overlay if active. **Save & use as default** also puts the build first in **Game Plan → All maps → Default**. **Cancel** discards the draft. The timeline shows construction, research and planned moves.

New tickets come from replay files. Previously saved build sheets and personal variations remain editable in **Practice builds**. The desktop and local API no longer import pasted orders or build-sheet links as new content.

On a saved Terran opening, **Review / Edit** opens the matching practice build or asks you to review a new one. **Use for the matchup** places the chosen build first under **All maps** for that matchup. The remaining choices keep their order. Default, map-specific overrides and any running session stay intact. Other races remain available for study and supported Play sessions.

Check the cutoff and tick the desired starts. When reviewing multiple players, each player keeps their own draft until you save or cancel. The matching ByuN Game 5 replay defaults to 4:35. Replays without a reviewed profile start with a five-minute cutoff. Cutoff is exclusive. Disabled and later rows stay available in **Review**. Yellow rows have warnings. Unconfirmed starts and canceled construction are excluded by default. A missing add-on parent prevents inclusion. If distinct starts cannot fit in three rows, exclude a cue or increase scroll speed. No times are shifted. Saving from a study ticket keeps the current practice selection. Duplicate reviews offer replacement or a separate copy.
