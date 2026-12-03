# lp

A PyQt5 desktop music player with podcast and internet radio support, synced
lyrics, and vim-style keyboard navigation.

## Features

- **Music** — browse your filesystem, play local audio files (mp3, flac, m4a,
  and anything `mutagen`/`tinytag` can read), tracklist with album art
- **Podcasts** — subscribe to RSS feeds, search via iTunes, download and play
  episodes, resume playback position
- **Radio** — save and stream internet radio stations, search via Radio
  Browser, live now-playing metadata
- **Lyrics** — synced (`.lrc`) or plain lyrics fetched from LRCLIB, auto-scroll
  and click-to-seek on the active line
- **Max mode** (`Shift+M`) — fullscreen album art with a large-type tracklist
  (slides in from the left) and lyrics
- **Vim-style navigation** — `j`/`k`/`h`/`l`, `/` to search, full keyboard
  control over playback (see [docs/keyboard-shortcuts.md](docs/keyboard-shortcuts.md))
- **Theming** — light/dark themes with an accent color auto-extracted from
  album art
- **Art-first window** — square album art with floating controls; the
  library (mode tabs + album drill-down) and lyrics open as side panes
  that slide out from behind the art —
  see [docs/display-modes.md](docs/display-modes.md)
- **Plays most music formats** — MP3, FLAC, WAV, AIFF and Ogg directly;
  M4A (AAC/ALAC), Opus, WMA, APE, WavPack and DSD through ffmpeg, which lp
  uses from your system or downloads on first need
- **Cue-sheet rips** — albums stored as one big file with a `.cue` list
  their real tracks and play right away; *Split into Tracks…* cuts them
  into tagged FLAC files and offers to remove the original
- **Favourites & playlists**, shuffle/repeat, and a phone remote (web client)
- **CarPlay / native phone apps** — run a Subsonic server such as
  [Gonic](https://github.com/sentriz/gonic) (folder browsing, like lp) on the
  same music folder and point a Subsonic app (e.g. Amperfy) at it; put
  `src/tee_proxy.py` in front of it and plays and favourites from those apps
  land in lp's listening stats and favourites:

  ```bash
  python src/tee_proxy.py --library-root ~/Music --listen-port 4748 --upstream-port 4747
  ```

See [docs/architecture.md](docs/architecture.md) for a full module breakdown.

## Installing (prebuilt binaries)

Download the latest build for your OS from the
[Releases page](https://github.com/johnmilley/Python-Music-Player/releases):

- **Linux** — `lp-linux.tar.gz`
- **macOS** — `lp-macos.tar.gz`
- **Windows** — `lp-windows.zip`

Extract and run the `lp` executable (`lp.app` on macOS). On Linux, you can
run `install-icon.sh` afterward to install the desktop entry and icon.

## Running from source

Requires Python 3.12.

```bash
git clone https://github.com/johnmilley/Python-Music-Player.git
cd Python-Music-Player
python -m venv venv
source venv/bin/activate  # on Windows: venv\Scripts\activate
pip install -r requirements.txt
python src/app.py
```

Linux additionally needs system packages for audio and windowing:

```bash
sudo apt-get install -y libasound2-dev libxcb-xinerama0 libxkbcommon-x11-0
```

## Building a standalone executable

```bash
pip install -r requirements.txt
pyinstaller lp.spec
```

The build is written to `dist/lp` (`dist/lp.app` on macOS). CI builds and
publishes binaries for Linux, macOS, and Windows automatically whenever a
`v*` tag is pushed (see `.github/workflows/build.yml`).

## License

MIT — see [LICENSE](LICENSE).
