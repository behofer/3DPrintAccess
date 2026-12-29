"""Asks which filament is in the printer and which one comes next."""
import wx

from ..i18n import t


class FilamentDialog(wx.Dialog):
    def __init__(self, parent, kind, materials, loaded_type):
        super().__init__(parent, title=t(f"filament.title.{kind}"))
        self._materials = materials
        self._sizer = wx.BoxSizer(wx.VERTICAL)
        # An exact name such as "PLA" is better than the first one of that type, such as "PLA High Speed".
        loaded = next((index for index, material in enumerate(materials) if material.label == loaded_type), None)
        if loaded is None:
            loaded = next((index for index, material in enumerate(materials) if material.type == loaded_type), 0)
        self.old = self._choice(t(f"filament.old.{kind}"), loaded)
        self.new = self._choice(t("filament.new"), loaded) if kind == "load" else None

        row = wx.BoxSizer(wx.HORIZONTAL)
        proceed = wx.Button(self, wx.ID_OK, t("filament.next"))
        proceed.SetDefault()
        row.Add(proceed, 0, wx.ALL, 4)
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.cancel")), 0, wx.ALL, 4)
        self._sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(self._sizer)
        self.old.SetFocus()

    def _choice(self, label, selected):
        self._sizer.Add(wx.StaticText(self, label=label), 0, wx.LEFT | wx.TOP | wx.RIGHT, 8)
        choice = wx.Choice(self, choices=[material.label for material in self._materials])
        choice.SetSelection(selected)
        self._sizer.Add(choice, 0, wx.EXPAND | wx.ALL, 8)
        return choice

    def choice(self):
        """(old, new) material; new is None when unloading"""
        return (self._materials[self.old.GetSelection()],
                self._materials[self.new.GetSelection()] if self.new else None)
