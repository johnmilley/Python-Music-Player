# Display Modes

Since v2.0 the old mini mode *is* the main window: album art first, with the
library and lyrics opening as side panes. Max mode (`Shift+M`) is the
fullscreen view.

## The main window

```
 ┌──────────────────┬───────────────────────┬────────────────┐
 │ ♪  🎙  〰  ♥   ▮▮▮ │                       │ Track title    │
 │ ‹  Artist — Album│                       │                │
 │──────────────────│       ALBUM ART       │ lyrics…        │
 │ 1. Track one     │   (always square)     │ ▶ active line  │
 │ 2. Track two     │ ┌───────────────────┐ │ lyrics…        │
 │ 3. Track three   │ │ title           ♥ │ │                │
 │                  │ │ 0:42 ━━━━━━━ 3:10 │ │                │
 │                  │ │ ≡ ⤮ ◀ ▶ ▶ ↻   ⋯ 💬│ │                │
 │                  │ └───────────────────┘ │                │
 └──────────────────┴───────────────────────┴────────────────┘
  library pane (1-4)       the stage          lyrics pane (0)
```

- **Panes slide out from behind the art.** The lyrics pane glides out of
  the art's right edge and gets pulled back in when closed. The library
  pane's frame appears at once and its contents slide out from under the
  art. (On Linux Wayland sessions lp runs through XWayland so it can move
  its own window and keep the art in place.)
- **The art stays square.** With no panes open the window keeps itself
  square while you resize it. Opening a pane *widens the window* by the
  pane's width instead of squeezing the art; the left pane shifts the
  window left so the art doesn't move under the cursor. Maximized windows
  just reflow.
- **Controls float over the art**, shown on hover and hidden after 2.5s
  without mouse movement — or always, with ⋯ → **Pin Controls**
  (`Shift+P`). The two pane toggles sit at the panel's outer edges, on the
  side their pane opens: `≡` (left) the library pane, the speech bubble
  (right) the lyrics / show-info pane; `⋯` opens the menu.
- **Panes are resizable**: drag the boundary between a pane and the art
  (an accent line appears on hover). The art keeps its size and the window
  grows or shrinks on the far side, so you never have to resize the whole
  window for a wider pane; maximized, the pane trades width with the art.
  Double-click the boundary to reset. Widths are remembered.
- **Drag the art** to move the (frameless) window; drag any edge to resize.
  **Double-click the art** for max mode; **right-click** it for the menu;
  **scroll** over it for volume (a readout flashes over the art). The
  panel's speaker button opens a volume slider with mute; `m` mutes.
- **Quick Tips** (the gestures above plus the key shortcuts that matter
  most) pop up at launch until you tick "Don't show this at startup";
  Help → Quick Tips brings them back.

## Library pane

Mode tabs on top, then a two-level drill-down:

1. **Library page** — the current mode's list: folders (music), feeds
   (podcasts), stations (radio), collections (favourites).
2. **Tracks page** — the album / episodes / collection you opened, with a
   `‹` back arrow and its title.

Opening something (`Enter`, `l`, or a click) drills down; `h` or `‹` goes
back up; `Tab` flips between the two pages.

**Browsing never touches playback.** Opening another album while one plays
leaves the art, accent and lyrics on the playing album. In the tracklist,
the playing track is **bold with an equalizer marker**; the light tint is
just your cursor. Whenever the pane
is showing anything other than what's playing — another album, the library
page, another mode — a **Now playing** link (equalizer icon, right of the
mode tabs; its tooltip names what's playing) appears. It (or `n`) goes back
to it in any mode: switches to the playing mode, selects the playing
folder / collection / feed / station on the library page, and lists it on
the tracks page with the playing track highlighted.

**Jump to any album with `Ctrl+K`**: a search box over the art lists every
album in the library; type a few letters of the artist and/or album
("big pi"), `Enter` opens it on the tracks page (switching to music mode if
needed).

Clicking the active mode tab (or pressing its number again) toggles the
pane: closed → library page; on the tracks page → back up to the library;
on the library page → closed.

### Music

Folder tree of the library root (Preferences → Music Library...). Album
folders open their tracklist.

### Podcasts

Subscribed feeds; opening one lists its episodes. Prev/next become -30s /
+30s. Episodes download to `~/.cache/lp/podcasts/` before playback and
resume where you left off. The feed description shows in the lyrics pane.

### Radio

Saved stations; opening one starts streaming. Only play/pause is shown —
streams have no duration. Stream metadata (now playing) shows in the panel
title and the lyrics pane. Station art: ⋯ → Change Station Art... (or
right-click the station).

### Favourites

All Favourites plus your playlists, and the shuffle switch.

## The ⋯ menu

Theme (dark/light, accent), Preferences (text size, overlay opacity, album
art, library, remote access, listening stats), **Max Mode**, **Always on
Top** (off by default, remembered), **Pin Controls** (keep the control panel
up instead of auto-hiding — main window and max mode; remembered), Change
Station Art (radio), Help, Quit.

## Max mode (`Shift+M`, or double-click the art)

Fullscreen art with the tracklist sliding in on its left (any of `1`-`4`)
and the lyrics on its right (`0`), both in large type and borrowed from the
main window — same content, same highlight. The song title above the lyrics
is centered and larger still.
The same control panel floats over the art on mouse movement, ⋯ menu
included (also on right-click); `Esc`, the corner ✕ or the panel's ✕ exits.

Library actions carry on in max mode, landing in its tracklist pane:
`Ctrl+K` to jump to any album, `n` for now playing, `/` to search the
tracklist. Mode switching and always-on-top only apply to the
main window.
