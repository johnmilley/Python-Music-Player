# Lyrics fetcher using LRCLIB API
# Downloads synced (.lrc) or plain (.txt) lyrics to album folder

import json
import os
import re
import ssl
import sys
import urllib.request
import urllib.parse
from pathlib import Path


def _make_ssl_ctx():
    # In PyInstaller builds, certifi's cacert.pem is bundled as a data file
    if getattr(sys, 'frozen', False):
        bundle_dir = sys._MEIPASS
        ca = os.path.join(bundle_dir, 'certifi', 'cacert.pem')
        if os.path.isfile(ca):
            return ssl.create_default_context(cafile=ca)
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


_ssl_ctx = _make_ssl_ctx()

from PyQt5.QtCore import QThread, pyqtSignal

LRCLIB_GET = 'https://lrclib.net/api/get'
LRCLIB_SEARCH = 'https://lrclib.net/api/search'
DURATION_TOLERANCE = 15  # seconds — reject results with duration off by more than this


def sanitize_filename(name):
    """Replace characters that are invalid in filenames."""
    return re.sub(r'[\\/:*?"<>|]', '_', name)


def _lyrics_base(track, album):
    """Return (lyrics_dir, base_name) for a track."""
    title = sanitize_filename(track.title or 'unknown')
    num = getattr(track, 'tracknumber', 0) or 0
    lyrics_dir = Path(album.path) / 'lyrics'
    lyrics_dir.mkdir(exist_ok=True)
    base = f'{num:02d}_{title}'
    return lyrics_dir, base


def lyrics_path_for_track(track, album):
    """Return the cached lyrics path (.lrc preferred, then .txt)."""
    lyrics_dir, base = _lyrics_base(track, album)
    lrc = lyrics_dir / f'{base}.lrc'
    if lrc.exists():
        return lrc
    txt = lyrics_dir / f'{base}.txt'
    return txt


class LyricsFetchThread(QThread):
    """Fetch lyrics from LRCLIB in background, save to disk."""
    lyrics_ready = pyqtSignal(str, str)  # (file_path, lyrics_text)

    def __init__(self, artist, track_title, album_title, track, album, duration=0):
        super().__init__()
        self.artist = artist or ''
        self.track_title = track_title or ''
        self.album_title = album_title or ''
        self.track = track
        self.album = album
        self.duration = duration or 0

    @staticmethod
    def _clean(text):
        """Strip edition tags, brackets, feat. info for cleaner search."""
        text = re.sub(r'\(.*?\)|\[.*?\]', '', text)
        text = re.sub(r'\b(19|20)\d{2}\b', '', text)
        text = re.sub(r'[-_]+', ' ', text)
        return ' '.join(text.split()).strip()

    @staticmethod
    def _fetch(url):
        req = urllib.request.Request(url, headers={'User-Agent': 'lp-music-player/1.0'})
        data = urllib.request.urlopen(req, timeout=10, context=_ssl_ctx).read()
        return json.loads(data)

    def _duration_ok(self, result):
        """Check if result duration is close enough to our track."""
        if not self.duration:
            return True
        api_dur = result.get('duration')
        if not api_dur:
            return True
        return abs(api_dur - self.duration) <= DURATION_TOLERANCE

    def _save_and_emit(self, synced, plain):
        """Save lyrics to cache and emit result. Returns True if found."""
        lyrics_dir, base = _lyrics_base(self.track, self.album)
        if synced:
            path = lyrics_dir / f'{base}.lrc'
            path.write_text(synced, encoding='utf-8')
            self.lyrics_ready.emit(str(path), synced)
            return True
        elif plain:
            path = lyrics_dir / f'{base}.txt'
            path.write_text(plain, encoding='utf-8')
            self.lyrics_ready.emit(str(path), plain)
            return True
        return False

    def run(self):
        # Check cache first
        cached = lyrics_path_for_track(self.track, self.album)
        if cached.exists():
            text = cached.read_text(encoding='utf-8')
            self.lyrics_ready.emit(str(cached), text)
            return

        try:
            # 1) Exact match with cleaned album name
            clean_album = self._clean(self.album_title)
            params = urllib.parse.urlencode({
                'artist_name': self.artist,
                'track_name': self.track_title,
                'album_name': clean_album,
            })
            try:
                result = self._fetch(f'{LRCLIB_GET}?{params}')
                if self._duration_ok(result) and self._save_and_emit(
                    result.get('syncedLyrics', ''),
                    result.get('plainLyrics', '')
                ):
                    return
            except Exception:
                pass

            # 2) Search fallback — artist + track title
            clean_title = self._clean(self.track_title)
            clean_artist = self._clean(self.artist)
            q = f'{clean_artist} {clean_title}'.strip()
            if q:
                params = urllib.parse.urlencode({'q': q})
                results = self._fetch(f'{LRCLIB_SEARCH}?{params}')
                # Pick best match: prefer synced, match artist name, check duration
                artist_lower = clean_artist.lower()
                for r in results:
                    if artist_lower and artist_lower not in r.get('artistName', '').lower():
                        continue
                    if not self._duration_ok(r):
                        continue
                    synced = r.get('syncedLyrics', '')
                    plain = r.get('plainLyrics', '')
                    if self._save_and_emit(synced, plain):
                        return
                # If no artist match, try first result with lyrics
                for r in results:
                    if not self._duration_ok(r):
                        continue
                    synced = r.get('syncedLyrics', '')
                    plain = r.get('plainLyrics', '')
                    if self._save_and_emit(synced, plain):
                        return

            self.lyrics_ready.emit('', '')
        except Exception as e:
            print(f'Lyrics fetch error: {e}')
            self.lyrics_ready.emit('', '')


