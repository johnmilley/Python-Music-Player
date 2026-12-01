# Frameless-window chrome: invisible edge-resize grips, plus the draggable
# side-pane dividers (PaneDivider).
#
# The main window runs with Qt.FramelessWindowHint (no OS titlebar — it's
# moved by dragging the album art). Content runs edge to edge (just a 1px
# hairline outline, no padded margin); resizing is handled by eight
# invisible grip widgets floating over the window's edges and corners.
#
# Dragging/resizing goes through QWindow.startSystemMove()/startSystemResize()
# (Qt 5.15+), which hands control to the OS/window manager, so snapping,
# multi-monitor and Wayland all behave like a normal titled window even
# though decorations are off.

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QColor, QPainter
from PyQt5.QtWidgets import QWidget

GRIP_SIZE = 7     # thickness of the edge strips
CORNER_SIZE = 18  # corner squares — big enough to hit diagonals easily

_CURSOR_FOR_EDGES = {
    Qt.LeftEdge: Qt.SizeHorCursor,
    Qt.RightEdge: Qt.SizeHorCursor,
    Qt.TopEdge: Qt.SizeVerCursor,
    Qt.BottomEdge: Qt.SizeVerCursor,
    Qt.TopEdge | Qt.LeftEdge: Qt.SizeFDiagCursor,
    Qt.BottomEdge | Qt.RightEdge: Qt.SizeFDiagCursor,
    Qt.TopEdge | Qt.RightEdge: Qt.SizeBDiagCursor,
    Qt.BottomEdge | Qt.LeftEdge: Qt.SizeBDiagCursor,
}


class EdgeGrip(QWidget):
    """One invisible resize zone: paints nothing, just sets the resize
    cursor and hands the drag to the window manager on press."""

    def __init__(self, window, edges):
        super().__init__(window)
        self._window = window
        self.edges = edges
        self.setCursor(_CURSOR_FOR_EDGES[edges])

    def mousePressEvent(self, event):
        handle = self._window.windowHandle()
        if event.button() == Qt.LeftButton and handle is not None:
            handle.startSystemResize(self.edges)
            event.accept()
        else:
            super().mousePressEvent(event)


class WindowGrips:
    """Eight invisible resize grips floating over the window's edges.

    The grips are children of the main window itself, raised above the
    content, so edge clicks resize even where a pane runs right up to the
    window border — no layout margin, no visible strip. Corner grips are
    oversized squares so diagonal grabs are easy to hit. Call relayout() from the window's
    resizeEvent; disable while maximized/fullscreen.
    """

    def __init__(self, window):
        self._window = window
        self._grips = [EdgeGrip(window, edges) for edges in _CURSOR_FOR_EDGES]

    def relayout(self):
        w, h = self._window.width(), self._window.height()
        g, c = GRIP_SIZE, CORNER_SIZE
        rects = {
            Qt.TopEdge | Qt.LeftEdge: (0, 0, c, c),
            Qt.TopEdge: (c, 0, w - 2 * c, g),
            Qt.TopEdge | Qt.RightEdge: (w - c, 0, c, c),
            Qt.LeftEdge: (0, c, g, h - 2 * c),
            Qt.RightEdge: (w - g, c, g, h - 2 * c),
            Qt.BottomEdge | Qt.LeftEdge: (0, h - c, c, c),
            Qt.BottomEdge: (c, h - g, w - 2 * c, g),
            Qt.BottomEdge | Qt.RightEdge: (w - c, h - c, c, c),
        }
        for grip in self._grips:
            grip.setGeometry(*rects[grip.edges])
            grip.raise_()

    def set_enabled(self, enabled):
        for grip in self._grips:
            grip.setVisible(enabled)


class PaneDivider(QWidget):
    """Draggable boundary between a side pane and the art (App owns the
    geometry — see App._pane_drag). Invisible until hovered/dragged, then a
    thin accent line; double-click resets the pane to its default width.

    Signals carry the cursor's global x so the drag math is independent of
    the widget moving under the cursor as the window resizes."""

    drag_started = pyqtSignal(int)
    dragged = pyqtSignal(int)
    drag_finished = pyqtSignal()
    reset_requested = pyqtSignal()

    HIT_W = 7       # grab zone width
    LINE_W = 2      # hover/drag indicator

    def __init__(self, parent, line_offset):
        super().__init__(parent)
        # x of the indicator line within the grab zone: the zone sits mostly
        # over the art so it never covers the pane's scrollbar
        self._line_x = line_offset
        self._hover = False
        self._dragging = False
        self._color = QColor('orange')
        self.setCursor(Qt.SplitHCursor)
        self.setToolTip('Drag to resize · double-click to reset')
        self.hide()

    def set_color(self, color):
        self._color = QColor(color)
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        if self._hover or self._dragging:
            p = QPainter(self)
            p.fillRect(self._line_x, 0, self.LINE_W, self.height(), self._color)
            p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self.update()
            self.drag_started.emit(event.globalPos().x())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.dragged.emit(event.globalPos().x())
            event.accept()

    def mouseReleaseEvent(self, event):
        if self._dragging and event.button() == Qt.LeftButton:
            self._dragging = False
            self.update()
            self.drag_finished.emit()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.reset_requested.emit()
            event.accept()


