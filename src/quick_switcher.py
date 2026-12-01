# QuickSwitcher — Ctrl+K: a search box floating over the window that
# searches the library — Artists, Albums and Songs sections; type a few
# letters of any of them ("big pi", "numb"). Enter on an album opens it in
# the library pane's tracklist; on an artist, selects their folder in the
# tree; on a song, opens its album and plays it. Song names are audio
# filenames (track-number prefix stripped) — no tag parsing.
#
# The album list comes from media_server.LibraryCache — the same
# stale-while-revalidate folder walk the phone client uses (a folder is an
# album if it directly holds audio files). App warms it at startup on a
# background thread, so it's normally ready by the first Ctrl+K; if not,
# the box says so and fills in when the walk lands. Walking never happens
# on the UI thread — a big NAS library takes tens of seconds.

from PyQt5.QtWidgets import QFrame, QVBoxLayout, QLineEdit, QListWidget, QListWidgetItem
from PyQt5.QtCore import Qt, QThread, QEvent, pyqtSignal
from PyQt5.QtGui import QColor
import re

import bg_threads

MAX_ROWS = 200  # matches shown at once — typing narrows; keeps refilters instant


class _WalkThread(QThread):
    """Fetch the (possibly not yet walked) album list off the UI thread.
    Named albums_ready, not 'finished' — see bg_threads.retire()."""
    albums_ready = pyqtSignal(object)  # list of album dicts

    def __init__(self, cache, root):
        super().__init__()
        self._cache, self._root = cache, root

    def run(self):
        try:
            albums = self._cache.albums(self._root)
        except OSError:
            albums = []
        self.albums_ready.emit(albums)


def _score(query_words, haystack, words):
    """None if any query word is missing; otherwise higher = better.
    Word-start hits beat mid-word hits ('pi' → 'Pink' over 'Spiral')."""
    score = 0
    for q in query_words:
        if q not in haystack:
            return None
        score += 2 if any(w.startswith(q) for w in words) else 1
    return score


def _words(text):
    for ch in '/-_.()[],':
        text = text.replace(ch, ' ')
    return text.split()


_TRACK_PREFIX = re.compile(r'^\s*(\d{1,3}[\s.\-_]+)+(-\s*)?')


def _song_title(filename):
    """'03 - Comfortably Numb.flac' → 'Comfortably Numb' (filenames only —
    tags would mean parsing every file)."""
    stem = filename.rsplit('.', 1)[0]
    return _TRACK_PREFIX.sub('', stem).strip() or stem


class _Entry:
    __slots__ = ('kind', 'display', 'haystack', 'words', 'key', 'title_words')

    def __init__(self, kind, display, haystack, key, title_words=None):
        self.kind = kind            # 'artist' | 'album' | 'song'
        self.display = display
        self.haystack = haystack
        self.words = _words(haystack)
        self.key = key              # artist relpath | album id | (album id, file)
        self.title_words = title_words


# Section order and how many rows each gets while a query is typed
SECTIONS = (('artist', 'Artists', 8), ('album', 'Albums', 40), ('song', 'Songs', 60))


