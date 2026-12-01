# Lyrics search picker — shown by App when "Search for Lyrics" (lyrics pane
# right-click) finds more than one candidate. A list of LRCLIB results
# (artist — title · album · length · synced/plain) beside a preview of the
# selected one; "Use These Lyrics" (or double-click / Enter) returns it.

from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QListWidget,
    QListWidgetItem, QTextBrowser, QDialogButtonBox, QLabel)
from PyQt5.QtCore import Qt

import theme
from lyrics_widget import parse_lrc


def _fmt_len(seconds):
    seconds = int(seconds or 0)
    return f'{seconds // 60}:{seconds % 60:02d}' if seconds else '?:??'


def _preview_text(result):
    if result['synced']:
        lines = parse_lrc(result['synced']) or []
        return '\n'.join(t for _, t in lines)
    return result['plain']


class LyricsSearchDialog(QDialog):
    def __init__(self, results, track, t, fs, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Search for Lyrics')
        self.resize(760, 460)
        self._results = results

        lay = QVBoxLayout(self)
        length = getattr(track, 'length', 0)
        head = QLabel(f'{len(results)} matches for “{track.title}” — '
                      f'{track.artist}  ({_fmt_len(length)}). '
                      'Closest length first.')
        head.setWordWrap(True)
        lay.addWidget(head)

        row = QHBoxLayout()
        self.list = QListWidget()
        for r in results:
            kind = 'synced' if r['synced'] else 'plain'
            text = (f"{r['artist']} — {r['title']}\n"
                    f"{r['album'] or '—'}  ·  {_fmt_len(r['duration'])}  ·  {kind}")
            item = QListWidgetItem(text)
            item.setToolTip(text)
            self.list.addItem(item)
        self.list.currentRowChanged.connect(self._show_preview)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        row.addWidget(self.list, stretch=1)
        self.preview = QTextBrowser()
        row.addWidget(self.preview, stretch=1)
        lay.addLayout(row, stretch=1)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('Use These Lyrics')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self.setStyleSheet(theme.dialog_qss(t, fs) + f"""
            QListWidget, QTextBrowser {{
                background-color: {t['bg_elevated']};
                color: {t['fg']};
                border: 1px solid {t['hairline']};
                font-family: {theme.FONT};
                font-size: {fs}pt;
            }}
            QListWidget::item {{ padding: 5px 6px; }}
            QListWidget::item:selected {{
                background-color: {t['accent']};
                color: {t['accent_fg']};
            }}
            {theme.minimal_scrollbar_qss(t)}
        """)
        self.list.setCurrentRow(0)
        self.list.setFocus()

    def _show_preview(self, row):
        if 0 <= row < len(self._results):
            self.preview.setPlainText(_preview_text(self._results[row]))

    def chosen(self):
        row = self.list.currentRow()
        return self._results[row] if 0 <= row < len(self._results) else None
