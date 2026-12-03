# Album - representation of music album, displayed by AlbumViewer

import os
import re
import threading
from pathlib import Path

# local
from track import Track

# mutagen
import mutagen

from audio_formats import MUSIC_EXTS, is_music, make_cue_path
from cue import find_images

IMAGE_EXTS = ('.jpg', '.jpeg', '.png')


# Tag names per family, most common first (mutagen's "easy" interfaces
# normalise MP3/MP4 to the Vorbis-comment names; ASF/WMA and APEv2
# (APE, WavPack) keep their own spellings, and DSD's ID3 tags aren't
# covered by easy mode, hence the raw ID3 frame ids)
_TAG_KEYS = {
    'title': ('title', 'Title', 'TIT2'),
    'artist': ('artist', 'Artist', 'Author', 'TPE1', 'WM/AlbumArtist',
               'albumartist', 'Album Artist', 'TPE2'),
    'album': ('album', 'Album', 'WM/AlbumTitle', 'TALB'),
    'year': ('date', 'Year', 'year', 'WM/Year', 'TDRC', 'originaldate'),
    'tracknumber': ('tracknumber', 'Track', 'track', 'WM/TrackNumber',
                    'TRCK'),
}


def read_tags(path):
    """{title, artist, album, year, tracknumber, length} for any format
    in MUSIC_EXTS ('' for missing tags), or None if mutagen can't read the
    file at all. Track numbers like '3/12' come back as '3'."""
    try:
        f = mutagen.File(path, easy=True)
    except Exception:
        return None
    if f is None:          # NB: a FileType with no tags is falsy — test None
        return None
    info = getattr(f, 'info', None)
    out = {'length': float(getattr(info, 'length', 0) or 0)}
    tags = f.tags
    for field, keys in _TAG_KEYS.items():
        value = ''
        if tags is not None:
            for k in keys:
                try:
                    v = tags.get(k)
                except Exception:
                    v = None
                if v is None:
                    continue
                if isinstance(v, (list, tuple)):
                    v = v[0] if v else ''
                value = str(v).strip()
                if value:
                    break
        out[field] = value
    tn = out['tracknumber']
    out['tracknumber'] = tn.split('/')[0].strip() if tn else ''
    return out


def same_listing(a, b):
    """True if two tracklist containers (Album, Playlist, PodcastFeed) are
    the same listing — the same object, or two Album parses of one folder."""
    if a is None or b is None:
        return False
    if a is b:
        return True
    return (isinstance(a, Album) and isinstance(b, Album)
            and getattr(a, 'path', None) == getattr(b, 'path', None))


