"""Main window: a status list, a history list and a menu. Native controls only."""
import time

import wx
import wx.adv

from .. import __version__, announce
from ..i18n import t
from ..printer import control, credentials, status
from ..printer.connection import PrinterConnection
from ..printer.models import tested_name
from ..printer.simulator import PracticePrinter
from .announcement_test import AnnouncementTestDialog

HISTORY_LIMIT = 500
CHECK_MS = 1000


class MainWindow(wx.Frame):
    def __init__(self):
        super().__init__(None, title=t("app.name"), size=(720, 520))
        self.connection = None
        self.controller = None
        self.status = None
        self._untested_accepted = False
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
        self.timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda _event: self._check_overdue(), self.timer)
        self.timer.Start(CHECK_MS)

    def _build_menu(self):
        bar = wx.MenuBar()
        for title, entries in (
            ("menu.printer", (("menu.connect", self.connect), ("menu.practice", self.practice),
                              ("menu.speak_status", self.speak_status), ("menu.disconnect", self.disconnect),
                              ("menu.exit", self.Close))),
            ("menu.print", (("menu.pause", self.pause), ("menu.resume", self.resume),
                            ("menu.answer", self.answer), ("menu.cancel", self.cancel))),
            ("menu.help", (("menu.test", self.test_announcements), ("menu.about", self.about))),
        ):
            menu = wx.Menu()
            for label, action in entries:
                item = menu.Append(wx.ID_ANY, t(label))
                self.Bind(wx.EVT_MENU, lambda _event, action=action: action(), item)
            bar.Append(menu, t(title))
        self.SetMenuBar(bar)

    # --- speaking -----------------------------------------------------------

    def say(self, *texts):
        """Announce texts and keep them in the history."""
        for text in texts:
            self.history.Append(f"{time.strftime('%H:%M')} {text}")
            if self.history.GetCount() > HISTORY_LIMIT:
                self.history.Delete(0)
        if texts:
            self.speak(" ".join(texts))   # one piece: a second Windows notification would replace the first

    def speak(self, text):
        try:
            if announce.app_in_foreground():
                window = wx.GetActiveWindow() or self
                announce.by_notification(window.GetHandle(), text)
            else:
                wx.adv.NotificationMessage(t("app.name"), text, self).Show()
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
        self._use(lambda *callbacks: PrinterConnection(chosen, *callbacks))
        self.say(t("main.connecting"))

    @staticmethod
    def _printer_name(serial):
        model, end = tested_name(serial), serial[-4:]
        return t("main.printer_tested", model=model, end=end) if model else t("main.printer_untested", end=end)

    def practice(self):
        self._use(lambda report, reply, _problem: PracticePrinter(report, reply))
        self.say(t("main.practice_started"))

    def _use(self, create):
        self._drop_connection()
        connection = None

        # Everything arrives on a background thread. Late news of an old connection is ignored.
        def on_window_thread(handler):
            return lambda value: wx.CallAfter(
                lambda: self and connection is self.connection and handler(value))

        self.connection = connection = create(*map(on_window_thread,
                                                   (self._on_report, self._on_reply, self._on_problem)))
        self.controller = control.Controller(connection.send)
        connection.start()

    def _drop_connection(self):
        connection, self.connection, self.status = self.connection, None, None
        self.controller, self._untested_accepted = None, False
        if connection:
            connection.close()

    def disconnect(self):
        self._drop_connection()
        self._set_lines([t("main.not_connected")])
        self.say(t("main.disconnected"))

    def _on_report(self, raw):
        old, self.status = self.status, status.parse(raw, self.connection.serial)
        self.controller.on_status(self.status)
        news = status.changes(old, self.status)
        # Do not change lines under the user's fingers just because a temperature moved.
        if news or not self.status_list.HasFocus():
            self._show_status()
        self.say(*news)

    def _on_reply(self, reply):
        problem = self.controller.on_reply(reply)
        if problem:
            self.say(t(problem))

    def _check_overdue(self):
        if self.controller and self.controller.overdue():
            self.say(t("control.overdue"))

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

    # --- control ------------------------------------------------------------

    def pause(self):
        self._act(control.PAUSE)   # no question: often urgent, and it can be undone

    def resume(self):
        if self.status and set(self.status.codes) & set(control.ANSWERABLE):
            self.answer()   # with an open question the printer would stop again at once
            return
        self._act(control.RESUME, lambda: self._confirm("resume"))

    def cancel(self):
        self._act(control.CANCEL, lambda: self._confirm("cancel", job=self.status.job or t("ask.unnamed_job")))

    def answer(self):
        codes = self.status.codes if self.status else ()
        if control.FILAMENT_VISIBLE in codes:
            choice = self._ask(t("ask.filament.text"), t("ask.filament.yes"), t("ask.filament.no"),
                               t("ask.later"))
            if choice != wx.ID_CANCEL:
                self._act(control.CONFIRM_FILAMENT if choice == wx.ID_YES else control.PUSH_AGAIN)
        elif control.FILAMENT_EMPTY in codes:
            self._act(control.FILAMENT_INSERTED, lambda: self._confirm("inserted"))
        else:
            self.speak(t("control.nothing_to_answer") if self.status else t("control.no_printer"))

    def _act(self, action, confirm=None):
        """Check, warn, check again (the printer goes on while a question is open), send."""
        connection = self.connection
        if not self._possible(action):
            return
        if not self.status.tested and not self._untested_accepted:
            if not self._confirm("untested"):
                return
            self._untested_accepted = connection is self.connection
        if confirm and not (self._possible(action) and confirm()):
            return
        if connection is not self.connection or not self._possible(action):
            return
        try:
            self.controller.start(action)
        except control.NotConnected:
            self.say(t("control.no_printer"))
            return
        self.say(t(f"control.sent.{action.name}"))

    def _possible(self, action):
        if self.status is None:
            self.speak(t("control.no_printer"))
        elif action.possible(self.status):
            return True
        elif action.code:
            self.speak(t("control.already_answered"))
        else:
            self.speak(t(f"control.not_now.{action.name}", state=status.state_text(self.status)))
        return False

    def _confirm(self, question, **values):
        return self._ask(t(f"ask.{question}.text", **values), t(f"ask.{question}.yes"),
                         t(f"ask.{question}.no")) == wx.ID_OK

    def _ask(self, text, yes, no, later=None):
        """Buttons say what they do. The safe button has the focus and is also Escape."""
        style = wx.ICON_WARNING | wx.CANCEL | wx.CANCEL_DEFAULT | (wx.YES_NO if later else wx.OK)
        with wx.MessageDialog(self, text, t("app.name"), style) as dialog:
            if later:
                dialog.SetYesNoCancelLabels(yes, no, later)
            else:
                dialog.SetOKCancelLabels(yes, no)
            return dialog.ShowModal()

    # --- help and exit --------------------------------------------------------

    def test_announcements(self):
        with AnnouncementTestDialog(self) as dialog:
            dialog.ShowModal()

    def about(self):
        wx.MessageBox(t("app.about", version=__version__), t("app.about_title"), wx.OK | wx.ICON_INFORMATION, self)

    def _on_close(self, event):
        self.timer.Stop()
        self._drop_connection()
        event.Skip()
