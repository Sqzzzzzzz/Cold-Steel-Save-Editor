"""Exercise the local art importer without changing project assets or running SenPatcher."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PySide6.QtGui import QImage

import game_art


class ImportArtTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="CS1 [проверка] ")))
        self.assets = self.root / "assets"
        self.assets.mkdir()
        self.enterContext(patch.object(game_art, "ASSETS", self.assets))
        self.game = self.root / "game"
        self.package = self.game / "data/asset/D3D11/I_SYSTEM.pkg"
        self.package.parent.mkdir(parents=True)
        self.package.touch()
        self.tool = self.root / "SenPatcher.exe"
        self.tool.touch()
        self.extract = self.enterContext(patch.object(game_art.subprocess, "run", side_effect=self.extract_fixture))

    @staticmethod
    def extract_fixture(args, check):
        output = Path(args[3])
        for name, width, height in (("icons", 512, 512), ("orbment_mq", 512, 256), ("campmenu1", 1024, 1024)):
            (output / f"{name}.png.phyre").write_bytes(
                b"RYHPPTexture2D\0RGBA8\0" + bytes(width * height * 4))

    def test_missing_package_or_tool_never_starts_the_extractor(self):
        for game, tool in ((self.game, self.root / "missing.exe"), (self.root / "missing", self.tool)):
            with self.assertRaises(FileNotFoundError):
                game_art.import_art(game, tool)
        self.extract.assert_not_called()

    def test_bad_second_texture_preserves_existing_art_and_arrows(self):
        target = self.assets / "item-atlas.png"
        target.write_bytes(b"previous")

        def damaged(args, check):
            self.extract_fixture(args, check)
            (Path(args[3]) / "orbment_mq.png.phyre").write_bytes(b"damaged")

        self.extract.side_effect = damaged
        with self.assertRaisesRegex(ValueError, "orbment_mq"):
            game_art.import_art(self.game, self.tool)
        self.assertEqual(list(self.assets.iterdir()), [target])
        self.assertEqual(target.read_bytes(), b"previous")

    def test_failed_publication_rolls_back_existing_and_new_files(self):
        target = self.assets / "arrow-up.png"
        target.write_bytes(b"previous")
        blocker = self.assets / "item-atlas.png"
        blocker.mkdir()
        with self.assertRaises(OSError):
            game_art.import_art(self.game, self.tool)
        self.assertEqual(set(self.assets.iterdir()), {target, blocker})
        self.assertEqual(target.read_bytes(), b"previous")

    def test_complete_import_and_optional_logo(self):
        logo = self.game / "data/system_us/savelogo.png"
        logo.parent.mkdir()
        image = QImage(16, 16, QImage.Format.Format_RGBA8888)
        image.fill(0)
        self.assertTrue(image.save(str(logo)))
        game_art.import_art(self.game, self.tool)
        self.assertEqual((self.assets / "logo.png").read_bytes(), logo.read_bytes())
        self.assertEqual(sorted(p.name for p in self.assets.iterdir()), [
            "arrow-down.png", "arrow-up.png", "item-atlas.png", "logo.png", "master-atlas.png", "menu-atlas.png"])
        self.assertTrue(all(not QImage(str(p)).isNull() for p in self.assets.iterdir()))

    def test_failed_rollback_retains_the_original_in_a_recovery_directory(self):
        target = self.assets / "arrow-up.png"
        target.write_bytes(b"previous")
        (self.assets / "item-atlas.png").mkdir()
        install = game_art._install_new

        def lock_recovery(source, destination):
            if source.parent.name.startswith("cs1-art-backup-"):
                raise PermissionError("locked")
            return install(source, destination)

        with patch.object(game_art, "_install_new", side_effect=lock_recovery), self.assertRaises(OSError) as exc:
            game_art.import_art(self.game, self.tool)
        backup, = self.root.glob("cs1-art-backup-*")
        self.assertIn(str(backup), str(exc.exception))
        self.assertEqual((backup / target.name).read_bytes(), b"previous")

    def test_rollback_does_not_remove_or_overwrite_concurrent_edits(self):
        arrow = self.assets / "arrow-up.png"
        arrow.write_bytes(b"previous")
        other = self.assets / "arrow-down.png"
        install = game_art._install_new

        def lock_next(source, target):
            if target.name == "item-atlas.png":
                arrow.write_bytes(b"other writer")
                other.write_bytes(b"other writer")
                raise PermissionError("locked")
            return install(source, target)

        with patch.object(game_art, "_install_new", side_effect=lock_next), self.assertRaises(OSError) as exc:
            game_art.import_art(self.game, self.tool)
        backup, = self.root.glob("cs1-art-backup-*")
        self.assertIn(str(backup), str(exc.exception))
        self.assertEqual((backup / arrow.name).read_bytes(), b"previous")
        self.assertEqual(arrow.read_bytes(), b"other writer")
        self.assertEqual(other.read_bytes(), b"other writer")

    def test_change_during_backup_is_restored_instead_of_overwritten(self):
        arrow = self.assets / "arrow-up.png"
        arrow.write_bytes(b"previous")
        rename = Path.rename

        def edit_before_move(source, target):
            if source == arrow:
                source.write_bytes(b"external")
            return rename(source, target)

        with patch.object(Path, "rename", new=edit_before_move), self.assertRaisesRegex(OSError, "changed"):
            game_art.import_art(self.game, self.tool)
        self.assertEqual(arrow.read_bytes(), b"external")
        self.assertEqual(list(self.assets.iterdir()), [arrow])

    def test_competing_file_between_backup_and_publication_survives(self):
        arrow = self.assets / "arrow-up.png"
        arrow.write_bytes(b"previous")
        install = game_art._install_new

        def create_competitor(source, target):
            if target == arrow:
                target.write_bytes(b"external")
            return install(source, target)

        with patch.object(game_art, "_install_new", side_effect=create_competitor), self.assertRaises(OSError) as exc:
            game_art.import_art(self.game, self.tool)
        backup, = self.root.glob("cs1-art-backup-*")
        self.assertIn(str(backup), str(exc.exception))
        self.assertEqual(arrow.read_bytes(), b"external")
        self.assertEqual((backup / arrow.name).read_bytes(), b"previous")

    def test_interruption_after_move_recovers_the_original(self):
        arrow = self.assets / "arrow-up.png"
        arrow.write_bytes(b"previous")
        rename = Path.rename

        def interrupt_after_move(source, target):
            moved = rename(source, target)
            if source == arrow:
                raise KeyboardInterrupt
            return moved

        with patch.object(Path, "rename", new=interrupt_after_move), self.assertRaises(KeyboardInterrupt):
            game_art.import_art(self.game, self.tool)
        self.assertEqual(arrow.read_bytes(), b"previous")
        self.assertEqual(list(self.assets.iterdir()), [arrow])