class Album:
    def __init__(self, directory=""):
        self.cue_images = []
        self.tracklist = self.tracklist_from_folder(directory)
        if self.tracklist:
            self.title = self.tracklist[0].album
            self.artist = self.tracklist[0].artist
            self.year = self.tracklist[0].year
            self.path = str(Path(self.tracklist[0].path).parent)
            self.refresh_art()

    def refresh_art(self):
        """Scan the album folder for artwork: cover.jpg first, then any other
        images (back covers, inserts, lyric sheets...) in name order."""
        cover = Path(self.path, 'cover.jpg')
        self.art = cover if cover.exists() else None
        try:
            images = sorted(p for p in Path(self.path).iterdir()
                            if p.suffix.lower() in IMAGE_EXTS)
        except OSError:
            images = []
        if self.art in images:
            images.remove(self.art)
            images.insert(0, self.art)
        self.art_list = images

    def tracklist_from_folder(self, directory_path):
        """
        Generate a tracklist [] of Tracks from a directory of music files
        (any format in audio_formats.MUSIC_EXTS; cue-sheet images list
        their cue tracks instead).

        param directory_path: a pathlib Path
        """
        def int_or_none(value, default=0):
            """
            helper: return tracknumber metadata as integer if exists, otherwise
                        return 0
            
            :param value: Description
            :param default: Description
            """
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        def parse_filename(filename):
            """Extract track number and title from filename as fallback."""
            name = os.path.splitext(filename)[0]
            # Match leading digits as track number: "01 Rag Mama Rag" or "01. Rag Mama Rag"
            m = re.match(r'^(\d+)[\s.\-_]+(.+)', name)
            if m:
                return int_or_none(m.group(1)), m.group(2).strip()
            return 0, name

        def infer_artist_album(directory_path):
            """Try to extract artist and album from parent directory names."""
            parts = Path(directory_path).parts
            # Common pattern: .../Artist/Year - Album/CD1/
            # or: .../Artist/Album/
            album_dir = parts[-1] if parts else ''
            # Skip disc subdirectories
            if re.match(r'^(CD|Disc|Disk)\s*\d+$', album_dir, re.IGNORECASE):
                album_dir = parts[-2] if len(parts) > 1 else album_dir
                artist_dir = parts[-3] if len(parts) > 2 else ''
            else:
                artist_dir = parts[-2] if len(parts) > 1 else ''
            # Strip year prefix from album dir: "1978 - The Last Waltz (...)" -> "The Last Waltz"
            album_name = re.sub(r'^\d{4}\s*[-–]\s*', '', album_dir)
            album_name = re.sub(r'\(.*?\)', '', album_name).strip()
            return artist_dir, album_name

        tracklist = []
        root = directory_path
        dir_artist, dir_album = infer_artist_album(directory_path)

        # scandir: file-type comes from the directory listing itself, not a
        # stat() per entry (each one a network round trip on a NAS)
        with os.scandir(directory_path) as entries:
            files = sorted(e.name for e in entries
                           if is_music(e.name) and e.is_file())
        lengths = {}
        for file in files:
            path = Path(root, file)
            tags = read_tags(path)
            if tags is None:
                continue
            lengths[file] = tags['length']
            tracklist.append(Track(
                tracknumber=int_or_none(tags['tracknumber']),
                title=tags['title'],
                length=tags['length'],
                album=tags['album'],
                artist=tags['artist'],
                year=tags['year'],
                filename=file,
                path=str(path)))

        # Cue-sheet image rips: the big file is replaced by its cue tracks
        # (playable before splitting — see cue.py / audio_formats)
        self.cue_images = find_images(str(root), list(lengths), lengths)
        if self.cue_images:
            image_files = {img.file_path for img in self.cue_images}
            images_by_file = {t.path: t for t in tracklist
                              if t.path in image_files}
            tracklist = [t for t in tracklist if t.path not in image_files]
            number = 0
            for img in self.cue_images:
                src = images_by_file.get(img.file_path)
                for ct in img.tracks:
                    number += 1
                    tracklist.append(Track(
                        tracknumber=number,
                        title=ct.title,
                        length=ct.end - ct.start,
                        album=img.title or (src.album if src else ''),
                        artist=(ct.performer or img.performer
                                or (src.artist if src else '')),
                        year=img.date or (src.year if src else ''),
                        filename=f'{number:02d} - {ct.title}' if ct.title
                        else os.path.basename(img.file_path),
                        path=make_cue_path(img.file_path, ct.start,
                                           ct.end)))

        # Fallback: fill missing metadata from filenames and directory names
        for t in tracklist:
            if not t.title or not t.tracknumber:
                fn_num, fn_title = parse_filename(t.filename)
                if not t.title:
                    t.title = fn_title
                if not t.tracknumber:
                    t.tracknumber = fn_num
            if not t.artist:
                t.artist = dir_artist
            if not t.album:
                t.album = dir_album

        # Filter out full-disc rips (single huge file alongside individual tracks)
        if len(tracklist) > 2 and not self.cue_images:
            lengths = sorted(t.length for t in tracklist)
            median = lengths[len(lengths) // 2]
            if median > 0:
                tracklist = [t for t in tracklist if t.length < median * 5]

        # sort tracklist by track number and return
        if not self.cue_images:
            tracklist = sorted(tracklist, key=lambda t: t.tracknumber)
        return tracklist
    
    def __str__(self):
        s = ""
        if self.tracklist:
            s = f"{self.artist} - {self.title} ({self.year})\n"
            for track in self.tracklist:
                s += f"{track}\n"
        return s


class AlbumCache:
    """Parsed Album objects keyed by folder path, validated by folder mtime.

    Album() runs mutagen over every track file — seconds on a NAS mount.
    The desktop re-parsed on every album open (revisits included) and the
    phone per album open, per favourite check (which fires on EVERY track
    change), and per heart tap. A cache hit is one stat() instead.
    Thread-safe: the desktop's loader threads and the media server's
    request threads each use their own instance. Folder mtime catches file adds/removes (art uploads,
    new rips); in-place tag edits don't bump it, which is acceptable —
    titles/lengths going briefly stale beats seconds of NAS parsing per
    track change."""

    MAX_ENTRIES = 32

    def __init__(self):
        self._lock = threading.Lock()
        self._entries = {}   # str(path) -> (mtime_ns, Album); dict order = LRU

    def get(self, folder):
        key = str(folder)
        try:
            mtime = folder.stat().st_mtime_ns
        except OSError:
            return None
        with self._lock:
            hit = self._entries.pop(key, None)
            if hit is not None and hit[0] == mtime:
                self._entries[key] = hit   # re-insert = mark most-recent
                return hit[1]
        album = Album(folder)   # outside the lock — parses can run in parallel
        with self._lock:
            self._entries.pop(key, None)
            self._entries[key] = (mtime, album)
            while len(self._entries) > self.MAX_ENTRIES:
                self._entries.pop(next(iter(self._entries)))
        return album


def main():
    album = Album(Path("/Users/jlm/Downloads/music/Carly Rae Jepsen - Emotion (10th Anniversary Edition) - (2025)"))
    print(album)
    print()
    
if __name__ == "__main__":
    main()