def save_lyrics(track, album, synced, plain):
    """Write a chosen search result into the track's lyrics cache (synced
    preferred), removing the other kind — .lrc wins over .txt in
    lyrics_path_for_track, so a stale sibling would shadow the choice.
    Returns the text saved."""
    lyrics_dir, base = _lyrics_base(track, album)
    for ext in ('.lrc', '.txt'):
        try:
            (lyrics_dir / f'{base}{ext}').unlink()
        except OSError:
            pass
    text, ext = (synced, '.lrc') if synced else (plain, '.txt')
    (lyrics_dir / f'{base}{ext}').write_text(text, encoding='utf-8')
    return text


class LyricsSearchThread(QThread):
    """'Search for Lyrics': every LRCLIB candidate for a track, unfiltered
    by duration (a live version's length won't match the studio one) but
    sorted closest-duration first, synced before plain. Emits a list of
    dicts: artist, title, album, duration, synced, plain."""
    results_ready = pyqtSignal(object)

    def __init__(self, artist, track_title, duration=0):
        super().__init__()
        self.artist = artist or ''
        self.track_title = track_title or ''
        self.duration = duration or 0

    def run(self):
        clean = LyricsFetchThread._clean
        seen, results = set(), []
        queries = [
            {'track_name': clean(self.track_title), 'artist_name': clean(self.artist)},
            {'q': f'{clean(self.artist)} {clean(self.track_title)}'.strip()},
            {'q': clean(self.track_title)},
        ]
        for params in queries:
            if not any(params.values()):
                continue
            try:
                found = LyricsFetchThread._fetch(
                    f'{LRCLIB_SEARCH}?{urllib.parse.urlencode(params)}')
            except Exception as e:
                print(f'Lyrics search error: {e}')
                continue
            for r in found or []:
                synced = r.get('syncedLyrics') or ''
                plain = r.get('plainLyrics') or ''
                key = (synced or plain).strip()
                if not key or key in seen:
                    continue
                seen.add(key)
                results.append({
                    'artist': r.get('artistName') or '',
                    'title': r.get('trackName') or '',
                    'album': r.get('albumName') or '',
                    'duration': r.get('duration') or 0,
                    'synced': synced, 'plain': plain,
                })
            if len(results) >= 10:
                break   # enough to choose from; skip the looser queries

        def rank(r):
            off = abs(r['duration'] - self.duration) if self.duration and r['duration'] else 9999
            return (off, not r['synced'])
        results.sort(key=rank)
        self.results_ready.emit(results[:40])
