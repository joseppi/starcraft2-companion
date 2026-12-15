# Loading preview artwork

**Settings → Customize loading screen** draws a fictional 1v1 loading screen. The layout takes inspiration from a [multiplayer loading screen reference](https://www.behance.net/gallery/47691753/StarCraft-II-Heart-of-the-Swarm). The map and portraits are illustrative. Selecting a ladder map changes the heading. The preview always uses the bundled ByuN opening. The terrain stays the same.

The three original images below were generated for Companion with the built-in ImageGen tool. The app renders titles, player frames, position markers, loading bars and controls in Qt. Packaging includes these three files explicitly. A personal loading screenshot, if configured, stays in the user's data directory.

## Final generation prompts

### Orbital background

[loading-space.png](../companion/loading-space.png)

```text
Use case: stylized-concept. Create one original, widescreen 16:9 high-resolution 4K full-bleed cinematic backdrop for a science-fiction real-time strategy game's pre-match loading screen. ONLY a space matte painting, without any UI or typography. Deep Prussian blue orbital sky, rich midnight navy shadows. An immense curved alien planet cuts diagonally across the LOWER LEFT CORNER, night side showing faint intricate amber city lights and faint cloud strata. A razor thin, brilliant electric-cyan rim of sunrise on its edge, crest at left third near the bottom, gives a sense of staggering depth. At the upper right, a layered indigo and cobalt nebula with a few bright pinpoint stars and a distant small moon, subtle streaks of magenta and icy light. Very subtle small rocky fragments on the extreme lower right edge, sparse intense pinprick stars, deep blue volume and atmospheric shafts. Keep the wide middle horizontal band comparatively dark, clear and calm for the matchup interface which will be drawn separately. Atmospheric, highly crafted, realistic painted texture, nostalgic premium 2010s PC RTS game art direction. No humans, characters, logos, spaceships, diagrams, maps, text, letters, labels, buttons, frames or interface. No border. Everything must be an original composition.
```

### Illustrative terrain

[loading-arena.png](../companion/loading-arena.png)

```text
Use case: stylized-concept. A square 1:1 original tactical minimap texture for an imaginary competitive 1-v-1 sci-fi RTS game set on a rocky lunar mining outpost. Exact top-down orthographic satellite view with no perspective, centered. Frame the ENTIRE playable battlefield. A square of sharply defined interconnected irregular light slate plateaus cut by narrow dark chasms and blue-black water channels. Engineered metallic ramps and rust-colored launch pads, broad pale grey sandy paths, rocky cliff edges, clusters of tiny ice-blue mineral crystals dotted near expansions and a few cool teal lights. Jagged, angular terraced ridges with dense rock details on unplayable terrain. The two opposite main bases occupy the upper left and lower right corners with wide natural expansions. Overall 180-degree rotational symmetry around a small hexagonal central metallic crossing with four access ramps. Hand-authored classic PC strategy game terrain, legible at thumbnail size, premium crisp in-engine texture with restrained blue-grey ochre coloring. Fill the image with the playable terrain right up to all edges. No HUD, labels, frame, text, letters, logos, units, numbers, base markers, grid overlay, or fog of war. This is a fictional terrain preview for a training app, no existing map.
```

### Player portraits

[loading-portraits.png](../companion/loading-portraits.png)

```text
Use case: stylized-concept. A SQUARE 1:1 texture atlas for a cinematic science-fiction RTS loading-screen interface. Four different original square avatar icons, tightly cropped heads in a precisely aligned 2 by 2 sheet. Four square quadrants are edge to edge, each fills exactly one quarter of this square, with cuts at exactly 50% x and 50% y, no outer border, no separators, no frames and no gutters. Distinct subjects, one per quadrant, all four BIG heads at the same scale centered in each quadrant. Render like high-end, painterly, realistic 3D sci-fi strategy game portrait illustrations, strong silhouette, dark blue-black ambient background, dramatic highlights and rim light, high contrast, designed for legibility at 96 pixels. TOP LEFT: three-quarter view facing slightly right, original cobalt-blue industrial space pilot helmet, compact protective steel chin and single bright cool cyan visor, no exposed skin. TOP RIGHT: facing slightly left, original ancient alien navigator with obsidian angular face, bright cyan slanting eyes, ornate gold and turquoise metallic headdress. BOTTOM LEFT: facing slightly left, original dangerous-looking insectoid alien queen's head, plum and violet layered carapace with small orange glowing eyes and distinct folded mandibles. BOTTOM RIGHT: facing slightly left, bulky red and graphite reinforced heavy space pilot helmet with segmented orange visor, no exposed skin. Four distinct charismatic original creations. No text, numbers, watermarks, weapons, logos or recognizable existing characters. All four avatars are square and uncropped at the sides.
```
