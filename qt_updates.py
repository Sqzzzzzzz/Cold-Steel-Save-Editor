"""Background release checks and the editor's download/restart interaction."""

from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import suppress
from threading import Event, Thread

from PySide6.QtCore import QObject, QTimer, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QProgressDialog, QVBoxLayout,
)

from github_updates import LATEST_URL, RELEASES, UpdateCancelled, check_for_update, release_notes
from qt_hud_widgets import HudButton, HudCheckBox
from version import VERSION
from windows_update import can_install, prepare_update


def _check_release(result):
    # A slow DNS lookup must not keep the editor alive after its window closes.
    try:
        result.set_result(check_for_update(VERSION))
    except Exception as exc:
        result.set_exception(exc)


class UpdateDialog(QDialog):
    def __init__(self, window, release, installable):
        super().__init__(window)
        t = window.msg
        self.setObjectName("updateDialog")
        self.setWindowTitle(t("Обновление редактора", "Editor update"))
        self.setStyleSheet(window.styleSheet())
        self.resize(610, 415)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        self.heading = QLabel(t(f"Что нового в версии {release.version}", f"What's new in {release.version}"))
        self.heading.setObjectName("reviewHeading")
        layout.addWidget(self.heading)
        layout.addWidget(QLabel(t(f"Установлена версия {VERSION}", f"Installed version {VERSION}")))
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setAccessibleName(self.heading.text())
        self.notes.setPlainText(release_notes(release.notes, window.language) or
                                t("Для этого выпуска нет описания.", "No release notes are available."))
        layout.addWidget(self.notes, 1)
        if installable:
            info = QLabel(t("Редактор скачает обновление с GitHub, проверит его и перезапустится.",
                            "The editor will download the update from GitHub, verify it and restart."))
            info.setWordWrap(True)
            layout.addWidget(info)
        actions = QHBoxLayout()
        actions.addStretch()
        self.later = HudButton(t("Позже", "Later"))
        self.later.setFixedSize(126, 46)
        self.later.setDefault(True)
        self.later.clicked.connect(self.reject)
        actions.addWidget(self.later)
        self.proceed = HudButton(t("Обновить и перезапустить", "Update and restart") if installable else
                                 t("Открыть на GitHub", "Open on GitHub"))
        self.proceed.setFixedSize(242, 46)
        self.proceed.setProperty("role", "primary")
        self.proceed.clicked.connect(self.accept)
        actions.addWidget(self.proceed)
        layout.addLayout(actions)


