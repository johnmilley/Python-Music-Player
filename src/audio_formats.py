# audio_formats — which music files lp plays, and how.
#
# just_playback (miniaudio) decodes only MP3 / FLAC / WAV / AIFF / Ogg
# Vorbis natively — and handing it anything else (AAC/ALAC .m4a, Opus, WMA,
# APE, WavPack, DSD) doesn't fail gracefully: the process aborts with a
# double free. So every file lp plays goes through here first:
#
#   NATIVE_EXTS   played directly by the desktop
#   DECODE_EXTS   decoded once by ffmpeg into a cached FLAC, which then plays
#   MUSIC_EXTS    everything listed anywhere (anything else is never shown)
#
# Cue-sheet image rips (one big file per album, see cue.py) list as virtual
# tracks whose path is the image with a media-fragment suffix:
#   /music/Album/Album.flac#t=123.456,301.2      (no end = to end of file)
# It stays inside the album folder (Path(p).parent is the album, as play
# log / lyrics / favourites expect) and is self-describing, so a favourited
# cue track plays from its snapshot without re-reading the cue sheet.
# materialize() cuts such a track out of its image into the same cache.
#
# Qt-free: the media server (request threads) uses it too.

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

NATIVE_EXTS = ('.mp3', '.flac', '.wav', '.aiff', '.aif', '.ogg')
DECODE_EXTS = ('.m4a', '.aac', '.opus', '.wma', '.ape', '.wv',
               '.dsf', '.dff')
MUSIC_EXTS = NATIVE_EXTS + DECODE_EXTS

# What phone browsers play from the raw file (/api/stream); the rest is
# served as a materialized FLAC (Safari and Chrome both play FLAC)
BROWSER_TYPES = {'.mp3': 'audio/mpeg', '.flac': 'audio/flac',
                 '.wav': 'audio/wav', '.m4a': 'audio/mp4',
                 '.aac': 'audio/aac'}

CUE_MARK = '#t='

MAX_CACHE_BYTES = 3 * 1024 ** 3     # decoded-audio cache, pruned oldest-first


class FFmpegMissing(RuntimeError):
    """ffmpeg is needed for this file and isn't installed (see
    install_ffmpeg)."""


class DecodeError(RuntimeError):
    pass


# ── Paths ───────────────────────────────────────────────────────────

def is_music(name):
    return str(name).lower().endswith(MUSIC_EXTS)


def make_cue_path(image, start, end=None):
    end_s = '' if end is None else f'{end:.3f}'
    return f'{image}{CUE_MARK}{start:.3f},{end_s}'


def split_cue_path(path):
    """'file#t=a,b' → (file, a, b|None); a plain path → (path, None, None)."""
    path = str(path)
    if CUE_MARK not in path:
        return path, None, None
    file, frag = path.rsplit(CUE_MARK, 1)
    a, _, b = frag.partition(',')
    try:
        return file, float(a), (float(b) if b else None)
    except ValueError:
        return path, None, None


def is_cue_path(path):
    return split_cue_path(path)[1] is not None


def needs_materialize(path, native=NATIVE_EXTS):
    """True if `path` can't be handed to a player that decodes `native`
    as-is: a cue track, or a format it doesn't decode."""
    file, start, _ = split_cue_path(path)
    return start is not None or not file.lower().endswith(native)


# ── ffmpeg ──────────────────────────────────────────────────────────

def _data_dir():
    from play_log import data_dir   # Qt-free; one appdata location
    return data_dir()


def _exe(name):
    return name + '.exe' if sys.platform == 'win32' else name


def bundled_ffmpeg_path():
    """Where install_ffmpeg() puts lp's own copy."""
    return _data_dir() / 'bin' / _exe('ffmpeg')


def find_ffmpeg():
    """lp's downloaded copy, else one on PATH (most Linux systems; also
    Homebrew / winget installs), else None."""
    own = bundled_ffmpeg_path()
    if own.is_file():
        return str(own)
    found = shutil.which('ffmpeg')
    if found:
        return found
    # GUI apps on macOS don't inherit the shell PATH (Homebrew lives here)
    for p in ('/opt/homebrew/bin/ffmpeg', '/usr/local/bin/ffmpeg'):
        if os.path.isfile(p):
            return p
    return None


def ffmpeg_download_url():
    """A static ffmpeg build for this OS/CPU (a zip), or None if there's
    no known one (then the user installs ffmpeg themselves)."""
    machine = platform.machine().lower()
    arm = machine in ('arm64', 'aarch64')
    if sys.platform == 'win32':
        return 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip'
    if sys.platform == 'darwin':
        arch = 'arm64' if arm else 'amd64'
        return (f'https://ffmpeg.martin-riedl.de/redirect/latest/macos/'
                f'{arch}/release/ffmpeg.zip')
    if sys.platform.startswith('linux') and (arm or machine in ('x86_64', 'amd64')):
        arch = 'arm64' if arm else 'amd64'
        return (f'https://ffmpeg.martin-riedl.de/redirect/latest/linux/'
                f'{arch}/release/ffmpeg.zip')
    return None


