"""Settings for the automatic monitoring (F6)."""
import wx

from .. import monitor, vision
from ..i18n import t

SET_UP_AI = wx.ID_SETUP


class MonitorDialog(wx.Dialog):
    """Returns wx.ID_OK, SET_UP_AI or wx.ID_CANCEL. confirm(question, **values) asks the user."""

    def __init__(self, parent, current, confirm):
        super().__init__(parent, title=t("monitor.title"))
        self._current, self._confirm = current, confirm
        sizer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        self.enabled = wx.CheckBox(self, label=t("monitor.enabled"))
        self.enabled.SetValue(current.enabled)
        sizer.Add(self.enabled, 0, wx.ALL, 8)
        sizer.Add(wx.StaticText(self, label=t("monitor.interval")), 0, wx.LEFT | wx.RIGHT, 8)
        self.minutes = wx.Choice(self, choices=[t("monitor.minutes", minutes=value) for value in monitor.MINUTES])
        self.minutes.SetSelection(monitor.MINUTES.index(current.minutes))
        sizer.Add(self.minutes, 0, wx.EXPAND | wx.ALL, 8)
        self.pause = wx.CheckBox(self, label=t("monitor.pause"))
        self.pause.SetValue(current.pause)
        sizer.Add(self.pause, 0, wx.ALL, 8)
        sizer.Add(wx.StaticText(self, label=t("monitor.notes")), 0, wx.LEFT | wx.RIGHT, 8)
        self.notes = wx.TextCtrl(self, size=(560, 190), style=wx.TE_MULTILINE | wx.TE_READONLY)
        sizer.Add(self.notes, 1, wx.EXPAND | wx.ALL, 8)
        save = wx.Button(self, wx.ID_OK, t("vision.save"))
        save.SetDefault()
        save.Bind(wx.EVT_BUTTON, self._on_save)
        set_up = wx.Button(self, SET_UP_AI, t("menu.vision"))
        set_up.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(SET_UP_AI))
        for button in (save, set_up, wx.Button(self, wx.ID_CANCEL, t("button.cancel"))):
            row.Add(button, 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(sizer)
        self.minutes.Bind(wx.EVT_CHOICE, lambda _event: self._show_notes())
        self._show_notes()
        self.enabled.SetFocus()

    def _show_notes(self):
        """The number of requests decides about the costs, the model about the quality."""
        self.notes.SetValue(t("monitor.notes_text", model=vision.load_config().model,
                              count=round(60 / monitor.MINUTES[self.minutes.GetSelection()])))

    def read(self):
        return monitor.Settings(self.enabled.GetValue(), monitor.MINUTES[self.minutes.GetSelection()],
                                self.pause.GetValue())

    def _on_save(self, _event):
        value = self.read()
        # The warning comes again whenever pausing really gets switched on.
        was_active = self._current.enabled and self._current.pause
        if value.enabled and value.pause and not was_active:
            if not self._confirm("monitor_pause", model=vision.load_config().model):
                self.pause.SetValue(False)
                self.pause.SetFocus()
                return
        self.EndModal(wx.ID_OK)
