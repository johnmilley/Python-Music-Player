# ffmpeg_setup — get ffmpeg on demand.
#
# lp plays MP3/FLAC/WAV/AIFF/Ogg itself; everything else (m4a, Opus, WMA,
# APE, WavPack, DSD, cue-sheet tracks) and cue splitting need ffmpeg. It's
# found on PATH when installed (most Linux systems), otherwise
# ensure_ffmpeg() offers a one-time download of a static build into lp's
# data folder (audio_formats.install_ffmpeg).

from PyQt5.QtCore import QThread, pyqtSignal, QEventLoop
from PyQt5.QtWidgets import QMessageBox, QProgressDialog

import audio_formats


class _InstallThread(QThread):
    progress = pyqtSignal(int, int)     # bytes done, total (0 = unknown)
    install_done = pyqtSignal(str)      # '' on success, else the error

    def __init__(self):
        super().__init__()
        self.cancel = False

    def run(self):
        try:
            audio_formats.install_ffmpeg(
                progress=lambda d, t: self.progress.emit(d, t),
                cancelled=lambda: self.cancel)
            self.install_done.emit('')
        except Exception as e:
            self.install_done.emit(str(e) or type(e).__name__)


def ensure_ffmpeg(parent, why, style=''):
    """True if ffmpeg is available — asking to download it first if not.
    `why` finishes the sentence 'lp needs ffmpeg to …'."""
    if audio_formats.find_ffmpeg():
        return True
    url = audio_formats.ffmpeg_download_url()
    box = QMessageBox(parent)
    box.setStyleSheet(style)
    box.setWindowTitle('ffmpeg needed')
    box.setIcon(QMessageBox.Question)
    if url is None:
        box.setText(f'lp needs ffmpeg to {why}.')
        box.setInformativeText(
            'Install ffmpeg with your system\'s package manager, then try '
            'again.')
        box.setStandardButtons(QMessageBox.Ok)
        box.exec_()
        return False
    box.setText(f'lp needs ffmpeg to {why}.')
    box.setInformativeText(
        'ffmpeg is a free audio tool. lp can download it now (about '
        '40–100 MB, one time) and keep it in its own data folder.\n\n'
        f'From: {url.split("/")[2]}')
    dl = box.addButton('Download ffmpeg', QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(dl)
    box.exec_()
    if box.clickedButton() is not dl:
        return False

    prog = QProgressDialog('Downloading ffmpeg…', 'Cancel', 0, 0, parent)
    prog.setStyleSheet(style)
    prog.setWindowTitle('ffmpeg')
    prog.setMinimumDuration(0)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    thread = _InstallThread()
    loop = QEventLoop()
    result = {}

    def on_progress(done, total):
        mb = done / 1e6
        if total:
            prog.setMaximum(100)
            prog.setValue(int(done * 100 / total))
            prog.setLabelText(f'Downloading ffmpeg… {mb:.0f} of '
                              f'{total / 1e6:.0f} MB')
        else:
            prog.setLabelText(f'Downloading ffmpeg… {mb:.0f} MB')

    def on_done(err):
        result['err'] = err
        loop.quit()

    def on_cancel():
        thread.cancel = True
        prog.setLabelText('Cancelling…')

    thread.progress.connect(on_progress)
    thread.install_done.connect(on_done)
    prog.canceled.connect(on_cancel)
    thread.start()
    prog.show()
    loop.exec_()
    thread.wait()
    prog.close()
    err = result.get('err', '')
    if err and not thread.cancel:
        QMessageBox.warning(parent, 'ffmpeg',
                            f'Couldn\'t install ffmpeg:\n{err}')
    return not err and audio_formats.find_ffmpeg() is not None
