"""Exercise the real Tools controls and restart handoff with an offline release."""

from pathlib import Path
from threading import Event, current_thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PySide6.QtCore import QSettings
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QMessageBox, QPushButton

from github_updates import RELEASES, UpdateCancelled, UpdateError
from qt_backend import ScanResult
from qt_updates import UpdateDialog
from test_cs1 import POTION
from test_preview import WindowTestCase
from version import VERSION


class UpdateWindowTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.enterContext(patch("qt_updates.can_install", return_value=True))
        notes = "## What's new\n\n- English changes\n\n## Что нового\n\n- Правки\n\n## Installation\n\ninstall"
        release = SimpleNamespace(version="9.0.0", notes=notes)
        self.check = self.enterContext(patch("qt_updates.check_for_update", return_value=release))
        self.prepare = self.enterContext(patch("qt_updates.prepare_update"))
        question = patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No)
        self.website = self.enterContext(question)
        self.show_window(ScanResult(Path(self.directory.name), (), {0: POTION}))
        self.window.navigate_section("tools")
        self.updates = self.window.updates
        self.button = self.window.tool_btns["Проверить обновления"]
        self.prompts = []
        self.choice = QDialog.DialogCode.Rejected

        def choose(box):
            self.prompts.append(SimpleNamespace(
                title=box.heading.text(), changes=box.notes.toPlainText(), read_only=box.notes.isReadOnly(),
                proceed=box.proceed.text(), later=box.later.text(), downloads=self.prepare.call_count,
            ))
            return self.choice

        self.enterContext(patch.object(UpdateDialog, "exec", new=choose))

    def wait_until(self, condition):
        for _ in range(200):
            QTest.qWait(15)
            if condition():
                return
        self.fail("Update did not reach the expected state.")

    def wait_finished(self):
        self.wait_until(lambda: self.updates.job is None)
        self.assertTrue(self.button.isEnabled())

    def test_startup_preference_and_manual_retry(self):
        self.assertTrue(self.updates.automatic.isChecked())
        self.check.side_effect = [UpdateError(), UpdateError(), None]
        self.updates.check_at_startup()
        self.wait_finished()
        self.website.assert_not_called()
        self.updates.automatic.click()
        profile = QSettings(self.core.profile.fileName(), QSettings.Format.IniFormat)
        self.assertFalse(profile.value("updates/automatic", True, type=bool))
        self.updates.check_at_startup()
        self.check.assert_called_once_with(VERSION)
        self.button.click()
        self.wait_finished()
        self.website.assert_called_once()
        self.window.lang.setCurrentIndex(1)
        self.assertEqual(self.button.text(), "Check for updates")
        self.button.click()
        self.wait_finished()
        self.assertIn(VERSION, self.window.notice.text())
        self.prepare.assert_not_called()

    def test_slow_check_does_not_hold_the_editor_open(self):
        started, release = Event(), Event()
        workers = []

        def slow_check(version):
            workers.append(current_thread())
            started.set()
            release.wait(5)

        self.check.side_effect = slow_check
        try:
            self.updates.check_at_startup()
            self.assertTrue(started.wait(1))
            self.assertFalse(self.button.isEnabled())
            self.assertTrue(self.window.close())
            self.assertTrue(workers[0].daemon)
        finally:
            release.set()

    def test_source_build_offers_manual_download_only(self):
        self.choice = QDialog.DialogCode.Accepted
        with patch("qt_updates.can_install", return_value=False), patch.object(QDesktopServices, "openUrl") as open_url:
            self.updates.check_at_startup()
            self.check.assert_not_called()
            self.button.click()
            self.wait_finished()
        self.assertEqual(self.prompts[0].proceed, "Открыть на GitHub")
        open_url.assert_called_once()
        self.assertEqual(open_url.call_args.args[0].toString(), f"{RELEASES}/tag/v9.0.0")
        self.prepare.assert_not_called()

    def test_pending_quantity_and_applied_edits_defer_restart(self):
        self.window.show_item(0)
        self.window.qty.setValue(12)
        self.assertTrue(self.window.has_pending_quantity())
        self.updates.check_at_startup()
        self.wait_finished()
        self.assertEqual(self.window.qty.value(), 12)
        self.window.apply_btn.click()
        self.assertTrue(self.core.save.changed)
        self.assertFalse(self.window.has_pending_quantity())
        self.button.click()
        self.wait_finished()
        self.assertEqual(self.core.quantity(0), 12)
        self.assertFalse(self.prompts)
        self.prepare.assert_not_called()

    def test_changes_are_shown_in_the_current_language_before_download(self):
        self.updates.check_at_startup()
        self.wait_finished()
        self.window.lang.setCurrentIndex(1)
        self.button.click()
        self.wait_finished()
        russian, english = self.prompts
        for prompt in self.prompts:
            self.assertIn("9.0.0", prompt.title)
            self.assertTrue(prompt.read_only)
            self.assertNotIn("install", prompt.changes)
            self.assertEqual(prompt.downloads, 0)
        self.assertIn("Правки", russian.changes)
        self.assertNotIn("English changes", russian.changes)
        self.assertEqual(russian.later, "Позже")
        self.assertIn("English changes", english.changes)
        self.assertNotIn("Правки", english.changes)
        self.assertEqual(english.later, "Later")
        self.prepare.assert_not_called()

    def test_retry_after_failed_download_then_restart_only_after_close(self):
        self.choice = QDialog.DialogCode.Accepted
        self.prepare.side_effect = UpdateError()
        self.button.click()
        self.wait_finished()
        self.assertEqual(self.prompts[0].downloads, 0)
        self.assertIn("Правки", self.prompts[0].changes)
        self.website.assert_called_once()
        self.assertTrue(self.window.isVisible())
        self.prepare.side_effect = None
        visible_on_commit = []
        pending = self.prepare.return_value
        pending.commit.side_effect = lambda: visible_on_commit.append(self.window.isVisible())
        self.button.click()
        self.wait_finished()
        pending.cancel.assert_not_called()
        self.assertEqual(visible_on_commit, [False])

    def test_cancel_download_and_close_during_download(self):
        self.choice = QDialog.DialogCode.Accepted
        for closing in (False, True):
            with self.subTest(closing=closing):
                release = Event()
                pending = Mock()

                def download(update, language, progress, cancelled):
                    progress(1, 2)
                    release.wait(5)
                    if closing and cancelled():
                        raise UpdateCancelled()
                    return pending

                self.prepare.side_effect = download
                self.button.click()
                try:
                    self.wait_until(lambda: self.updates.downloading and self.updates.dialog.value() > 0)
                    if closing:
                        self.window.close()
                    else:
                        self.updates.dialog.findChild(QPushButton).click()
                finally:
                    release.set()
                self.wait_finished()
                if closing:
                    self.wait_until(lambda: not self.window.isVisible())
                else:
                    pending.cancel.assert_called_once()
                    self.assertTrue(self.window.isVisible())
                pending.commit.assert_not_called()
                self.website.assert_not_called()

    def test_close_when_cancelled_download_is_locked(self):
        self.choice = QDialog.DialogCode.Accepted
        pending = self.prepare.return_value
        pending.cancel.side_effect = PermissionError("Temporary file is locked")
        self.button.click()
        self.wait_until(lambda: self.updates.downloading and self.updates.job.done())
        self.assertFalse(self.window.close())
        self.wait_until(lambda: not self.window.isVisible())
        pending.cancel.assert_called_once()
        pending.commit.assert_not_called()

    def test_cancelled_progress_stays_hidden_until_the_network_read_returns(self):
        self.choice = QDialog.DialogCode.Accepted
        release = Event()

        def delayed(update, language, progress, cancelled):
            progress(1, 2)
            release.wait(5)
            raise UpdateCancelled()

        self.prepare.side_effect = delayed
        self.button.click()
        try:
            self.wait_until(lambda: self.updates.downloading and self.updates.dialog.value() > 0)
            dialog = self.updates.dialog
            dialog.setMinimumDuration(0)
            dialog.findChild(QPushButton).click()
            QTest.qWait(250)
            self.assertTrue(self.updates.cancelled.is_set())
            self.assertFalse(dialog.isVisible())
        finally:
            release.set()
            self.wait_finished()
        self.assertTrue(self.window.isVisible())
        self.website.assert_not_called()
