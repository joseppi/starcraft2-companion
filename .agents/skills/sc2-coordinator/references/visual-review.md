# Visual review from chat

Josep reviews the feature in chat. Prepare one screenshot or one short clip if motion matters. Keep evidence local. Reserve the full [reference gallery](../../../../docs/references.md) for explicit comparisons. Changing the baseline requires separate approval. Use bundled art for the gallery and [public or packaged screenshots](../../../../docs/testing.md).

## Capture the relevant state

1. Pick the state that proves the change. Use the saved ByuN vs Dark opening for ordinary UI work without importing games or seeding the full catalog. For replay behavior, use ByuN or the single relevant fixture. Only add HeroMarine vs Serral when longer playback exercises a specific risk.
2. Use a fresh profile outside the repo and a local evidence folder per revision. Point only that profile's `settings.icons` at the local SC2 PNG folder. Check `icons.local` or `%LOCALAPPDATA%\SC2 Companion\icons`. Verify relevant names in `window.pack.custom` and inspect the rendered icons. Flag visible fallbacks. Leave personal settings and the library untouched.
3. Set the environment **before** creating `QApplication`. Use the locked dependencies and actual widgets. Match the time, scale and viewport across revisions. Check another scale only if relevant.

```powershell
$task = Join-Path $env:TEMP ("sc2-review-" + [guid]::NewGuid().ToString("N"))
$env:SC2_COMPANION_HOME = Join-Path $task 'profile'
$evidence = Join-Path $task 'evidence'
New-Item -ItemType Directory -Path $env:SC2_COMPANION_HOME, $evidence | Out-Null
$env:QT_QPA_PLATFORM = 'offscreen'
$env:QT_QPA_FONTDIR = Join-Path $env:WINDIR 'Fonts'
```

For a Library preview, create `Service(profile / "library.sqlite")` with its default opening. Call `service.configure(service.settings.model_copy(update={"icons": str(icon_dir)}))` before creating `Window(service, native=False)`. Show it offscreen, process Qt events, click `window.library_tab` and `window.goal`, let the UI settle and save `window.grab()` as PNG. Check the result for legible text and correct art.

## Show motion when it matters

Exercise the real transition and capture the widget before, during and after it. Include a reset or second cycle if that is part of the claim. Use test inputs or a controlled clock when appropriate. For a changing widget, save equal-sized PNGs from `widget.grab()` under consecutive names such as `frame-00000.png`. Save an empty backdrop while hidden. Assert the application's actual state independently of any captions.

If local FFmpeg and ffprobe are available, encode the frames at the sampled rate. This example assumes 30 frames per second and an unused output path.

```powershell
$clip = Join-Path $evidence 'review.mp4'
ffmpeg -v error -n -framerate 30 -i (Join-Path $evidence 'frame-%05d.png') -vf 'pad=ceil(iw/2)*2:ceil(ih/2)*2' -an -c:v libx264 -pix_fmt yuv420p -movflags +faststart $clip
ffprobe -v error -show_entries stream=codec_name,width,height,nb_frames,duration $clip
```

Inspect decoded frames around the transition and check duration. Label simulations, cuts and speed changes. If recording fails, provide inspected stills and identify the gap. Offscreen rendering alone cannot establish desktop composition, Alt-Tab behavior, audio or live timing.

## Return to the parent

Send the scenario, local path, checks and limitations when ready. The coordinator inspects the evidence and shows the screenshot inline or links the clip. Recapture only the affected result after revisions. Skip duplicate renders and additional review agents. Keep personal profiles, raw replays and unrelated desktop content out of the evidence.
