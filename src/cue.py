# cue — cue-sheet image rips: one audio file holding a whole album (or
# disc), with a .cue sheet giving the track boundaries.
#
# find_images() spots them in a folder so Album can list their tracks as
# virtual cue tracks (audio_formats.make_cue_path) — playable before
# anything is split. split_image() then cuts an image into real per-track
# FLAC files, tagged from the cue sheet, so the folder becomes an ordinary
# album and the big file can go.
#
# A cue sheet only counts when it describes an image that's really there:
# ≥2 tracks in one FILE, the file found (literally, or — EAC rips often say
# "Range.wav" for what was later compressed to FLAC — by the cue's own
# name, or as the folder's only audio file), and long enough to hold the
# last track. Cue sheets kept next to already-split tracks (the common
# case: one FILE per track, or a FILE that no longer exists) are ignored,
# as is an image whose tracks are already split beside it.
#
# Qt-free (the media server's Album parses use it).

import os
import re
import subprocess
from pathlib import Path

import audio_formats


class CueTrack:
    def __init__(self, number, title='', performer='', start=0.0):
        self.number = number
        self.title = title
        self.performer = performer
        self.start = start
        self.end = None          # filled from the next track / file length


class CueImage:
    """One audio file + the tracks inside it."""

    def __init__(self, cue_path, file_path, tracks, title='', performer='',
                 date='', length=0.0):
        self.cue_path = cue_path
        self.file_path = file_path
        self.tracks = tracks
        self.title = title
        self.performer = performer
        self.date = date
        self.length = length


def _read_text(path):
    raw = Path(path).read_bytes()
    for enc in ('utf-8-sig', 'cp1252', 'latin-1'):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode('latin-1', 'replace')


def _arg(rest):
    """The (possibly quoted) argument at the start of a cue command line."""
    rest = rest.strip()
    if rest.startswith('"'):
        end = rest.find('"', 1)
        return rest[1:end] if end > 0 else rest[1:]
    return rest.split()[0] if rest else ''


def _msf(text):
    """'mm:ss:ff' (75 frames a second) → seconds."""
    m = re.match(r'(\d+):(\d+):(\d+)', text.strip())
    if not m:
        return None
    mm, ss, ff = (int(g) for g in m.groups())
    return mm * 60 + ss + ff / 75.0


def parse_cue(path):
    """→ (album dict {title, performer, date}, [(filename, [CueTrack])])"""
    album = {'title': '', 'performer': '', 'date': ''}
    files = []
    track = None
    for line in _read_text(path).splitlines():
        s = line.strip()
        if not s:
            continue
        cmd, _, rest = s.partition(' ')
        cmd = cmd.upper()
        if cmd == 'FILE':
            files.append((_arg(rest), []))
            track = None
        elif cmd == 'TRACK' and files:
            parts = rest.split()
            try:
                num = int(parts[0])
            except (IndexError, ValueError):
                track = None
                continue
            if len(parts) > 1 and parts[1].upper() != 'AUDIO':
                track = None
                continue
            track = CueTrack(num)
            files[-1][1].append(track)
        elif cmd == 'TITLE':
            if track is not None:
                track.title = _arg(rest)
            else:
                album['title'] = _arg(rest)
        elif cmd == 'PERFORMER':
            if track is not None:
                track.performer = _arg(rest)
            else:
                album['performer'] = _arg(rest)
        elif cmd == 'REM' and track is None:
            key, _, val = rest.partition(' ')
            if key.upper() == 'DATE':
                album['date'] = _arg(val)
        elif cmd == 'INDEX' and track is not None:
            parts = rest.split()
            if len(parts) >= 2 and parts[0] == '01':
                t = _msf(parts[1])
                if t is not None:
                    track.start = t
    # Tracks without an INDEX 01 can't be placed
    files = [(f, [t for t in tracks if t.start is not None])
             for f, tracks in files]
    return album, files


def _resolve_file(folder, cue_path, name, audio_names):
    """The audio file in `folder` a cue FILE line means, or None."""
    lower = {n.lower(): n for n in audio_names}
    base = Path(name).name               # some cues carry full rip paths
    if base.lower() in lower:
        return lower[base.lower()]
    # Same stem, other extension (cue written for the WAV, kept as FLAC)
    for cand in (Path(base).stem, Path(cue_path).stem):
        for n in audio_names:
            if Path(n).stem.lower() == cand.lower():
                return n
    if len(audio_names) == 1:
        return audio_names[0]
    return None


