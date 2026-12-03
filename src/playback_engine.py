# playback_engine — just_playback behind a guard.
#
# Player (and App's podcast/seek code) use `player.playback` exactly as
# they used just_playback.Playback: load_file / play / pause / resume /
# stop / seek / set_volume, curr_pos / playing / active / duration. This
# wrapper keeps that API but never hands miniaudio a file it can't decode
# (that aborts the whole process — see audio_formats): a non-native file
# or a cue track is first materialized to a cached FLAC on a background
# thread. Until it's ready the engine *acts* loaded — play/pause/seek/
# volume requests are remembered and applied the moment the decode lands —
# so callers don't need to know a decode is happening.
#
# Errors surface as signals: ffmpeg_missing(path) (App offers the
# download, then replays) and failed(message).

from PyQt5.QtCore import QObject, QThread, pyqtSignal

from just_playback import Playback

import audio_formats
import bg_threads


class _MaterializeThread(QThread):
    # (token, real path | '', error kind: '' | 'missing' | 'error', message)
    done = pyqtSignal(int, str, str, str)

    def __init__(self, token, path):
        super().__init__()
        self.token = token
        self.path = path

    def run(self):
        try:
            out = audio_formats.materialize(self.path)
            self.done.emit(self.token, out, '', '')
        except audio_formats.FFmpegMissing as e:
            self.done.emit(self.token, '', 'missing', str(e))
        except Exception as e:
            self.done.emit(self.token, '', 'error', str(e))


class PlaybackEngine(QObject):
    loading_changed = pyqtSignal(bool)
    ffmpeg_missing = pyqtSignal(str)   # the path that needed it
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pb = Playback()
        self._token = 0
        self._pending = None        # path being materialized for playback
        self._thread = None
        self._prefetch_thread = None
        self._want_play = False
        self._want_seek = 0.0
        self._volume = None

    # ── State (just_playback-compatible) ─────────────────────────────

    @property
    def loading(self):
        return self._pending is not None

    @property
    def active(self):
        return self.loading or self._pb.active

    @property
    def playing(self):
        return self._want_play if self.loading else self._pb.playing

    @property
    def curr_pos(self):
        return self._want_seek if self.loading else self._pb.curr_pos

    @property
    def duration(self):
        return 0 if self.loading else self._pb.duration

    # ── Commands ─────────────────────────────────────────────────────

    def load_file(self, path):
        """Load `path` (a music file, cue track or podcast episode).
        Native files load synchronously as before; anything else loads
        once its decode lands (instantly if already cached)."""
        self._cancel_pending()
        path = str(path)
        if audio_formats.needs_materialize(path):
            real = audio_formats.cached(path)
            if real is None:
                if self._pb.active:
                    self._pb.stop()
                self._start_materialize(path)
                return
            path = real
        self._pb.load_file(path)

    def play(self):
        if self.loading:
            self._want_play = True
        else:
            self._pb.play()

    def pause(self):
        if self.loading:
            self._want_play = False
        else:
            self._pb.pause()

    def resume(self):
        if self.loading:
            self._want_play = True
        else:
            self._pb.resume()

    def stop(self):
        self._cancel_pending()
        if self._pb.active:
            self._pb.stop()

    def seek(self, seconds):
        if self.loading:
            self._want_seek = max(0.0, float(seconds))
        else:
            self._pb.seek(seconds)

    def set_volume(self, volume):
        self._volume = volume
        if not self.loading and self._pb.active:
            self._pb.set_volume(volume)

    def prefetch(self, path):
        """Decode `path` into the cache in the background (the next track),
        so it starts without a wait. No-op for native or cached files."""
        path = str(path)
        if (not audio_formats.needs_materialize(path)
                or audio_formats.cached(path)
                or audio_formats.find_ffmpeg() is None):
            return
        old = self._prefetch_thread
        if old is not None and old.isRunning():
            return               # one at a time; the next play catches up
        t = _MaterializeThread(-1, path)
        self._prefetch_thread = t
        t.start()

    # ── Internals ────────────────────────────────────────────────────

    def _start_materialize(self, path):
        self._token += 1
        self._pending = path
        self._want_play = False
        self._want_seek = 0.0
        t = _MaterializeThread(self._token, path)
        t.done.connect(self._on_materialized)
        self._thread = t
        t.start()
        self.loading_changed.emit(True)

    def _cancel_pending(self):
        if self._thread is not None:
            try:
                self._thread.done.disconnect(self._on_materialized)
            except TypeError:
                pass
            # A superseded decode keeps going (it still fills the cache);
            # never drop a running QThread — see bg_threads
            bg_threads.retire(self._thread)
            self._thread = None
        if self._pending is not None:
            self._pending = None
            self.loading_changed.emit(False)

    def _on_materialized(self, token, real, err, message):
        if token != self._token or self._pending is None:
            return
        path = self._pending
        self._pending = None
        self._thread = None
        self.loading_changed.emit(False)
        if err == 'missing':
            self.ffmpeg_missing.emit(path)
            return
        if err:
            self.failed.emit(message)
            return
        try:
            self._pb.load_file(real)
            # just_playback needs play() before seek()/pause() work
            self._pb.play()
            if self._volume is not None:
                self._pb.set_volume(self._volume)
            if self._want_seek > 0:
                self._pb.seek(self._want_seek)
            if not self._want_play:
                self._pb.pause()
        except Exception as e:
            self.failed.emit(str(e))
