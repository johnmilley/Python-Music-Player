# cue_split_dialog — the desktop flow around cue.split_image():
# confirm → split (progress, cancellable) → move favourites of the cue
# tracks over to the new files → ask what to do with the big original
# (Move to Trash / Delete / Keep).

import os

from PyQt5.QtCore import QThread, pyqtSignal, QEventLoop, QFile
from PyQt5.QtWidgets import QMessageBox, QProgressDialog

import audio_formats
import cue
from ffmpeg_setup import ensure_ffmpeg


class _SplitThread(QThread):
    progress = pyqtSignal(int, int)   # tracks done, total
    split_done = pyqtSignal(str)      # '' on success, else the error

    def __init__(self, jobs):
        super().__init__()
        self.jobs = jobs              # [(CueImage, plan)]
        self.cancel = False

    def run(self):
        total = sum(len(plan) for _, plan in self.jobs)
        base = 0
        done_jobs = []
        try:
            for image, plan in self.jobs:
                cue.split_image(
                    image, plan,
                    progress=lambda i, _n, b=base: self.progress.emit(b + i, total),
                    cancelled=lambda: self.cancel)
                done_jobs.append(plan)
                base += len(plan)
            self.split_done.emit('')
        except Exception as e:
            # Don't leave a half-split album: earlier images' files go too
            for plan in done_jobs:
                for _, _, out in plan:
                    try:
                        os.unlink(out)
                    except OSError:
                        pass
            self.split_done.emit('cancelled' if self.cancel
                                 else (str(e) or type(e).__name__))


def _human(nbytes):
    for unit in ('bytes', 'KB', 'MB', 'GB'):
        if nbytes < 1024 or unit == 'GB':
            return (f'{nbytes:.0f} {unit}' if unit == 'bytes'
                    else f'{nbytes:.1f} {unit}')
        nbytes /= 1024


def split_album(parent, album, fav_store=None, style=''):
    """Run the whole flow for `album` (an Album with cue_images). Returns
    True if the folder changed (tracks written) — the caller relists it."""
    images = list(getattr(album, 'cue_images', None) or [])
    if not images:
        return False
    if not ensure_ffmpeg(parent, 'split this album into tracks', style):
        return False

    # One numbering across the folder's images, matching the listing
    jobs, number = [], 1
    for img in images:
        plan = cue.split_plan(img, first_number=number)
        jobs.append((img, plan))
        number += len(plan)
    total = number - 1
    clashes = [out for _, plan in jobs for _, _, out in plan
               if os.path.exists(out)]
    if clashes:
        QMessageBox.warning(
            parent, 'Split into Tracks',
            'These files already exist, so nothing was split:\n\n'
            + '\n'.join(os.path.basename(p) for p in clashes[:8])
            + ('\n…' if len(clashes) > 8 else ''))
        return False

    box = QMessageBox(parent)
    box.setStyleSheet(style)
    box.setWindowTitle('Split into Tracks')
    box.setIcon(QMessageBox.Question)
    box.setText(f'Split this album into {total} separate FLAC files?')
    first = os.path.basename(jobs[0][1][0][2])
    box.setInformativeText(
        f'They are written next to the original, named like "{first}", '
        'and tagged from the cue sheet. Nothing is re-compressed lossily. '
        'You decide what to do with the original afterwards.')
    go = box.addButton('Split', QMessageBox.AcceptRole)
    box.addButton(QMessageBox.Cancel)
    box.setDefaultButton(go)
    box.exec_()
    if box.clickedButton() is not go:
        return False

    prog = QProgressDialog('Splitting…', 'Cancel', 0, total, parent)
    prog.setStyleSheet(style)
    prog.setWindowTitle('Split into Tracks')
    prog.setMinimumDuration(0)
    prog.setAutoClose(False)
    prog.setAutoReset(False)
    thread = _SplitThread(jobs)
    loop = QEventLoop()
    result = {}

    def on_progress(done, n):
        prog.setValue(done)
        prog.setLabelText(f'Splitting… {done} of {n} tracks')

    def on_done(err):
        result['err'] = err
        loop.quit()

    def on_cancel():
        thread.cancel = True
        prog.setLabelText('Cancelling…')

    thread.progress.connect(on_progress)
    thread.split_done.connect(on_done)
    prog.canceled.connect(on_cancel)
    thread.start()
    prog.show()
    loop.exec_()
    thread.wait()
    prog.close()
    err = result.get('err', '')
    if err:
        if err != 'cancelled':
            QMessageBox.warning(parent, 'Split into Tracks',
                                f'The split failed, nothing was changed:\n{err}')
        return False

    # Favourites / playlist entries of the cue tracks follow to the files
    if fav_store is not None:
        mapping = {}
        for img, plan in jobs:
            for ct, _n, out in plan:
                old = audio_formats.make_cue_path(img.file_path, ct.start,
                                                  ct.end)
                mapping[old] = (out, os.path.basename(out))
        fav_store.replace_paths(mapping)

    _offer_remove_originals(parent, [img.file_path for img, _ in jobs],
                            total, style)
    return True


def _offer_remove_originals(parent, files, total, style):
    size = 0
    for f in files:
        try:
            size += os.path.getsize(f)
        except OSError:
            pass
    names = '\n'.join(os.path.basename(f) for f in files)
    box = QMessageBox(parent)
    box.setStyleSheet(style)
    box.setWindowTitle('Split into Tracks')
    box.setIcon(QMessageBox.Information)
    box.setText(f'Done: {total} tracks written.')
    box.setInformativeText(
        f'Remove the original {"file" if len(files) == 1 else "files"} '
        f'to free {_human(size)}?\n\n{names}\n\n'
        'The cue sheet is kept either way.')
    trash = box.addButton('Move to Trash', QMessageBox.AcceptRole)
    delete = box.addButton('Delete', QMessageBox.DestructiveRole)
    keep = box.addButton('Keep', QMessageBox.RejectRole)
    box.setDefaultButton(trash)
    box.exec_()
    clicked = box.clickedButton()
    if clicked is keep or clicked is None:
        return
    failed = []
    for f in files:
        if clicked is trash:
            ok, _ = QFile.moveToTrash(f)
            if not ok:
                failed.append(f)
        else:
            try:
                os.unlink(f)
            except OSError:
                failed.append(f)
    if not failed:
        return
    if clicked is trash:
        again = QMessageBox.question(
            parent, 'Split into Tracks',
            'This drive has no trash. Delete the original permanently '
            'instead?\n\n' + '\n'.join(os.path.basename(f) for f in failed),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if again != QMessageBox.Yes:
            return
        still = []
        for f in failed:
            try:
                os.unlink(f)
            except OSError:
                still.append(f)
        failed = still
    if failed:
        QMessageBox.warning(parent, 'Split into Tracks',
                            "Couldn't remove:\n" + '\n'.join(failed))
