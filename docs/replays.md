# Replays and build orders

## Discover

Choose **Replays** for a whole match or **Openings** for one player. Both tabs remember their filters, selection and page separately. A search such as `ByuN vs Dark` looks for the two participants in either order. The **TvZ** replay filter includes games listed as ZvT. In **Openings**, choose **Terran** for the opening race and **Zerg** for the opponent to get just the Terran side. A mirror has two distinct player records. A 0:00 recording stays in Replays and provides no opening suggestions. **Openings** hides home defenses by default. Turn on **Include defenses** to show them. You can still inspect either participant from a replay and return to an explicitly saved defense in Library.

**Any strategy** filters by the badge on the opening. Use **Any opener** independently to find a Drop, Harass, Poke or Scout before the main order. **No opener** finds recorded engagements without a distinct earlier action. A replay without a usable army order has too little evidence for that filter.

Drag in an original `.SC2Replay` up to 16 MiB or choose **Import replay**. A game needs two opposing players on Faster and 12 distinct starting workers for each player. Both sides are skipped if either count is missing or different. **Rescan** checks local replay caches and approved tournament archives. The first scan runs in the background. Stop and resume it without saving anything to Library.

When you open or locate a replay in Discover, Library or Play, Companion checks the StarCraft II accounts under your Windows Documents folder. It opens the folder with your most recent match against a human, based on the game time recorded by SC2. If you also saved a copy of that match, the picker prefers the **Multiplayer** folder.

The account must have played against a human on another team. Spectating and playing alongside humans against the AI don't count. Team games help locate the folder. Imports still require a 1v1.

The search reads match details locally and skips chat and gameplay events. Only the game you select is imported. If no qualifying match is found, the picker starts in the shared or account folder with the most recently modified `.SC2Replay`. With no files, it uses its usual location. On a slow search, choose **Browse now** to open the picker early.

**Save replay** stores the original bytes and the comparison locally. The saved match can reopen after the source moves. **Save opening** stores only that participant's recording and available production history. Save either side, both or neither. Removing a saved match leaves the source file, saved openings and practice builds intact. If an unsaved original moves, use **Locate replay** to verify its replacement by checksum.

### Watch in SC2

Close SC2, then choose **Watch in SC2** beside **View replay** or in the match header. The offline client starts at 0:00 with both players visible. Companion keeps your timeline position. Use **Stop replay** or close SC2 to finish.

