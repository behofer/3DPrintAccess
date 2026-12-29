import argparse
import sys
import traceback
from pathlib import Path

import wx

from . import i18n


def self_test(result):
    """For the built program: uses every part that a packaging mistake could leave out."""
    try:
        from . import __version__, announce, vision
        from .printer import connection
        from .ui.main_window import MainWindow
        from .ui.vision_dialogs import VisionSettingsDialog, crop
        app = wx.App()
        for language in i18n.LANGUAGES:
            i18n.set_language(language)
            window = MainWindow()
            announce.by_notification(window.GetHandle(), i18n.t("app.name"))
            VisionSettingsDialog(window, vision.load_config()).Destroy()
            window.Destroy()
        app.ProcessPendingEvents()
        wx.Image(100, 100).SaveFile(str(result), wx.BITMAP_TYPE_JPEG)
        crop(result.read_bytes())
        connection.tls_context()
        backend = type(vision.keyring.get_keyring()).__name__
        if backend != "WinVaultKeyring":
            raise RuntimeError(f"wrong key storage: {backend}")
        result.write_text(f"OK {__version__} {sys.maxsize.bit_length() + 1} bit", encoding="utf-8")
        return 0
    except Exception:
        result.write_text(traceback.format_exc(), encoding="utf-8")
        return 1


def main():
    parser = argparse.ArgumentParser(prog="3dprintaccess")
    parser.add_argument("--language", choices=i18n.LANGUAGES, help="default: language of Windows")
    parser.add_argument("--self-test", metavar="FILE", help="check that everything is included, write the result, quit")
    args = parser.parse_args()
    if args.self_test:
        sys.exit(self_test(Path(args.self_test)))
    i18n.set_language(args.language or i18n.system_language())

    from .ui.main_window import MainWindow
    app = wx.App()
    MainWindow().Show()
    app.MainLoop()


if __name__ == "__main__":
    main()
