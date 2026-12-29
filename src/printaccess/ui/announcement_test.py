"""Dialog that finds out which announcements a screen reader really speaks."""
import platform

import wx
import wx.adv

from .. import __version__, announce
from ..i18n import t

DELAY_MS = 2000              # the screen reader must finish speaking the button first
BACKGROUND_DELAY_MS = 8000   # time to switch to another window
BURST_GAP_MS = 150


class AnnouncementTestDialog(wx.Dialog):
    def __init__(self, parent):
        super().__init__(parent, title=t("test.title"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.tests = ["notification", "live", "burst", "background", "toast"]
        if announce.jaws_running():
            self.tests.append("jaws")
        self.results = dict.fromkeys(self.tests, "open")
        self._timers = []

        sizer = wx.BoxSizer(wx.VERTICAL)
        # The introduction is a read-only text field, so that it can be read again at any time.
        self.intro = wx.TextCtrl(self, value=t("test.intro"), size=(620, 60),
                                 style=wx.TE_READONLY | wx.TE_MULTILINE | wx.TE_NO_VSCROLL)
        sizer.Add(self.intro, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(self, label=t("test.list")), 0, wx.LEFT, 8)
        self.list = wx.ListBox(self, choices=[self._item(test) for test in self.tests], size=(620, 160))
        self.list.SetSelection(0)
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)

        row = wx.WrapSizer(wx.HORIZONTAL)
        for label, action in (("test.start", self.start), ("test.heard", lambda: self.rate("heard")),
                              ("test.partly", lambda: self.rate("partly")),
                              ("test.not_heard", lambda: self.rate("not_heard")), ("test.copy", self.copy)):
            button = wx.Button(self, label=t(label))
            button.Bind(wx.EVT_BUTTON, lambda _event, action=action: action())
            row.Add(button, 0, wx.ALL, 4)
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.close")), 0, wx.ALL, 4)   # also Escape
        sizer.Add(row, 0, wx.ALL, 4)

        self.live = wx.StaticText(self, label="")
        sizer.Add(self.live, 0, wx.EXPAND | wx.ALL, 8)
        self.SetSizerAndFit(sizer)
        self.list.SetFocus()
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def _item(self, test):
        return t("test.item", name=t(f"test.name.{test}"), result=t(f"test.result.{self.results[test]}"))

    def _on_destroy(self, event):
        for timer in self._timers:
            timer.Stop()
        event.Skip()

    def _set_result(self, test, result):
        self.results[test] = result
        self.list.SetString(self.tests.index(test), self._item(test))

    def start(self):
        test = self.tests[self.list.GetSelection()]
        delay = BACKGROUND_DELAY_MS if test in ("background", "toast") else DELAY_MS
        self._timers.append(wx.CallLater(delay, self._speak, test))

    def _speak(self, test):
        try:
            if test == "live":
                self.live.SetLabel(t("test.say.live"))
                announce.by_live_region(self.live.GetHandle())
            elif test == "burst":
                self._burst(1)
            elif test == "toast":
                wx.adv.NotificationMessage(t("app.name"), t("test.say.toast"), self).Show()
            elif test == "jaws":
                announce.by_jaws(t("test.say.jaws"))
            else:
                announce.by_notification(self.GetHandle(), t(f"test.say.{test}"))
        except OSError:   # includes COM errors
            self._set_result(test, "error")

    def _burst(self, number):
        announce.by_notification(self.GetHandle(), t("test.say.burst", number=number))
        if number < 5:
            self._timers.append(wx.CallLater(BURST_GAP_MS, self._burst, number + 1))

    def rate(self, result):
        self._set_result(self.tests[self.list.GetSelection()], result)
        self.list.SetFocus()   # the screen reader reads the updated line, then the next test is one key away

    def report(self):
        readers = ", ".join(announce.running_screen_readers()) or t("test.no_reader")
        head = t("test.report", readers=readers, windows=platform.version(), version=__version__)
        return "\n".join([head, *(self._item(test) for test in self.tests)])

    def copy(self):
        if wx.TheClipboard.Open():
            wx.TheClipboard.SetData(wx.TextDataObject(self.report()))
            wx.TheClipboard.Flush()
            wx.TheClipboard.Close()
            self.live.SetLabel(t("test.copied"))
            announce.by_live_region(self.live.GetHandle())
            announce.by_notification(self.GetHandle(), t("test.copied"))
