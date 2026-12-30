"""A longer text to read line by line, with buttons that say what they do."""
import wx

from ..i18n import t


class TextDialog(wx.Dialog):
    """buttons: [(result, key of the label)]. Escape and the last button return wx.ID_CANCEL."""

    def __init__(self, parent, title, label, text, buttons=(), close="button.close"):
        super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(wx.StaticText(self, label=label), 0, wx.LEFT | wx.TOP, 8)
        self.text = wx.TextCtrl(self, value=text, size=(640, 300), style=wx.TE_MULTILINE | wx.TE_READONLY)
        sizer.Add(self.text, 1, wx.EXPAND | wx.ALL, 8)
        for result, key in buttons:
            button = wx.Button(self, label=t(key))
            button.Bind(wx.EVT_BUTTON, lambda _event, result=result: self.EndModal(result))
            row.Add(button, 0, wx.ALL, 4)
        row.Add(wx.Button(self, wx.ID_CANCEL, t(close)), 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(sizer)
        self.text.SetFocus()
        self.text.SetInsertionPoint(0)