# ── Flash-free move+resize on X11 ───────────────────────────────────
#
# Opening/closing the library pane moves the window's LEFT edge, a move
# and a resize at once. On X11 that isn't atomic with painting: Qt paints
# the new layout immediately, while the window manager applies the new
# geometry a moment later, so for a frame part of the window is drawn in
# the wrong place or not at all and you see a flash of what's underneath.
# apply_synced() runs the change with painting off, keeps the X server's
# stale pixels pinned to the edge that stays put (bit gravity), and only
# paints once the server's ConfigureNotify says the geometry is in place.

import ctypes
import ctypes.util

from PyQt5.QtCore import QAbstractNativeEventFilter, QCoreApplication, QTimer

GRAVITY_NORTH_WEST = 1
GRAVITY_NORTH_EAST = 3
_XCB_CW_BIT_GRAVITY = 16
_XCB_CONFIGURE_NOTIFY = 22
SYNC_TIMEOUT_MS = 120

_xcb = None  # (lib, connection), or False if unavailable


def _xcb_conn():
    global _xcb
    if _xcb is None:
        _xcb = False
        try:
            lib = ctypes.CDLL(ctypes.util.find_library('xcb') or 'libxcb.so.1')
            lib.xcb_connect.restype = ctypes.c_void_p
            lib.xcb_connect.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
            lib.xcb_connection_has_error.argtypes = [ctypes.c_void_p]
            lib.xcb_flush.argtypes = [ctypes.c_void_p]

            class _Cookie(ctypes.Structure):
                _fields_ = [('sequence', ctypes.c_uint)]
            lib.xcb_change_window_attributes.restype = _Cookie
            lib.xcb_change_window_attributes.argtypes = [
                ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_uint32)]
            conn = lib.xcb_connect(None, None)
            if conn and not lib.xcb_connection_has_error(conn):
                _xcb = (lib, conn)
        except Exception as e:
            print(f'LOG: xcb unavailable: {e}')
    return _xcb or None


def _set_bit_gravity(wid, gravity):
    xc = _xcb_conn()
    if xc is None:
        return
    lib, conn = xc
    val = (ctypes.c_uint32 * 1)(gravity)
    lib.xcb_change_window_attributes(conn, wid, _XCB_CW_BIT_GRAVITY, val)
    lib.xcb_flush(conn)


class _ConfigureFilter(QAbstractNativeEventFilter):
    def __init__(self, callback):
        super().__init__()
        self._callback = callback

    def nativeEventFilter(self, event_type, message):
        if event_type == b'xcb_generic_event_t' and message:
            ev = (ctypes.c_uint8 * 24).from_address(int(message))
            if ev[0] & 0x7f == _XCB_CONFIGURE_NOTIFY:
                win = int.from_bytes(bytes(ev[8:12]), 'little')
                width = int.from_bytes(bytes(ev[20:22]), 'little')
                self._callback(win, width)
        return False, 0


_pending = None  # the one in-flight sync: (filter, timer, finish)


# _NET_MOVERESIZE_WINDOW: ask the window manager to do the move+resize
# itself. KWin holds a window's new geometry back until the app has
# repainted only for resizes KWin initiates (the _NET_WM_SYNC_REQUEST
# handshake Qt supports) — a plain ConfigureWindow from the app shows the
# window at its new place with its OLD image for a frame. Set
# LP_DIRECT_GEOMETRY=1 to compare against Qt's own setGeometry.
_XCB_CLIENT_MESSAGE = 33
_atoms = {}


def _atom(name):
    if name not in _atoms:
        lib, conn = _xcb_conn()

        class _Cookie(ctypes.Structure):
            _fields_ = [('sequence', ctypes.c_uint)]
        lib.xcb_intern_atom.restype = _Cookie
        lib.xcb_intern_atom.argtypes = [ctypes.c_void_p, ctypes.c_uint8,
                                        ctypes.c_uint16, ctypes.c_char_p]
        lib.xcb_intern_atom_reply.restype = ctypes.POINTER(ctypes.c_uint8 * 12)
        lib.xcb_intern_atom_reply.argtypes = [ctypes.c_void_p, _Cookie, ctypes.c_void_p]
        b = name.encode()
        r = lib.xcb_intern_atom_reply(conn, lib.xcb_intern_atom(conn, 0, len(b), b), None)
        _atoms[name] = int.from_bytes(bytes(r.contents[8:12]), 'little')
        _free(r)
    return _atoms[name]


