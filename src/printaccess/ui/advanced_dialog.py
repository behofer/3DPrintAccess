"""All process and filament settings as one list. Changes are only for this slicing job."""
import wx

from .. import options
from ..i18n import t

ALL, CHANGED = 0, 1        # first entries of the group choice
SEARCH_DELAY_MS = 700      # speak the number of hits only when the user has stopped typing


class ValueDialog(wx.Dialog):
    """Change one setting. self.value is the new one, None means: back to the profile."""

    def __init__(self, parent, option, value, original):
        super().__init__(parent, title=option.label, style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.option, self.original, self.value = option, original, value
        sizer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        text = options.as_text(value)
        name = f"{option.label}, {option.unit}." if option.unit and "%" not in text else f"{option.label}."
        # Everything in the label: a screen reader reads it with the field, other texts would go unnoticed.
        hint = [name, t("advanced.in_profile", value=options.shown(option, original))]
        if option.nullable and option.type != "bool":
            hint.append(t("advanced.empty_is_printer"))
        if isinstance(value, list) and len(value) > 1 and option.type != "code":
            hint.append(t("advanced.several", count=len(value)))
        label = wx.StaticText(self, label=" ".join(hint).replace("&", "&&"))
        label.Wrap(620)
        sizer.Add(label, 0, wx.LEFT | wx.TOP, 8)
        self._several = option.choices and ";" in text       # different values per nozzle
        if option.choices and not self._several:
            self.values = list(option.choices)
            if text not in self.values:       # a value we do not know must not get lost
                self.values.insert(0, text)
            self.field = wx.Choice(self, choices=[option.choice_label(choice) or t("advanced.empty")
                                                  for choice in self.values])
            self.field.SetSelection(self.values.index(text))
        elif option.type == "code":
            self.field = wx.TextCtrl(self, value=text, size=(620, 260), style=wx.TE_MULTILINE | wx.TE_DONTWRAP)
        else:
            self.field = wx.TextCtrl(self, value="" if text == "nil" else text, size=(420, -1))
            self.field.SelectAll()
        sizer.Add(self.field, 1 if option.type == "code" else 0, wx.EXPAND | wx.ALL, 8)
        accept = wx.Button(self, wx.ID_OK, t("advanced.accept"))
        accept.SetDefault()
        accept.Bind(wx.EVT_BUTTON, self._on_accept)
        reset = wx.Button(self, label=t("advanced.reset"))
        reset.Bind(wx.EVT_BUTTON, self._on_reset)
        for button in (accept, reset, wx.Button(self, wx.ID_CANCEL, t("button.cancel"))):
            row.Add(button, 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(sizer)
        self.field.SetFocus()

    def read(self):
        """New value; raises options.ValueProblem."""
        if isinstance(self.field, wx.Choice):
            text = self.values[self.field.GetSelection()]
        else:
            text = self.field.GetValue()
        return options.parse(self.option, text, self.value)

    def _on_accept(self, _event):
        try:
            self.value = self.read()
        except options.ValueProblem as problem:
            wx.MessageBox(t(problem.args[0], **problem.args[1]), t("app.name"), wx.OK | wx.ICON_ERROR, self)
            self.field.SetFocus()
            return
        self.EndModal(wx.ID_OK)

    def _on_reset(self, _event):
        self.value = None
        self.EndModal(wx.ID_OK)


class AdvancedDialog(wx.Dialog):
    """profiles and changes: {"process": {...}, "filament": {...}}. self.changes is the result."""

    def __init__(self, parent, profiles, changes, speak):
        super().__init__(parent, title=t("advanced.title"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self.changes = {kind: dict(values) for kind, values in changes.items()}
        self._before = changes
        self._speak = speak
        self._rows = [(option, value) for kind in ("process", "filament")
                      for option, value in options.available(kind, profiles[kind])]
        self._profiles = profiles
        self._visible = []
        self._groups = list(dict.fromkeys(f"{option.kind}.{option.group}" for option, _value in self._rows))

        sizer, grid = wx.BoxSizer(wx.VERTICAL), wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        grid.AddGrowableCol(1)
        grid.Add(wx.StaticText(self, label=t("advanced.group")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.group = wx.Choice(self, choices=[t("advanced.all"), t("advanced.changed"),
                                              *(t(f"group.{name}") for name in self._groups)])
        self.group.SetSelection(2 if self._groups else ALL)
        grid.Add(self.group, 1, wx.EXPAND)
        grid.Add(wx.StaticText(self, label=t("advanced.search")), 0, wx.ALIGN_CENTER_VERTICAL)
        self.search = wx.TextCtrl(self)
        grid.Add(self.search, 1, wx.EXPAND)
        sizer.Add(grid, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(self, label=t("advanced.list")), 0, wx.LEFT, 8)
        # WANTS_CHARS: otherwise Enter would press a button of the dialog instead of opening the setting.
        self.list = wx.ListBox(self, size=(680, 320), style=wx.LB_SINGLE | wx.WANTS_CHARS)
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        change = wx.Button(self, label=t("advanced.change"))
        change.Bind(wx.EVT_BUTTON, lambda _event: self.edit())
        reset = wx.Button(self, label=t("advanced.reset_one"))
        reset.Bind(wx.EVT_BUTTON, lambda _event: self.reset())
        accept = wx.Button(self, wx.ID_OK, t("advanced.done"))
        cancel = wx.Button(self, wx.ID_CANCEL, t("button.cancel"))
        for button in (change, reset, accept, cancel):
            row.Add(button, 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(sizer)

        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda _event: self._speak(t("advanced.hits", count=len(self._visible))), self._timer)
        self.group.Bind(wx.EVT_CHOICE, lambda _event: self.fill())
        self.search.Bind(wx.EVT_TEXT, self._on_search)
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _event: self.edit())
        self.list.Bind(wx.EVT_KEY_DOWN, self._on_key)
        self.Bind(wx.EVT_BUTTON, self._on_cancel, id=wx.ID_CANCEL)
        self.fill()
        self.list.SetFocus()

    # --- list ---

    def _value(self, option, original):
        return self.changes[option.kind].get(option.key, original)

    def line(self, option, original):
        text = t("advanced.line", name=option.label, value=options.shown(option, self._value(option, original)))
        return t("advanced.line_changed", line=text) if option.key in self.changes[option.kind] else text

    def _matches(self, option):
        words = self.search.GetValue().lower().split()
        if words:       # a search looks everywhere
            text = f"{option.label} {option.key} {option.key.replace('_', ' ')}".lower()
            return all(word in text for word in words)
        group = self.group.GetSelection()
        if group == CHANGED:
            return option.key in self.changes[option.kind]
        return group == ALL or f"{option.kind}.{option.group}" == self._groups[group - 2]

    def fill(self):
        self._visible = [row for row in self._rows if self._matches(row[0])]
        mixed = bool(self.search.GetValue().strip()) or self.group.GetSelection() in (ALL, CHANGED)
        self.list.Set([self._full_line(row, mixed) for row in self._visible] or [t("advanced.nothing")])
        self.list.SetSelection(0)

    def _full_line(self, row, mixed):
        """Process and filament have settings with the same name."""
        line = self.line(*row)
        return t("advanced.line_filament", line=line) if mixed and row[0].kind == "filament" else line

    def _on_search(self, _event):
        self.fill()
        self._timer.StartOnce(SEARCH_DELAY_MS)

    def _on_key(self, event):
        if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            self.edit()
        elif event.GetKeyCode() == wx.WXK_DELETE:
            self.reset()
        elif event.GetKeyCode() == wx.WXK_TAB:      # WANTS_CHARS also takes the Tab key
            self.list.Navigate(wx.NavigationKeyEvent.IsBackward if event.ShiftDown()
                               else wx.NavigationKeyEvent.IsForward)
        elif event.GetKeyCode() == wx.WXK_ESCAPE:
            self._on_cancel(None)
        else:
            event.Skip()

    # --- changing ---

    def _selected(self):
        index = self.list.GetSelection()
        return self._visible[index] if 0 <= index < len(self._visible) else None

    def set(self, option, original, value):
        """None or the value of the profile: no change."""
        if value is None or options.same(value, original if original is not None else ""):
            self.changes[option.kind].pop(option.key, None)
        else:
            self.changes[option.kind][option.key] = value

    def edit(self):
        row = self._selected()
        if not row:
            return
        option, original = row
        with ValueDialog(self, option, self._value(option, original), original) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.set(option, original, dialog.value)
        self._show_again()

    def reset(self):
        row = self._selected()
        if row and row[0].key in self.changes[row[0].kind]:
            self.set(*row, None)
            self._show_again()
            self._speak(t("advanced.was_reset"))

    def _show_again(self):
        """Update the line without moving the selection."""
        index = self.list.GetSelection()
        self.fill()
        self.list.SetSelection(min(max(index, 0), self.list.GetCount() - 1))
        self.list.SetFocus()

    def _on_cancel(self, _event):
        if self.changes != self._before:
            with wx.MessageDialog(self, t("advanced.discard"), t("app.name"),
                                  wx.OK | wx.CANCEL | wx.CANCEL_DEFAULT | wx.ICON_WARNING) as dialog:
                dialog.SetOKCancelLabels(t("advanced.discard.yes"), t("advanced.discard.no"))
                if dialog.ShowModal() != wx.ID_OK:
                    return
        self.EndModal(wx.ID_CANCEL)
