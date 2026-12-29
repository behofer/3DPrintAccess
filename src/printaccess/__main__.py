import argparse

import wx

from . import i18n


def main():
    parser = argparse.ArgumentParser(prog="3dprintaccess")
    parser.add_argument("--language", choices=i18n.LANGUAGES, help="default: language of Windows")
    args = parser.parse_args()
    i18n.set_language(args.language or i18n.system_language())

    from .ui.main_window import MainWindow
    app = wx.App()
    MainWindow().Show()
    app.MainLoop()


if __name__ == "__main__":
    main()