Playback requires the [matching game version and map](https://github.com/Blizzard/s2client-proto/blob/master/docs/protocol.md#game-versions). Companion checks the original replay and local game data. If the replay was recorded on another StarCraft II build that isn't installed locally, **Watch in SC2** asks before downloading the matching client and game data via Battle.net (~110 MB per client binary) and verifies Blizzard's signature before launching. Downloaded older clients can be inspected and removed under **Settings → App & updates**. Use **Locate map** if the map is missing. Replays with an unknown version remain viewable in Companion.

### Replay map

Open a whole match and choose **Replay map**. The header shows the recorded winner or **Result unavailable**. Switch back to **Overview** at the same instant to inspect production. Opening another match pauses the first one.

The map starts at **1×** for bot matches with recorded army positions and **8×** for other replays. Once you choose a speed, the viewer keeps it when you switch matches. **Last 60 s** plays the finish at that speed. Drag the bottom timeline to pause and seek. Its bars show each player's unit losses. Gold ticks along the outer edges mark upgrades. Hover to see the player, upgrade and timing, or click a tick to jump to completion.

The side panels show living units. The player whose main base started farther left stays on the left throughout the replay. Battle reports follow the same order. If either starting position is missing or the bases line up vertically, Companion keeps the replay's original player order.

**Battle reports** track each fight separately. Match a letter on the map to its report to see the units each side lost. The first loss starts a fight. Each loss or combat sample assigned to that fight resets a 12-second game timer. Reports count losses from the start of the fight up to the current replay time. The Overview shows losses from the last 10 game seconds.

The replay [periodically records units that dealt or took damage](https://github.com/Blizzard/s2protocol#tracker-events). These samples can extend an active fight. They don’t give the time of each hit, add to the loss count or reopen a finished fight.

Losses normally group within 10 tiles. Once two military units have fallen in the same fight, military losses within 22 tiles of a recent military loss can join it. That includes early casualties on either flank while the fight is still active. Worker losses keep the smaller range.

Near a base, the closest active base within 16 tiles can link attacks on opposite sides of it. Fights tied to different bases stay separate. If a base lifts off, new losses there can fall into a different fight even when the same attacker made both kills. Reports include only enemy kills with recorded locations. A worker raid names the attacker only when the replay credits the same unit with every kill.

Map labels disappear when the fight closes. Click a report title or its map label to focus the camera without changing the replay time. The selected location stays marked until you click again or use **Fit** to see the full map.

Finished reports fade after eight real seconds at any speed. Hovering over a report or focusing the fight keeps it visible. **History** pauses playback and lists completed fights up to the current time, including isolated losses that skip the notification. Select a report to show its location on the map.

Select **Replay** on a report to watch from two seconds before the first loss until the fight closes. **Back to** returns to the previous replay time. With the report list focused, Enter toggles the camera and R replays the selected report.

The map uses the original replay offline. Building icons stay visible even when the whole map fits on screen. A dashed border means construction is in progress. Lifted buildings and uprooted crawlers disappear until a new site can be identified. If the exact terrain is missing, a schematic shows the recorded positions.

In Practice history, a Terran building reappears when the replay confirms it landed and a recorded order or attached add-on identifies the site. The icon stays hidden during flight. If the site is unclear, the map waits for a recorded position.

**Watch Bots** saves each side's army positions about once a second in local **Practice history**. Each sample records the player, unit ID, game time and coordinates. The original `.SC2Replay` stays unchanged. **Bot positions · interpolated** means each sampled unit has its own icon, even when zoomed out. Movement between nearby samples is estimated. The map uses your [icon preferences](practice.md#offline-icons-and-personal-pngs), including personal artwork and available game icons.

Companion keeps up to 200,000 positions per side. If sampling stops early, the map can fall back to replay data about a second after a unit's last sample. The unit may reappear at an older sighting or even where it spawned.

If samples are missing, invalid or belong to another match, the map uses the replay's sightings and orders. Nearby troops can share an icon with a count. When updates stop, combat units stay visible at their last recorded or estimated position. A recorded death removes the unit immediately. Zoom in for more detail or hover over an individual troop to check when it was last seen or whether its position is estimated.

The side panels count all workers. The map hides routine mining and shows workers when orders send them scouting, fighting, repairing or moving away. A count beside a base shows workers ordered to repair it whose individual positions are still unknown. A direct order to gather minerals or gas hides the worker again. For queued orders, Companion estimates when the worker switches tasks. If the replay has no usable commands, workers stay off the map.

Drag either divider to resize the players and map. Companion remembers your widths. Double-click a divider or focus it and press Home to restore automatic sizing. Scroll to zoom, drag to pan and use **Fit** to reset the camera. Press Escape to leave fullscreen.

### Reviewing bot trials

In **Library → Practice history**, a reviewed game shows **Bots**, the map, a trial ID and any recorded variant. Each side lists its race, strategy and registered opening. The player name identifies the source of the opening. The result and timeline belong to the bot game. Search by map and trial ID, variant, opening or the two source names in either order.

Select a time above **Overview** or **Replay map** to pause both views at that frame. A game can have up to five checkpoints for its opening, economy, wall, army formation, first contact, follow-up or outcome. The note gives the precise time and explains what to look for. Switch views to compare production and positioning at the same instant.

Companion reads optional local reviews from `practice/bot-matches/reviews/<replay SHA-256>.json` in the profile. A version 1 review must match the archived replay digest, map, duration, player IDs and races. Only supplied labels and checkpoints appear. Missing or invalid reviews leave the original game available. Reviews do not change the replay or add library entries.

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

**Replays** opens on **Full game**. Each player's lane shows buildings and research throughout the match.

- Gold borders mark **completed upgrades** such as Stimpack and Blink. Weapons, armor and shields get a separate icon for each level, with a gold **+1**, **+2** or **+3**. Gold ticks in the overview show when each upgrade became available.
- Buildings appear at their construction start if they finished. Nearby starts of the same production building share a white cumulative count at the latest start. Expansions keep separate markers. The starting base counts as one.
- Race-colored ticks end at each opening marker. Red ticks show unit losses through the whole game.

Hover an icon for exact times. For verified opening research, the tooltip shows both the order and completion. Click to jump to the upgrade completion or building start. Drag the cursor or use the arrow keys. Choose **4 min** or **2 min** and drag the overview to move the window.

The two panels below show living units and ready facilities at the cursor. Red unit losses cover the preceding ten seconds of enemy kills. A red deficit on a destroyed facility persists until its replacement finishes. A loss leaves historical construction totals unchanged.

Select **View opening** on either side to see that player's first 7:30 or the end of a shorter match. The timeline groups nearby repeats and includes supply, technology, Queens and Overlords. Combat units appear in **Production**, which opens first. Expand bases to see worker assignments. When the game lacks reliable producer IDs the history groups completions by unit. **Build order** shows individual steps, sampled supply and known completion times. **View replay** returns to the comparison.

#### Reading an opening card

The large icons show the completed units selected together for **one recorded order**. The clock above them shows when that player issued it, in minutes and whole seconds. The selected count, completed bases and workers refer to that moment. The inventory under **Units alive** may also include reserves, other squads and workers elsewhere.

Discover, Library, Game Plan and Play use the same replay evidence. Open the information panel for the first order, unfinished units, readiness, the chosen order and losses, with precise times when available. If the engagement comes after 7:30, select the order time to jump to it in the full replay. Practice duration and coaching targets stay separate.

For example, in the Game 5 reference, ByuN's earlier two-Medivac drop appears under **Opener**. His main order at 6:14 selected 28 Marines and two Medivacs. Dark's ticket uses Dark's own order.

#### Reading the strategy badge

The title describes the build. The badge estimates the player's plan. The smaller **Opener** icons show a separate trip before the army order. For example, an early third Command Center followed by a Marine drop can be **Macro**. A push after Stim and Combat Shield on two bases can be **Timing**.

| Badge | Evidence |
| --- | --- |
| **Macro** | The player prioritized expansion. Evidence includes a third Command Center before the first Starport or early expansion with a growing or substantial workforce for the matchup. A player can still pressure with a drop. |
| **Standard** | The player balanced the economy and army. Examples include Terran adding a third after 1-1-1 while training SCVs and troops, or an established economy funding a fourth base and a mixed army as worker production slows. |
| **Timing** | A recent upgrade benefits a substantial part of the selected force. A delayed third Command Center can support a two-base Terran timing. An early Zerg attack can qualify when the player pauses Drone production to build an army and resumes before contact. |
| **Pressure** | A forward force engages or draws a response without stronger evidence for another plan. |
| **All-in** | A committed attack with a sustained worker cut, or repeated army production on a limited economy while workers and expansion are on hold. The player can finish saturating two bases as the army departs. A full two minutes without another worker or expansion can confirm the pause even after a burst of worker production. Failed attacks can qualify, and a high kill count alone is insufficient. |
| **Unclear** | The evidence cannot distinguish the intended plan. This includes production estimates without a qualifying order. |

The [strategy rules](../companion/browsing/intent.py) compare expansion starts and workforce size within each matchup. They use the third Command Center or Nexus and the fourth economic Hatchery. A Hatchery added at an existing mineral line does not count as another mining base. If the first expansion attempt failed, a later large workforce and enough established mining bases can still support Macro. The clock on the ticket still comes from the chosen order.

For Terran, the order of investments helps distinguish **Macro** from **Standard**. The information panel counts Barracks, Factories and Starports started before the third Command Center. Only production buildings that finished count. A third before the first Starport with one Barracks and at most one Factory points to **Macro**. A third after one of each with continued SCV and army production can indicate **Standard**. If the player opens Macro and later balances expansion and army production, the badge retains the opening plan and the panel describes the follow-up.

For Zerg, a third Hatchery can supply larvae for an attack. The detector follows gaps in Drone completions around orders in the first seven minutes and counts how much army the player produces during each gap. Resuming Drones before the first local loss supports a committed **Timing**. Sustained reinforcements on a limited workforce with no new Drones through the fight support **All-in**. A short gap by itself cannot establish either plan. Reinforcements help explain the badge and never increase the selected count on a ticket.

A large worker pull can show a commitment even if some workers are still being trained. The order must include at least eight workers and a quarter of the workforce, most of the fighting army must join, and the tracker must show heavy army investment and contact. A small repair escort or workers fighting at home do not qualify. If the match ends during the first exchange, the rules check the worker pause, production and army investment before the attack. They never assume the player would have continued making troops after the recording ended.

Open the information panel to check the expansion starts, relevant upgrade, worker production, production buildings and army completions around that order. Where the tracker supplies enough samples, the army share compares changes in the mineral value of completed assets, including losses on both sides of the calculation. It excludes gas and unfinished production. The loss section separates enemy workers killed by the selected units from all enemy workers lost in the same interval. These are clues to the plan. The replay cannot establish the player's intent with certainty.

#### How the replay evidence is chosen

- Both players must have a verified 12-worker start. The [order reader](../companion/browsing/attack_orders.py) follows each player's active selection and control groups. The [engagement rules](../companion/browsing/engagements/waves.py) use direct attack orders, their targets, physical unit identities and nearby losses to find the first substantial push or defense through 12:00. An additional minute of events can confirm the outcome.
- Among orders in the same push, the largest group ready before local contact wins. A fully ready order breaks a tie, then the earlier order wins. Reinforcements from separate commands are never added together. A defender caught by surprise can have a first response after a worker loss.
- **Pressure** can include drawing a response or denying a targeted expansion with few losses. The evidence panel also shows nearby expansion cancellations. Proximity alone cannot establish what caused a cancellation.
- **Attack**, **Defense** and **Contest** use the fight's location relative to the players' established bases. The rules weigh military losses against elapsed time and look for the player's own participation. A force can win a decisive fight without taking casualties. If both armies disengage after a smaller exchange, it can still outrank a raid when no stronger engagement qualifies. A raid can remain **Harass** when it defines the opening.
- When the game ends during a fight and the only earlier action was a smaller raid, a verified army order before the final fight can supply the benchmark. The selected army must be involved in substantial losses. A defense can also qualify when the selected troops fight at home as at least a quarter of the workforce is lost. An established earlier push keeps its place.
- The details separate the observed encounter from the likely strategy. They show the last worker completion, the player's recent mineral collection and active Terran MULEs when available. A Zerg hatchery count alone cannot show whether the player stopped making Drones.
- **Reactive all-in** marks a counterattack after a costly fight at home. The replay shows a sharp income drop, worker losses and enemy combat deaths at home, followed by a worker cut and a major army commitment. The detector checks around the last worker completion so it can find a raid more than a minute before departure. A burst at one mineral line can include simultaneous losses at another. Continued worker production argues against a switch, as does a worker cut well before the damage. An earlier forward order with the same workers also counts, even if the player moved them separately. If an earlier order already sent the army forward, only a new large worker pull can establish the switch. The details can flag a possible upgrade timing when the army left after the raid. The paired replay and any deliberate save keep the order and its evidence. This response stays out of opening suggestions even with **Include defenses** enabled.
- **Interrupted** is reserved for an emergency defense against an all-in with severe worker losses and an income collapse. That side stays in the paired replay and any deliberate save. It drops out of ordinary opening suggestions. An established defense is available with **Include defenses** in Discover and Play. Its opening shows the count **defending** beside the order time. Saved openings stay available in Library.
- **Opener** is optional. The [opener rules](../companion/browsing/engagements/openers.py) look for a distinct, smaller raid, poke, drop or sustained scouting trip by combat units. Routine vision from a lone Overlord, Overseer or Observer leaves this area blank. Selected support units still appear with an army.
- A drop needs an unload and evidence connecting the same transports and passengers. The group must fit the transports using [Legacy of the Void cargo sizes](https://liquipedia.net/starcraft2/Unit_Statistics_%28Legacy_of_the_Void%29). Nearby unit sightings, combat or a matching passenger order help confirm the trip. The evidence panel names the link. Shared selection alone cannot establish who occupied each seat.
- A split drop can share one **Opener** slot. The player must have directed one group too large for a single transport into two nearby transports in quick succession. Combat at two distinct unload locations must account for every passenger exactly once before the main push. The small icons count the whole group. The opening timeline shows both unload times together when space permits. The panel shows each load order, unload and inferred passenger group separately. Independent trips stay separate.

#### When no order qualifies

Some replays lack a clear engagement or usable commands. The card then uses the first available fallback.

1. **Ready** shows the reviewed group at its first benchmark, even when it finishes after five minutes. Later waves stay on the timeline.
2. **Est. ready** (or **Est.** on compact cards) shows when a recognizable group was complete. Replay estimates account for losses and morphs. Prepared openings without a replay use completion times alone. These groups may include defenders.
3. **Produced by 5:00** counts completed units, including those later lost or morphed. Shorter recordings use their end time. A manual build without recorded production keeps its practice cutoff.

These fallback times describe readiness or production. They cannot establish when a player launched an attack.

#### How the cards estimate readiness

The first pass looks for an opening group through 6:00, allowing Mutalisks through 6:30. If it finds no match, all three races get a second pass through 7:30 or the end of the replay, whichever comes first. A late transition cannot displace an existing estimate. This extra time applies only to the card and leaves the practice goals and duration unchanged.

- **Zerg** first looks for three Mutalisks, then three Roaches and Ravagers combined, then six Zerglings and Banelings combined for an aggressive opening. Each minimum starts a search for the first wave. Standard and Eco openings can also qualify with three Hydralisks, four Queens and six Zerglings, three Queens and twelve Zerglings, or six Queens alone. These defensive groups keep their first qualifying time. Queens can be spread across bases.
- **Protoss** looks for an Oracle, two Dark Templar, three Stalkers with Blink, or an Immortal. A Blink completion after 6:00 leaves earlier Gateway groups eligible. Blink itself requires three Stalkers alive at or after research completion. The cards also recognize two Phoenixes, a Void Ray, a Warp Prism with at least two Gateway fighters, or the first Archon, Disruptor, Colossus, Tempest or Carrier.
- **Gateway groups** count Stalkers, Adepts and Zealots. Pressure, Timing and Proxy can qualify with two fighters. Standard and Eco need four fighters, three with a Sentry or two with an Observer. Support units must be alive alongside the fighters.
- **Terran** keeps the existing air, drop, proxy and ground group priorities. The extended search applies only when none qualify in the first pass.

#### Reading an estimated Zerg wave

After the minimum group forms, the card follows that unit family for up to another minute, within the opening's 7:30 limit. A gap of more than 20 seconds between completions ends the wave. Two losses in the family within eight seconds also end it, just before the first loss. One isolated loss reduces the living count without ending the search.

The card favors the largest group alive together. A morph removes its parent immediately and adds the new unit only when complete. At an equal headcount, the group with more completed Ravagers or Banelings wins. Otherwise the earliest completion wins.

An attack order can distinguish the main group from a few later reinforcements. The estimate favors the largest group selected together if it includes every living member of that family at the time, reaches at least 75% of the wave's peak and includes at least as many completed morphs as the peak group. The evidence text gives the order time. The ticket time still marks the last unit's completion. An attack order can also be defensive or cancelled.

Discover rechecks older tickets for expansion, upgrade and production evidence during the next local scan. Existing rows update as replays finish. A stopped scan can resume. Library can also read a saved original or a verified local source to upgrade an older opening. If the original is unavailable, the saved timeline can still supply production and losses. The upgrade preserves saved names, favorites, build steps, timelines and replay files.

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

**Save copy** creates an independent variant and leaves the original intact. **Save** updates the selected opening, including its live overlay if active. **Save & use as default** also puts the build first in **Game Plan → Multiplayer → Default**. **Cancel** discards the draft. The timeline shows construction, research and planned moves.

New tickets come from replay files. Previously saved build sheets and personal variations remain editable in **Practice builds**. The desktop and local API no longer import pasted orders or build-sheet links as new content.

On a saved Terran opening, **Review / Edit** opens the matching practice build or asks you to review a new one. For all three races, the matchup button places the chosen opening first under **Game Plan → Multiplayer** for that matchup. The remaining choices keep their order. Default, Strategy assignments and the current match stay intact. Saved openings with usable construction timings also appear in Game Plan’s Library when you choose the corresponding race.

Check the cutoff and tick the desired starts. When reviewing multiple players, each player keeps their own draft until you save or cancel. The matching ByuN Game 5 replay defaults to 4:35. Replays without a reviewed profile start with a five-minute cutoff. Cutoff is exclusive. Disabled and later rows stay available in **Review**. Yellow rows have warnings. Unconfirmed starts and canceled construction are excluded by default. A missing add-on parent prevents inclusion. If distinct starts cannot fit in three rows, exclude a cue or increase scroll speed. No times are shifted. Saving from a study ticket keeps the current practice selection. Duplicate reviews offer replacement or a separate copy.