def find_images(folder, audio_names, lengths):
    """Image rips in `folder`. audio_names: the folder's music files;
    lengths: {name: seconds} for them (from the tag parse). Returns
    [CueImage], one per image file, in name order."""
    try:
        cues = sorted(e.name for e in os.scandir(folder)
                      if e.name.lower().endswith('.cue') and e.is_file())
    except OSError:
        return []
    if not cues or not audio_names:
        return []
    images = {}
    for cue_name in cues:
        cue_path = os.path.join(folder, cue_name)
        try:
            album, files = parse_cue(cue_path)
        except OSError:
            continue
        for fname, tracks in files:
            if len(tracks) < 2:
                continue
            real = _resolve_file(folder, cue_path, fname, audio_names)
            if real is None or real in images:
                continue
            length = lengths.get(real) or 0
            if length <= tracks[-1].start:
                continue          # not this cue's image (or unreadable)
            tracks = sorted(tracks, key=lambda t: t.start)
            for a, b in zip(tracks, tracks[1:]):
                a.end = b.start
            tracks[-1].end = length
            images[real] = CueImage(cue_path, os.path.join(folder, real),
                                    tracks, album['title'],
                                    album['performer'], album['date'],
                                    length)
    # An image whose tracks already sit beside it as files is a redundant
    # full-disc copy, not something to list (or split) again
    others = len(audio_names) - len(images)
    result = []
    # Stem order: 'X.flac' before 'X Bonus Tracks.flac', Side A before B
    for name in sorted(images, key=lambda n: Path(n).stem.lower()):
        img = images[name]
        if others >= len(img.tracks):
            continue
        result.append(img)
    return result


# ── Splitting ───────────────────────────────────────────────────────

def _safe_name(text):
    text = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', text).strip().rstrip('.')
    return text[:120] or 'Track'


def split_plan(image, first_number=1):
    """[(CueTrack, tracknumber, output path)] for an image — the files
    split_image() will write. Existing files are left alone (the caller
    refuses the split if any exist)."""
    folder = os.path.dirname(image.file_path)
    plan = []
    for i, t in enumerate(image.tracks):
        n = first_number + i
        title = t.title or f'Track {n}'
        plan.append((t, n, os.path.join(
            folder, f'{n:02d} - {_safe_name(title)}.flac')))
    return plan


def split_image(image, plan, progress=None, cancelled=None):
    """Write each planned track as FLAC, tagged from the cue sheet.
    progress(i, total) after each track; cancelled() → True stops (files
    written so far are removed). Returns the written paths. Blocking."""
    ffmpeg = audio_formats.find_ffmpeg()
    if ffmpeg is None:
        raise audio_formats.FFmpegMissing('ffmpeg is not installed')
    written = []
    total = len(plan)
    try:
        for i, (t, n, out) in enumerate(plan):
            if cancelled and cancelled():
                raise audio_formats.DecodeError('cancelled')
            meta = {
                'title': t.title, 'artist': t.performer or image.performer,
                'album_artist': image.performer, 'album': image.title,
                'date': image.date, 'track': f'{n}/{total + plan[0][1] - 1}',
            }
            cmd = [ffmpeg, '-nostdin', '-hide_banner', '-loglevel', 'error',
                   '-n', '-ss', f'{t.start:.3f}', '-i', image.file_path,
                   '-t', f'{t.end - t.start:.3f}',
                   '-map', '0:a:0', '-vn', '-map_metadata', '-1']
            if image.file_path.lower().endswith(('.dsf', '.dff')):
                cmd += ['-ar', '88200', '-sample_fmt', 's32']
            for k, v in meta.items():
                if v:
                    cmd += ['-metadata', f'{k}={v}']
            part = out + '.part'
            cmd += ['-c:a', 'flac', '-f', 'flac', part]
            proc = subprocess.run(cmd, capture_output=True, timeout=1800,
                                  **audio_formats._no_window())
            if proc.returncode != 0:
                msg = proc.stderr.decode('utf-8', 'replace').strip().splitlines()
                raise audio_formats.DecodeError(
                    f'Track {n}: ' + (msg[-1] if msg else 'ffmpeg failed'))
            os.replace(part, out)
            written.append(out)
            if progress:
                progress(i + 1, total)
    except BaseException:
        for p in written + [out + '.part' for _, _, out in plan]:
            try:
                os.unlink(p)
            except OSError:
                pass
        raise
    return written