class QuickSwitcher(QFrame):
    album_chosen = pyqtSignal(str)        # album id (POSIX relpath under the root)
    artist_chosen = pyqtSignal(str)       # artist folder relpath
    song_chosen = pyqtSignal(str, str)    # album id, audio filename

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('quick-switcher')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._entries = {'artist': [], 'album': [], 'song': []}
        self._loaded = False
        self._thread = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)
        self.input = QLineEdit()
        self.input.setObjectName('quick-switcher-input')
        self.input.setPlaceholderText('Search artists, albums, songs…')
        self.input.textChanged.connect(self._refilter)
        self.input.installEventFilter(self)
        lay.addWidget(self.input)
        self.list = QListWidget()
        self.list.setObjectName('quick-switcher-list')
        self.list.setUniformItemSizes(True)
        self.list.setFocusPolicy(Qt.NoFocus)  # typing always stays in the box
        self.list.itemClicked.connect(self._choose)
        lay.addWidget(self.list, stretch=1)
        self._header_color = None
        self.hide()

    def set_header_color(self, color):
        self._header_color = QColor(color)

    # ── Data ────────────────────────────────────────────────────────

    def refresh(self, cache, root):
        """Fetch the album list in the background (warm-up at startup, and
        on every open — a cache hit returns at once and re-walks in the
        background when stale). One fetch at a time: a never-walked root
        would otherwise be walked twice in parallel."""
        if not root or (self._thread is not None and self._thread.isRunning()):
            return
        if self._thread is not None:
            bg_threads.retire(self._thread)
        self._thread = _WalkThread(cache, root)
        self._thread.albums_ready.connect(self.set_albums)
        self._thread.start()

    def set_albums(self, albums):
        """Album dicts from LibraryCache: 'name' (folder), 'parent' (path
        of the folder above — usually the artist), 'id', 'tracks' (audio
        filenames). Artists are the distinct parent folders."""
        artists, album_entries, songs = {}, [], []
        for a in albums:
            parent = a['parent']
            artist = parent.rsplit('/', 1)[-1]
            if parent and parent not in artists:
                artists[parent] = _Entry('artist', artist, parent.lower(), parent)
            display = f"{a['name']}  —  {artist}" if artist else a['name']
            album_entries.append(_Entry(
                'album', display, f"{parent} {a['name']}".lower(), a['id']))
            where = f"{artist} · {a['name']}" if artist else a['name']
            for f in a.get('tracks', ()):
                title = _song_title(f)
                songs.append(_Entry(
                    'song', f'{title}  —  {where}',
                    f"{parent} {a['name']} {title}".lower(), (a['id'], f),
                    title_words=_words(title.lower())))
        self._entries = {
            'artist': sorted(artists.values(), key=lambda e: e.display.lower()),
            'album': album_entries,
            'song': songs,
        }
        self._loaded = True
        if self.isVisible():
            self._refilter(self.input.text())

    # ── Show / hide ─────────────────────────────────────────────────

    def open(self):
        self.input.clear()
        self._refilter('')
        self.show()
        self.raise_()
        self.input.setFocus()

    def _reposition(self):
        """Centered near the top, as tall as its rows (capped)."""
        host = self.parentWidget().rect()
        w = min(host.width() - 24, 520)
        margins = self.layout().contentsMargins()
        rows_h = self.list.sizeHintForRow(0) * max(self.list.count(), 1) + 4
        h = (margins.top() + margins.bottom() + self.input.sizeHint().height()
             + self.layout().spacing() + rows_h)
        h = min(h, host.height() - 24, 380)
        self.setGeometry(host.x() + (host.width() - w) // 2, host.y() + 12, w, h)

    def contains_focus(self, widget):
        return widget is not None and (widget is self or self.isAncestorOf(widget))

    # ── Filtering / choosing ────────────────────────────────────────

    def _refilter(self, text):
        self.list.clear()
        if not self._loaded:
            self.list.addItem('Scanning library…')
            self._reposition()
            return
        query = text.lower().split()
        if not query:
            # Nothing typed: just the albums, as before
            self._add_rows([('album', None, self._entries['album'][:MAX_ROWS])])
            return
        sections = []
        for kind, label, cap in SECTIONS:
            scored = []
            for entry in self._entries[kind]:
                sc = _score(query, entry.haystack, entry.words)
                if sc is None:
                    continue
                if entry.title_words is not None:
                    # Songs: hits in the title itself rank first (a query
                    # naming the artist alone would match all their songs)
                    sc += sum(2 for q in query
                              if any(w.startswith(q) for w in entry.title_words))
                scored.append((-sc, entry.display.lower(), entry))
            if scored:
                scored.sort(key=lambda x: (x[0], x[1]))
                sections.append((kind, label, [e for _, _, e in scored[:cap]]))
        if not sections:
            self.list.addItem('No matches')
            self._reposition()
            return
        self._add_rows(sections)

    def _add_rows(self, sections):
        for kind, label, entries in sections:
            if label:
                head = QListWidgetItem(label.upper())
                head.setFlags(Qt.NoItemFlags)
                font = head.font()
                font.setBold(True)
                font.setPointSizeF(max(font.pointSizeF() - 1, 7))
                head.setFont(font)
                if self._header_color is not None:
                    head.setForeground(self._header_color)
                self.list.addItem(head)
            for entry in entries:
                item = QListWidgetItem(entry.display)
                item.setData(Qt.UserRole, (entry.kind, entry.key))
                self.list.addItem(item)
        self._move_to_first()
        self._reposition()

    def _selectable(self, row):
        item = self.list.item(row)
        return item is not None and item.data(Qt.UserRole) is not None

    def _move_to_first(self):
        for row in range(self.list.count()):
            if self._selectable(row):
                self.list.setCurrentRow(row)
                return

    def _choose(self, item=None):
        item = item or self.list.currentItem()
        data = item.data(Qt.UserRole) if item else None
        if data is None:
            return
        kind, key = data
        self.hide()
        if kind == 'artist':
            self.artist_chosen.emit(key)
        elif kind == 'song':
            self.song_chosen.emit(key[0], key[1])
        else:
            self.album_chosen.emit(key)

    def _move(self, delta):
        """Move the selection, skipping section headers."""
        row = self.list.currentRow()
        step = 1 if delta > 0 else -1
        target = row
        remaining = abs(delta)
        r = row
        while remaining and 0 <= r + step < self.list.count():
            r += step
            if self._selectable(r):
                target = r
                remaining -= 1
        if target != row:
            self.list.setCurrentRow(target)

    def eventFilter(self, obj, event):
        if obj is self.input and event.type() == QEvent.KeyPress:
            key, ctrl = event.key(), event.modifiers() & Qt.ControlModifier
            if key == Qt.Key_Escape:
                self.hide()
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._choose()
                return True
            if key == Qt.Key_Down or (ctrl and key in (Qt.Key_J, Qt.Key_N)):
                self._move(1)
                return True
            if key == Qt.Key_Up or (ctrl and key in (Qt.Key_K, Qt.Key_P)):
                self._move(-1)
                return True
            if key in (Qt.Key_PageDown, Qt.Key_PageUp):
                self._move(10 if key == Qt.Key_PageDown else -10)
                return True
        return super().eventFilter(obj, event)
