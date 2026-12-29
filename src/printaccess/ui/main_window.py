"""Main window: a status list, a history list and a menu. Native controls only."""
import time

import wx

from .. import __version__, announce
from ..i18n import t
from ..printer import credentials, status
from ..printer.connection import PrinterConnection
from ..printer.models import tested_name
from ..printer.simulator import PracticePrinter
from .announcement_test import AnnouncementTestDialog

HISTORY_LIMIT = 500


class MainWindow(wx.Frame):
    def __init__(self):
        super().__init__(None, title=t("app.name"), size=(720, 520))
        self.connection = None
        self.status = None
        self._build_menu()

        panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        # Screen readers take the name of a list from the label created directly before it.
        sizer.Add(wx.StaticText(panel, label=t("main.status")), 0, wx.LEFT | wx.TOP, 8)
        self.status_list = wx.ListBox(panel, choices=[t("main.not_connected")])
        self.status_list.SetSelection(0)
        sizer.Add(self.status_list, 1, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(panel, label=t("main.history")), 0, wx.LEFT, 8)
        self.history = wx.ListBox(panel)
        sizer.Add(self.history, 1, wx.EXPAND | wx.ALL, 8)
        panel.SetSizer(sizer)
        self.status_list.SetFocus()
        self.Bind(wx.EVT_CLOSE, self._on_close)

    def _build_menu(self):
        bar = wx.MenuBar()
        for title, entries in (
            ("menu.printer", (("menu.connect", self.connect), ("menu.practice", self.practice),
                              ("menu.speak_status", self.speak_status), ("menu.disconnect", self.disconnect),
                              ("menu.exit", self.Close))),
            ("menu.help", (("menu.test", self.test_announcements), ("menu.about", self.about))),
        ):
            menu = wx.Menu()
            for label, action in entries:
                item = menu.Append(wx.ID_ANY, t(label))
                self.Bind(wx.EVT_MENU, lambda _event, action=action: action(), item)
            bar.Append(menu, t(title))
        self.SetMenuBar(bar)

    # --- speaking -----------------------------------------------------------

    def say(self, text):
        """Announce a text and keep it in the history."""
        self.history.Append(f"{time.strftime('%H:%M')} {text}")
        if self.history.GetCount() > HISTORY_LIMIT:
            self.history.Delete(0)
        self.speak(text)

    def speak(self, text):
        try:
            announce.by_notification(self.GetHandle(), text)
        except OSError:
            pass   # the text is still in the window

    def speak_status(self):
        if self.status is None:
            self.speak(t("main.not_connected") if self.connection is None else t("main.connecting"))
            return
        self._show_status()
        self.speak(status.summary(self.status))

    # --- printer ------------------------------------------------------------

    def connect(self):
        try:
            printers = credentials.load()
        except credentials.CredentialsError as error:
            self.say(t(error.args[0]))
            return
        chosen = printers[0]
        if len(printers) > 1:
            names = [self._printer_name(printer.serial) for printer in printers]
            with wx.SingleChoiceDialog(self, t("main.choose"), t("main.choose_title"), names) as dialog:
                if dialog.ShowModal() != wx.ID_OK:
                    return
                chosen = printers[dialog.GetSelection()]
        self._use(lambda report, problem: PrinterConnection(chosen, report, problem))
        self.say(t("main.connecting"))

    @staticmethod
    def _printer_name(serial):
        model, end = tested_name(serial), serial[-4:]
        return t("main.printer_tested", model=model, end=end) if model else t("main.printer_untested", end=end)

    def practice(self):
        self._use(lambda report, _problem: PracticePrinter(report))
        self.say(t("main.practice_started"))

    def _use(self, create):
        self._drop_connection()
        connection = None

        # Reports arrive on a background thread. Late ones of an old connection are ignored.
        def report(raw):
            wx.CallAfter(lambda: self and connection is self.connection and self._on_report(raw))

        def problem(key):
            wx.CallAfter(lambda: self and connection is self.connection and self._on_problem(key))

        self.connection = connection = create(report, problem)
        connection.start()

    def _drop_connection(self):
        connection, self.connection, self.status = self.connection, None, None
        if connection:
            connection.close()

    def disconnect(self):
        self._drop_connection()
        self._set_lines([t("main.not_connected")])
        self.say(t("main.disconnected"))

    def _on_report(self, raw):
        old, self.status = self.status, status.parse(raw, self.connection.serial)
        news = status.changes(old, self.status)
        # Do not change lines under the user's fingers just because a temperature moved.
        if news or not self.status_list.HasFocus():
            self._show_status()
        for text in news:
            self.say(text)

    def _on_problem(self, key):
        self.status = None
        self._set_lines([t(key)])
        self.say(t(key))

    def _show_status(self):
        self._set_lines(status.lines(self.status))

    def _set_lines(self, lines):
        """Change only what differs, so that the selection and the reading position stay."""
        box = self.status_list
        for index, line in enumerate(lines):
            if index >= box.GetCount():
                box.Append(line)
            elif box.GetString(index) != line:
                box.SetString(index, line)
        while box.GetCount() > len(lines):
            box.Delete(box.GetCount() - 1)
        if box.GetSelection() == wx.NOT_FOUND:
            box.SetSelection(0)

    # --- help and exit --------------------------------------------------------

    def test_announcements(self):
        with AnnouncementTestDialog(self) as dialog:
            dialog.ShowModal()

    def about(self):
        wx.MessageBox(t("app.about", version=__version__), t("app.about_title"), wx.OK | wx.ICON_INFORMATION, self)

    def _on_close(self, event):
        self._drop_connection()
        event.Skip()