def install_ffmpeg(progress=None, cancelled=None):
    """Download a static ffmpeg into lp's data dir. progress(done, total)
    is called as bytes arrive (total 0 if unknown); cancelled() → True
    aborts. Returns the installed path. Blocking — run it off the UI
    thread."""
    import requests
    url = ffmpeg_download_url()
    if url is None:
        raise DecodeError('No ffmpeg download is available for this system')
    dest = bundled_ffmpeg_path()
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_zip = dest.parent / 'ffmpeg-download.zip'
    try:
        with requests.get(url, stream=True, timeout=30) as r:
            r.raise_for_status()
            total = int(r.headers.get('content-length') or 0)
            done = 0
            with open(tmp_zip, 'wb') as f:
                for chunk in r.iter_content(256 * 1024):
                    if cancelled and cancelled():
                        raise DecodeError('cancelled')
                    f.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        with zipfile.ZipFile(tmp_zip) as z:
            member = next((n for n in z.namelist()
                           if Path(n).name == _exe('ffmpeg')), None)
            if member is None:
                raise DecodeError('ffmpeg not found in the download')
            part = dest.with_name(dest.name + '.part')
            with z.open(member) as src, open(part, 'wb') as out:
                shutil.copyfileobj(src, out)
        os.chmod(part, 0o755)
        os.replace(part, dest)
    finally:
        try:
            tmp_zip.unlink()
        except OSError:
            pass
    # Sanity check: it runs
    subprocess.run([str(dest), '-version'], capture_output=True,
                   check=True, timeout=30, **_no_window())
    return str(dest)


def _no_window():
    """Don't flash a console window per ffmpeg run on Windows."""
    if sys.platform == 'win32':
        return {'creationflags': 0x08000000}   # CREATE_NO_WINDOW
    return {}


# ── Decoded-audio cache ─────────────────────────────────────────────

def cache_dir():
    if sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Caches'
    elif sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA',
                                   Path.home() / 'AppData' / 'Local'))
    else:
        base = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
    d = base / 'lp' / 'decoded'
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_file(path):
    """Cache entry for `path`, keyed by the path and the source file's size
    + mtime (a re-ripped / re-tagged file decodes afresh)."""
    file, _, _ = split_cue_path(path)
    st = os.stat(file)
    key = f'{path}|{st.st_size}|{st.st_mtime_ns}'
    return cache_dir() / (hashlib.sha1(key.encode('utf-8')).hexdigest()
                          + '.flac')


def cached(path):
    """The already-materialized file for `path`, or None."""
    try:
        f = _cache_file(path)
    except OSError:
        return None
    return str(f) if f.is_file() else None


_key_locks = {}
_key_locks_guard = threading.Lock()


def _lock_for(key):
    with _key_locks_guard:
        return _key_locks.setdefault(key, threading.Lock())


def materialize(path):
    """A FLAC any player here can decode, for `path` (a non-native file or
    a cue track) — decoded by ffmpeg on first use, then served from the
    cache. Blocking (seconds for a long or remote file): call it off the
    UI thread. Concurrent calls for the same path share one decode.
    Raises FFmpegMissing / DecodeError / OSError."""
    file, start, end = split_cue_path(path)
    out = _cache_file(path)
    with _lock_for(str(out)):
        if out.is_file():
            os.utime(out)   # LRU touch
            return str(out)
        ffmpeg = find_ffmpeg()
        if ffmpeg is None:
            raise FFmpegMissing('ffmpeg is not installed')
        cmd = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error', '-y']
        if start:
            cmd += ['-ss', f'{start:.3f}']
        cmd += ['-i', file]
        if end is not None:
            cmd += ['-t', f'{max(0.0, end - (start or 0)):.3f}']
        cmd += ['-map', '0:a:0', '-vn', '-map_metadata', '-1']
        if file.lower().endswith(('.dsf', '.dff')):
            # DSD → 24-bit/88.2 kHz PCM (lossless for audible content)
            cmd += ['-ar', '88200', '-sample_fmt', 's32']
        cmd += ['-c:a', 'flac', '-compression_level', '0']
        part = out.with_name(out.stem + '.part.flac')
        try:
            proc = subprocess.run(cmd + [str(part)], capture_output=True,
                                  timeout=1800, **_no_window())
        except subprocess.TimeoutExpired:
            raise DecodeError('decode timed out')
        if proc.returncode != 0 or not part.is_file():
            try:
                part.unlink()
            except OSError:
                pass
            msg = proc.stderr.decode('utf-8', 'replace').strip().splitlines()
            raise DecodeError(msg[-1] if msg else 'ffmpeg failed')
        os.replace(part, out)
    _prune()
    return str(out)


def _prune():
    try:
        entries = [(e.stat().st_mtime, e.stat().st_size, e.path)
                   for e in os.scandir(cache_dir())
                   if e.name.endswith('.flac') and '.part.' not in e.name]
    except OSError:
        return
    total = sum(s for _, s, _ in entries)
    for _, size, p in sorted(entries):
        if total <= MAX_CACHE_BYTES:
            break
        try:
            os.unlink(p)
            total -= size
        except OSError:
            pass
