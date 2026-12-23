# Design direction

**One bold thing: the sky is the data, and it can fall into a chart.** The same ~2 M points have two positions:
*Cel* (galaxies, constellations) and *Carta* (x = time, y = VMAF, one strip per episode). Switching view moves every star
from one to the other in the vertex shader. Nothing is swapped out, so the eye learns that the sky was a chart all along.
Everything around it stays quiet.

## Colour
Star colour is stellar temperature, driven by VMAF: hot blue-white = faithful, cool orange-red = loss. It is the natural
star scale and it is blue-orange, so it also works for colour-blind eyes.

| Token | Hex | Use |
|---|---|---|
| night | `#060A18` | sky |
| sheet | `#0A1126` | the tool sheet; the sky fades into it, text never sits on stars |
| rule / control | `#202C52` / `#5A6DA8` | hairlines / borders of controls |
| ink / muted | `#E6EAF5` / `#A3AFD0` | text |
| ecliptic | `#F2D479` | selection, focus and the primary action, nothing else |
| hot -> cool | `#BFD6FF` `#F4F2EE` `#FFB45C` `#FF6A4D` | stars, and quality wherever it appears |

States (good / warning / bad) always carry an icon and a word, never colour alone.

## Type
Offline, so installed faces: **Bahnschrift** (DIN, instrument lettering; its width axis gives condensed figures) for titles and
numbers, **Segoe UI Variable** for reading. Tabular figures. Sentence case, no all-caps labels, no monospace except real logs.

## Layout
Sky full-bleed. One tool sheet docked on a side (bottom sheet on a phone), never floating cards. The sheet follows the
selection: library -> series -> episode -> frame. The address holds the state, so reload and back work.

## Inici and Cel
The same titles twice. **Inici** (`#/`) is for doing: what runs, what waits for a person with one button each, and what can be watched, with a
picture and its quality strip. **Cel** (`#/cel`) is for looking, and says what it means: up to three notes tied to real stars (what a turn
is, what hangs, the weakest scene with the way to see it) and a legend in words. The notes can be put away.
A *weak moment* is a scene with a frame under VMAF 90. 95 is the aim for a whole encode; good encodes have hundreds of frames under it, so it says nothing
about a moment. In the strip and in the time bar what loses more hangs lower, as in the sky, so it is never only colour.
One scale everywhere (`heat()`, the shader, the legend): 95 or more one blue, 90 cream, 85 orange, less red. The strip is drawn like the sky, a point per
frame: the upper half is 100 to 90, where almost every frame is, the lower one 90 to 70. A title without a measure says so in words. One episode is traced whole, so that a turn can be followed.
What runs leads Inici: a spiral whose stars light up as its frames are done.

## A series that has no star yet
The sky shows the path its frames will take: a turn per episode, a point per minute, faint gas with the scatter its frames will have, and a
dashed turn where an episode is missing. Gold is the sample episode (cursor: it is a choice), pink (`#F59AD6`) the episodes whose tracks are not
like the rest; orange stays for what is missing or wrong. A turn that is not like the others always has its name. The source list, the form, the
decisions and the title page draw the same path, and pointing at an episode in the panel lights its turn. Points here are minutes, and the
caption says so; the gas is decoration of the path, never counted as frames.
A track is a row and a mark is a column, so "which one plays by default?" is read downwards; the matrix above says who carries what, and a
ringed point is the default one (shape, not gold).
Gold rings mean "your turn", the triangle only means trouble, a tick only a check that could have failed.

## Audio workshop
The waves take the place of the sky and follow the same idea: colour only where something differs. The file you have is blue
(`#5892FF`), the new track orange (`#FF9E38`); where both are equally loud the wave is grey, so a delay is a coloured fringe you can see.
Gold stays the cursor. Each track has its own clock on its own side: blue above, orange below, and the orange one is the handle.

## Motion
Only two things move by themselves: a running encode adding stars, and one opening move. Everything else answers the user.
Reduced motion: cuts instead of flights. Rendering stops when nothing changes or the tab is hidden: the GPU is shared.

## Not doing
Glass panels, neon glow on UI, lens flares, random filler stars, fake telemetry, rotating logos.
