# Practice benchmark review

## Replay selection rules

Start with the original tournament file. The [event archive index](https://lotv.spawningtool.com/replaypacks/) links to organizer packs. A sheet can help locate the strategy. Keep the actual game file, event, map, game number, player slot and digest for verification.

1. Prefer a professional human 1v1 on Faster. Confirm the matchup and player slot, especially in TvT. Label a demonstration explicitly. Reject a linked replay for a different matchup.
2. Compare the expansion order, tech path, production buildings and first army with the intended opening. Confirm proxies from foundation positions. Favor a clean example through the benchmark, before worker losses or emergency defense materially change the build.
3. Derive a gold readiness target from surviving unit identities and the orders they receive. Trace a committed selection back to its last required birth. Separate harassment, follow-up, upgrade and expansion markers. A defensive force can be a readiness goal without an outbound order. Never infer a player’s intention from the title alone.
4. Calculate counts and starts from the same recording for new references. Store timings in game loops. Verify the last required unit is absent one frame earlier. Check whether the player kept troops outside the selected group. Never count an unfinished, lost or transformed unit twice.
5. Check the practice cutoff includes the target and ends before major disruption. Validate layout at the user's overlay speed. Preserve the old opening before replacement. Re-import the file to confirm its reviewed profile, army, buildings and yellow marker. Keep sheet-only starts blue and unreviewed files unmarked.

6. Check the first meaningful pressure and the third Command Center start separately. Show the earliest supported event and say whether it was an order, observed contact or kill. A kill does not timestamp first damage. Distinguish construction, completion, landing and mining. Flag expansions after disruption as situational. Omit a missing third instead of estimating it.
7. Give a clean follow-up army its own gold `PracticeTarget` with unit counts at readiness. Exclude possible counterattacks. Keep evidence for the order and which units appeared on the far side. Assign the main strategy tag and a short unit or expansion title in [the catalog](companion/planning/catalog.py). Tags describe the reviewed opening, not every tactic in the game.

## Reviewed openings

The reference set below covers 20 openings. A fresh installation includes ByuN vs Dark,
Proxy Marauder, 3 Rax and the three recent tournament references at the top of the table.
The other references apply when the corresponding games are imported.

The first milestone in each row is the default practice goal. Cloaked Banshee and Raven Bio also have a gold ground-force goal. Contact uses the original three-unit rule for comparison. Missing contact does not imply a failed attack.

Opening cards use the primary group alone. In Game 5, ByuN's 16 Marines and two Medivacs were ready at loop 6127, before the move order at 6181. Dark's opening card uses the two groups selected at loops 6725 and 6726. All five Queens and 18 completed Zerglings were available together at loop 6657 (4:57.19). The final two Zerglings were absent at 6656. The four eggs in the selection are excluded. This records readiness without assuming an attack or adding a separate practice goal.

| Opening | Evidence | Practice markers | Original contact |
|---|---|---|---|
| [Clem vs ShoWTimE · Mine drop](https://drive.google.com/file/d/1Jg4EenHZ_6TvUJzICx2fkTLFR3oVRgui/view) | HomeStory Cup XXVIII 2026 · 10000 Feet | 3:58.84 3 Mines + Medivac / 4:02.81 Move out / 4:27.46 Unload order / 4:31.79 First Mine kill | 4:38.57 |
| [HeroMarine vs Serral · 3 CC](https://drive.google.com/file/d/11m8t1M8Q0i3MBRQqVYJLODS_awCMXF5F/view) | HomeStory Cup XXVIII 2026 · 10000 Feet | 4:26.29 6 Hellions + Banshee / 3:48.13 Third CC online / 4:19.55 6 Hellions / 5:14.51 Cloak | 4:27.86 |
| [Maru vs Cure · Raven](https://drive.google.com/file/d/1UhMpPlTQDB78j_afLoCTATkFDWjq7SoQ/view) | Esports World Cup 2025 · Tokamak | 4:35.76 Tank + Cyclone + Raven / 4:50.85 Third CC online | 7:30 |
| [ByuN · 2-1-1 vs Dark](https://lotv.spawningtool.com/23543/) | Replay | 4:33.53 16 Marines + 2 Medivacs | 5:00 |
| [Kas - 1-1-1 > 3CC > 2-1-1](https://lotv.spawningtool.com/69146/) | Replay | 4:25.67 4 Hellions + Banshee / 4:38.17 Third CC online / 4:29.42 Hellion pressure | 8:05.80 |
| [TvP Triple Prong - TY (Maxilicious)](https://lotv.spawningtool.com/58218/) | AI demo | 5:17.19 Three forces ready / 6:04.82 Air and mine contact | — |
| [HeroMarine - 3CC Banshee](https://lotv.spawningtool.com/90060/) | Replay | 4:24.24 First Banshee / 5:17.77 Cloak + 2 Banshees / 5:55.58 Banshee · Queen kill | 6:57.86 |
| [Clem vs Elazer · Hellion Liberator](https://drive.google.com/file/d/1-BN8dlH6qlEC1KP5X67hlWgfSYjN8K0P/view) | ESL Summer 2023 Europe · Ancient Cistern G2 | 4:24.38 6 Hellions + Liberator / 3:54.64 4 Hellions ready / 5:13.44 Liberator contact / 4:16.12 Hellion contact | 4:17.14 |
| [BC into Battle Mech](https://lotv.spawningtool.com/44901/) | AI demo | 5:13.62 Battlecruiser ready / 5:50.36 Third CC online / 5:23.62 BC · Queen kill | — |
| [Six Hellbat Timing](https://lotv.spawningtool.com/64462/) | Replay | 4:24.55 6 Hellbats ready / 4:05.36 6 Hellions ready / 3:43.35 Hellion pressure / 4:56.34 Third CC starts | 4:27.86 |
| [Nicoract vs GunGFuBanDa · 3 Rax](https://drive.google.com/file/d/1JBtd3jR1xke7PvWk1b-RdjgyImBUFMXe/view) | ESL Winter 2023 Europe · Oceanborn G1 | 4:57.50 12 Marines + 6 Marauders / 7:27.23 Third CC after fighting / 5:12.14 Stim, +1 and Shield / 5:33.04 Marauder contact | 5:32.14 |
| [HeroMarine - Raven Bio](https://lotv.spawningtool.com/90081/) | Replay | 5:07.50 Raven + 2 Tanks / 6:27.05 Attack order / 5:36.52 21 Marines + 2 Tanks | 13:50.18 |
| [Vindicta vs Astrea · Widow Mine Drop into 3 CC](https://drive.google.com/file/d/1-BN8dlH6qlEC1KP5X67hlWgfSYjN8K0P/view) | ESL Summer 2023 Americas · Gresvan G3 | 4:15.85 2 Widow Mines + 1 Medivac / 4:38.88 Third CC starts / 5:27.32 First unload order / 5:50.31 Third CC online / 5:52.81 First Mine kill | 5:53.57 |
| [Pokebunny - Tank Push](https://lotv.spawningtool.com/20927/) | Replay | 4:24.29 10 Marines + Tank + Medivac / 4:58.12 Tank · first Probe kill | 5:10.71 |
| [ByuN vs trigger · Proxy Marauder](https://drive.google.com/file/d/17_gw4BvZIHei_Ok0n0J-2fjM_mkvofBZ/view) | ESL Spring 2024 Finals · Oceanborn G4 | 2:43.44 3 Marines + 2 Marauders / 3:06.12 Marauder contact | 3:02.14 |
| [HeroMarine - 2 Ravens](https://lotv.spawningtool.com/90423/) | Replay | 5:13.75 2 Ravens + Matrix / 5:42.10 Third CC online / 5:05.13 First pressure order | 8:55.71 |
| [PiG - Bunker Expand](https://lotv.spawningtool.com/53029/) | Replay | 5:20.36 Third CC online / 4:18.71 Medivac ready / 6:43.62 Attack order | 6:15 |
| [Dolan vs Spirit · Three-Base Turtle Mech](https://drive.google.com/file/d/1o6BWaBry8ip53TZL17GmOYfej_nrZGmj/view) | DreamHack Atlanta 2022 · Waterfall G1 | 5:23.21 3 Tanks + 2 Ravens / 6:10.45 Third CC online / 7:53.48 Attack order | 8:02.14 |
| [Cloaked Banshee](https://lotv.spawningtool.com/36658/) | Replay | 4:26.79 Banshee + Cloak / 4:39.73 Banshee · first SCV kill / 4:58.62 6 Marines + 2 Cyclones + 1 Tank / 6:21.43 Third CC starts / 7:32.86 Third CC online | 5:53.57 |
| [One-Base Tank Drop](https://lotv.spawningtool.com/59406/) | Replay | 3:33.71 4 Marines + Tank + Medivac / 4:27.14 Second drop ready / 4:22.14 First SCV kill | 4:27.86 |

## Recent starter evidence

The three new references use verified public tournament files, twelve starting workers and the [5.0.17 compatibility checks](docs/replays.md#discover). The first two were played on 5.0.15 and the third on 5.0.14. These are historical examples. Exact results depend on the map, scouting and execution. ByuN vs Dark remains a 2016 reference for the original drop timing.

- **Clem** completed the Medivac at frame 5350. The three Mines and transport were selected together at 5397. The transport received a cross-map order at 5439 and an unload order at 5991. All three Mines recorded Probe kills, at frames 6088, 6235 and 6310.
- **HeroMarine** completed the third base at 5110. Six Hellions were alive by 5814 and the Banshee completed at 5965. A Hellion had already been seen on the opposing side. The target measures production readiness.
- **Maru** completed the Raven at 6177 after the Tank at 5019 and Cyclone at 5926. The third base finished at 6515. The first SCV loss at 7344 falls after the practice cutoff. This opening uses player ID 1 and team 2.

## Tournament replacements

Four references replace sheets and one extends the previous two-Mine opening through the third base. They are different executions of the same strategies. The reviewed player, digest and evidence are in [profiles.py](companion/planning/profiles.py). Use the tournament links above to obtain original replays when available.

- **Vindicta**, player 2. ESL Summer Americas 2023, group stage round 2 against Astrea, Gresvan game 3. Both original Widow Mines (66 and 74 in the audit) received the order to enter Medivac 78 at loop 5747. The third CC started at 6247. An unload command targeted the enemy side at 7332. Both Mines burrowed at 7803 and 7816 and appeared on the enemy side. Mine 66 killed a Probe at 7903. No SCV loss at home before the six-minute cutoff. The old [two-Mine reference](https://lotv.spawningtool.com/61848/) remains supported for archived copies.
- **Clem**, player 1. Four Hellions completed by loop 5256 and received a joint order with a Reaper at 5290. Six were alive when the Liberator finished at 5922. It killed a Drone at 7021. These were separate harassment groups.
- **Nicoract**, player 2. At loop 6750 the first 18-unit attack selection included 12 Marines and 6 Marauders. Its last Marine completed at 6664. The extra Marine received separate orders. Infantry Weapons 1, Shield and Stim completed at loops 6830, 6988 and 6992. The first Marine loss followed at 7079. The 5:14 cutoff includes the upgrades.
- **ByuN**, player 2. The first Barracks was near home and the second roughly halfway to the enemy. At 3661 the second Marauder completed. Concussive Shells finished at 3669 and all five units received a joint order at 3677. The 2:48 cutoff excludes an unfinished expansion.
- **Dolan**, player 2. The third Tank and second Raven completed at 7128 and 7240. The third base was under construction. No push is implied. Two further Factories started before the third base finished at 8298. That completion is beyond the practice cutoff.

## Original inspection

The original detector required three distinct non-Reaper units on the opposing half within 25 map units of a common observation over 15 seconds. It used sparse position reports and attributable deaths. It found a group at some point in 11 of the 13 accepted recordings. That is detection coverage, not an accuracy score.

- **Solo threat.** The Battlecruiser completed at 5:13.62 and killed a Queen at 5:23.62. The group detector never fired. Count a single verified attacker and keep its completion separate from contact.
- **Split forces.** In Triple Prong, a Liberator and two Mines killed Probes in under a second at separate sites. Preserve separate locations and link them in time. The ground group received an order, but that does not prove all three forces arrived together.
- **False positives.** A Hellion killed Probes before the Widow Mine drop. A Banshee killed workers well before a larger push. Neither first kill establishes the main timing. Keep harassment, readiness, transition and contact separate. Treat repeated drops as distinct when transport or cargo identities change.
- **Defense.** In Cloaked Banshee the last two Marines completed at 6689. All six Marines, two Cyclones and one Tank had a joint attack order at 6985 before any loss at home. Both Cyclones appeared on the far side. The large outbound order at 9:14 followed fighting at home. Treat it as a possible counterattack. A probe or scout entering the base alone does not end an opening.
- **Mismatch.** The [linked Proxy Marauder game](https://lotv.spawningtool.com/58964/) is against Zerg AI. Its research and Bunker begin around 2:11 and 3:23, versus 1:58 and 2:58 in the TvP sheet. The archived sheet retains its original milestone. The current reference uses ByuN vs trigger instead. The One-Base Tank Drop sheet also reverses Factory and Orbital starts by roughly four seconds. Its drop uses the observed units, without rewriting either start.
- **Uncertainty.** Position events are sparse and a kill is later than or equal to first damage. An attack order describes a selection, not guaranteed arrival. The two HeroMarine bio/Banshee games and Pokebunny had selection tracker errors during the inspection window. The tool excludes selections after the first error. Births, upgrades and deaths remain independent evidence. The two accepted AI demos establish timings only for their recorded execution.

## Reuse the inspection rules

Run this from the checkout with the existing Python environment. For a Terran mirror add `--pid 1` or `--pid 2` for the intended player.

```powershell
.venv\Scripts\python.exe -m tools.inspect_benchmarks opening.SC2Replay --out inspection.json
```

The inspector looks at up to 15 minutes on Faster. Times are replay loops at 22.4 per second. It keeps first contact under both three- and four-unit thresholds, groups direct kills by place and time, and records the selected units observed on the far side within 65 seconds of each outbound order. Side scores subtract the distance to the opposing start from the distance to the player's start and divide by starting separation. Use at least +0.20 for enemy territory. Check for disruption at or below −0.35 from a worker or production loss or three combat losses in 15 seconds. This is a review flag, never an automatic cutoff.

For each new replay, verify the matchup, player, action sequence and timing before choosing practice goals. Confirm cargo after unloading, transformations and relevant upgrade completions. Trace the same units back to the last required completion. Exclude units already lost. Treat a grouped command as an order only. When the evidence does not support an attack, prefer a verified production or expansion milestone. For a build sheet, label starts explicitly.

The app loads reviewed goals from [profiles.py](companion/planning/profiles.py) and the original Game 5 reference. Fingerprints bind the source, matchup and enabled actions. Review new candidates before adding a profile. Renaming an opening keeps the profile. A timing edit invalidates the association. The reference data can retain later phases beyond the practice cutoff. Keep local inspection reports outside version control.