class UpdateController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cs1-update")
        self.poll = QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self._tick)
        self.job = None
        self.dialog = None
        self.cancelled = Event()
        self.progress = 0
        self.close_requested = False

    def add_controls(self, layout, button):
        self.button = button
        self.automatic = HudCheckBox()
        self.automatic.setChecked(self.window.core.profile.value("updates/automatic", True, type=bool))
        self.automatic.setVisible(can_install())
        self.automatic.toggled.connect(self._set_automatic)
        layout.addWidget(self.automatic)

    def _set_automatic(self, enabled):
        self.window.core.profile.setValue("updates/automatic", enabled)
        self.window.core.profile.sync()

    def retranslate(self):
        t = self.window.msg
        self.automatic.setText(t("Проверять обновления при запуске", "Check for updates at startup"))
        self.button.setText(t("Идёт проверка…", "Checking…") if self.job else
                            t("Проверить обновления", "Check for updates"))

    def check_at_startup(self):
        if can_install() and self.automatic.isChecked():
            self.check(automatic=True)

    def check(self, *, automatic=False):
        if self.job is not None or self.window._close_after_work:
            return
        self.silent = automatic
        self.job = Future()
        Thread(target=_check_release, args=(self.job,), name="cs1-check", daemon=True).start()
        self.button.setEnabled(False)
        self.retranslate()
        self.poll.start()

    @property
    def downloading(self):
        return self.dialog is not None

    def cancel_download(self, *, close=False):
        self.close_requested |= close
        self.cancelled.set()

    def _tick(self):
        # setValue can reopen a cancelled progress dialog during a slow network read.
        if self.downloading and not self.cancelled.is_set():
            self.dialog.setValue(self.progress)
        if not self.job.done():
            return
        if not self.downloading and (self.window.scan_thread is not None or self.window._file_job is not None
                                     or self.window._close_after_work or QApplication.activeModalWidget()):
            return
        self.poll.stop()
        job, self.job = self.job, None
        self.button.setEnabled(True)
        self.retranslate()
        if self.downloading:
            self._download_finished(job)
            return
        if self.silent and not self.automatic.isChecked():
            return
        t = self.window.msg
        try:
            release = job.result()
        except Exception:
            if not self.silent:
                self._offer_website(t("Не удалось проверить обновления. Проверьте подключение к интернету.",
                                      "Could not check for updates. Check your internet connection."))
            return
        if release is None:
            if not self.silent:
                self.window.show_toast(f"Установлена актуальная версия {VERSION}.", f"Version {VERSION} is up to date.")
            return
        self._offer_update(release)

    def _offer_website(self, reason):
        t = self.window.msg
        answer = QMessageBox.question(
            self.window, t("Обновления", "Updates"),
            reason + t("\n\nОткрыть страницу релиза на GitHub?", "\n\nOpen the release page on GitHub?"),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            QDesktopServices.openUrl(QUrl(LATEST_URL))

    def _ready(self):
        w = self.window
        return (w._file_job is None and w.scan_thread is None and not w._close_after_work
                and not (w.core.save and w.core.save.changed) and not w.has_pending_quantity())

    def _offer_update(self, release):
        installable = can_install()
        if installable and not self._ready():
            self.window.show_toast(
                f"Доступна версия {release.version}. Завершите правки и проверьте обновления в «Инструментах».",
                f"Version {release.version} is available. Finish your edits, then check for updates in Tools.",
            )
            return
        dialog = UpdateDialog(self.window, release, installable)
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted:
                return
        finally:
            dialog.deleteLater()
        if not installable:
            QDesktopServices.openUrl(QUrl(f"{RELEASES}/tag/v{release.version}"))
        elif self._ready():
            self._download(release)

    def _download(self, release):
        t = self.window.msg
        self.progress = 0
        self.cancelled.clear()
        self.close_requested = False
        self.dialog = QProgressDialog(t("Загрузка и проверка обновления…", "Downloading and verifying the update…"),
                                      t("Отмена", "Cancel"), 0, 100, self.window)
        self.dialog.setWindowTitle(t(f"Обновление до {release.version}", f"Updating to {release.version}"))
        self.dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.dialog.setMinimumWidth(390)
        self.dialog.setAutoClose(False)
        self.dialog.setAutoReset(False)
        self.dialog.canceled.connect(self.cancel_download)
        self.dialog.show()
        self.button.setEnabled(False)
        self.job = self.pool.submit(prepare_update, release, self.window.language,
                                    self._progress, self.cancelled.is_set)
        self.poll.start()

    def _progress(self, received, total):
        self.progress = int(95 * received / total)

    def _download_finished(self, job):
        self.dialog.hide()
        self.dialog.deleteLater()
        self.dialog = None
        t = self.window.msg
        if self.cancelled.is_set():
            if not job.exception():
                with suppress(OSError):
                    job.result().cancel()
            if self.close_requested:
                self.window.close()
            return
        try:
            pending = job.result()
        except UpdateCancelled:
            return
        except Exception:
            self._offer_website(t("Не удалось подготовить обновление. Проверьте сеть и доступ к папке редактора.",
                                  "Could not prepare the update. Check your connection and folder permissions."))
            return
        if not self._ready() or not self.window.close():
            pending.cancel()
            return
        try:
            pending.commit()
        except OSError:
            pending.cancel()
            QMessageBox.warning(None, t("Обновление", "Update"),
                                t("Не удалось запустить обновление. Откройте редактор снова.",
                                  "Could not start the update. Reopen the editor."))

    def shutdown(self):
        self.poll.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
