"""Window layout and keyboard access with an isolated Steam fixture."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QFontDatabase, QFontMetrics
from PySide6.QtWidgets import QApplication

from cs1 import Save
from item_catalog import CatalogItem
from qt_backend import EditorCore, ScanResult
from qt_changes_dialog import ChangesDialog
from qt_window import MainWindow
from save_storage import SteamInventorySession, SteamSaveStorage
from test_cs1 import make_save


class LayoutTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle("Fusion")
        # On Windows the offscreen plugin starts without any fonts, even Segoe UI.
        if os.name == "nt" and not QFontDatabase.families():
            font_id = QFontDatabase.addApplicationFont(str(Path(os.environ["SystemRoot"]) / "Fonts/segoeui.ttf"))
            if font_id >= 0:
                cls.addClassCleanup(QFontDatabase.removeApplicationFont, font_id)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        profile = QSettings(str(self.root / "settings.ini"), QSettings.Format.IniFormat)
        core = EditorCore(profile=profile, storage=SteamSaveStorage())
        item = CatalogItem("Potion", "Restores health", "items", 99, 0x81, 0)
        core.apply_scan_result(ScanResult(self.root, (), {0: item, 1: item}))
        self.window = MainWindow(core)
        self.addCleanup(self.window.close)
        self.window.initial_load_timer.stop()
        self.window.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.window.resize(1280, 680)
        self.window.show()
        self.app.processEvents()

    def open_inventory(self, *items, name="save001.dat"):
        session = SteamInventorySession(self.root / name, Save(make_save(*items)))
        self.window._open_save_finished(session)
        self.app.processEvents()

    def test_short_desktop_keeps_details_and_footer_inside_the_window(self):
        w = self.window
        self.open_inventory((0, 2))
        w.inv_table.selectRow(0)
        for width, height in ((1280, 680), (1366, 688), (1536, 720)):
            w.resize(width, height)
            self.app.processEvents()
            self.assertEqual(w.height(), height)
            self.assertLess(w.footer_row.geometry().bottom(), height)
            self.assertLess(w.description.geometry().bottom(), w.detail.height())
            self.assertGreater(w.description.viewport().height(), 2 * w.description.fontMetrics().height())

    def test_bulk_actions_fit_in_both_languages(self):
        w = self.window
        self.open_inventory((0, 2), (1, 4))
        for language in (0, 1):
            w.lang.setCurrentIndex(language)
            for section, table, buttons in (("catalog", w.cat_table, (w.add_one, w.add_bulk)),
                                            ("inventory", w.inv_table, (w.del_bulk,))):
                w.navigate_section(section)
                table.selectAll()
                self.app.processEvents()
                for button in buttons:
                    self.assertTrue(button.isVisible())
                    # HudButton paints 14px text with a 23px icon and 12px gap.
                    font = button.font()
                    font.setPixelSize(14)
                    font.setStretch(93)
                    padding = 28 + (0 if button.icon().isNull() else 35)
                    self.assertGreaterEqual(button.width(), QFontMetrics(font).horizontalAdvance(button.text()) + padding)

    def test_review_preserves_long_slot_suffix_and_full_path(self):
        name = "LongName-" * 16 + "slot.dat"
        self.open_inventory((0, 2), name=name)
        for language in (0, 1):
            self.window.lang.setCurrentIndex(language)
            dialog = ChangesDialog(self.window, "overwrite")
            dialog.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
            dialog.resize(650, 380)
            dialog.show()
            self.app.processEvents()
            label = dialog.destination
            self.assertLessEqual(label.fontMetrics().horizontalAdvance(label.text()), label.width())
            self.assertTrue(label.text().endswith("slot.dat"))
            self.assertIn(name, label.accessibleName())
            self.assertEqual(label.toolTip(), str(self.root / name))
            dialog.close()

    def test_inventory_explains_missing_slot_empty_slot_and_no_results(self):
        w = self.window
        w.navigate_section("inventory")
        self.assertIn("Ctrl+O", w.inventory_hint.text())
        self.open_inventory()
        self.assertIn("пуст", w.inventory_hint.text())
        self.open_inventory((0, 2))
        w.inv_search.setText("unmatched")
        w.update_tables("inventory")
        self.assertIn("не найдены", w.inventory_hint.text())
        w.lang.setCurrentIndex(1)
        self.assertIn("No items found", w.inventory_hint.text())
        w.inv_search.clear()
        w.update_tables("inventory")
        self.assertIn("opened save", w.inventory_hint.text())

    def test_localized_accessible_names(self):
        w = self.window
        controls = (w.lang, w.cat_search, w.inv_search, w.id_field, w.cat_table, w.inv_table, w.cat_tree,
                    w.inv_tree, w.cat_quick_favorite, w.inv_quick_favorite, w.favorite_btn, w.help_button,
                    w.description, *w.window_buttons.values())
        russian = [control.accessibleName() for control in controls]
        w.lang.setCurrentIndex(1)
        for control, name in zip(controls, russian):
            self.assertTrue(name and control.accessibleName())
            self.assertNotEqual(name, control.accessibleName())

    def test_tab_focus_is_visible_for_either_selection_state(self):
        self.window.navigate_section("catalog")
        self.app.processEvents()
        for tab in (self.window.tabcat, self.window.tabinv):
            # Compare actual pixels without relying on foreground focus on a CI desktop.
            with patch.object(tab, "hasFocus", return_value=False):
                normal = tab.grab().toImage()
            with patch.object(tab, "hasFocus", return_value=True):
                self.assertNotEqual(normal, tab.grab().toImage())