def _free(ptr):
    libc = ctypes.CDLL(None)
    libc.free.argtypes = [ctypes.c_void_p]
    libc.free(ctypes.cast(ptr, ctypes.c_void_p))


def _root_of(wid):
    lib, conn = _xcb_conn()

    class _Cookie(ctypes.Structure):
        _fields_ = [('sequence', ctypes.c_uint)]
    lib.xcb_query_tree.restype = _Cookie
    lib.xcb_query_tree.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    lib.xcb_query_tree_reply.restype = ctypes.POINTER(ctypes.c_uint8 * 12)
    lib.xcb_query_tree_reply.argtypes = [ctypes.c_void_p, _Cookie, ctypes.c_void_p]
    r = lib.xcb_query_tree_reply(conn, lib.xcb_query_tree(conn, wid), None)
    root = int.from_bytes(bytes(r.contents[8:12]), 'little')
    _free(r)
    return root


def _wm_move_resize(wid, x, y, w, h):
    """Send _NET_MOVERESIZE_WINDOW (source: pager, so it's honoured)."""
    lib, conn = _xcb_conn()
    ev = (ctypes.c_uint8 * 32)()
    ev[0] = _XCB_CLIENT_MESSAGE
    ev[1] = 32
    flags = (1 << 8) | (1 << 9) | (1 << 10) | (1 << 11) | (2 << 12)
    words = [wid, _atom('_NET_MOVERESIZE_WINDOW'), flags, x, y, w, h]
    for k, v in enumerate(words):
        ev[4 + 4 * k:8 + 4 * k] = list((v & 0xffffffff).to_bytes(4, 'little'))

    class _Cookie(ctypes.Structure):
        _fields_ = [('sequence', ctypes.c_uint)]
    lib.xcb_send_event.restype = _Cookie
    lib.xcb_send_event.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32,
                                   ctypes.c_uint32, ctypes.c_void_p]
    mask = (1 << 19) | (1 << 20)  # SubstructureNotify | SubstructureRedirect
    lib.xcb_send_event(conn, 0, _root_of(wid), mask, ev)
    lib.xcb_flush(conn)


def apply_synced(window, apply, keep_right=True, then=None):
    """Run apply(set_geometry) without a flash. apply makes its layout
    changes and hands the window's new QRect to set_geometry (instead of
    calling window.setGeometry). keep_right: the right edge stays put
    (the library pane), so stale pixels are pinned there. Plain
    apply(window.setGeometry) anywhere but Qt's xcb platform. then() runs
    once the new geometry is on screen (painting resumed)."""
    import os
    from PyQt5.QtWidgets import QApplication
    global _pending
    if _pending is not None:
        _pending[2]()  # finish the previous one first
    if QApplication.platformName() != 'xcb' or _xcb_conn() is None:
        apply(window.setGeometry)
        if then:
            then()
        return
    wid = int(window.winId())
    handle = window.windowHandle()
    dpr = handle.devicePixelRatio() if handle is not None else 1.0
    direct = os.environ.get('LP_DIRECT_GEOMETRY') == '1'
    want = {}

    def set_geometry(rect):
        want['rect'] = rect
        if rect == window.geometry():
            return
        if direct:
            window.setGeometry(rect)
        else:
            _wm_move_resize(wid, round(rect.x() * dpr), round(rect.y() * dpr),
                            round(rect.width() * dpr), round(rect.height() * dpr))

    _set_bit_gravity(wid, GRAVITY_NORTH_EAST if keep_right else GRAVITY_NORTH_WEST)
    window.setUpdatesEnabled(False)
    before = window.geometry()
    apply(set_geometry)
    rect = want.get('rect')
    if rect is None or rect == before:
        _set_bit_gravity(wid, GRAVITY_NORTH_WEST)
        window.setUpdatesEnabled(True)
        if then:
            then()
        return
    want_w = round(rect.width() * dpr)
    app = QCoreApplication.instance()

    def finish():
        global _pending
        if _pending is None or _pending[2] is not finish:
            return
        _pending = None
        timer.stop()
        app.removeNativeEventFilter(filt)
        _set_bit_gravity(wid, GRAVITY_NORTH_WEST)
        if window.geometry() != rect:
            window.setGeometry(rect)  # the WM didn't (fully) do it
        window.setUpdatesEnabled(True)
        window.repaint()
        if then:
            then()

    def on_configure(win, width):
        if win == wid and width == want_w:
            # Let Qt process this ConfigureNotify (resize + relayout)
            # before painting
            QTimer.singleShot(0, finish)

    filt = _ConfigureFilter(on_configure)
    timer = QTimer(window)
    timer.setSingleShot(True)
    timer.timeout.connect(finish)
    _pending = (filt, timer, finish)
    app.installNativeEventFilter(filt)
    timer.start(SYNC_TIMEOUT_MS)
