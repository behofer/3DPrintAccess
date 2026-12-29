"""Choose profiles and change the most important values, then read the result."""
import wx

from .. import settings
from ..i18n import t
from ..profiles import first
from ..slicing import Job

SUPPORT = ("0", "1")
BRIM = ("auto_brim", "no_brim", "outer_only")


class SliceDialog(wx.Dialog):
    def __init__(self, parent, source, library, printer):
        super().__init__(parent, title=t("slice.title", file=source.name))
        self.source, self.library = source, library
        self.job = None
        remembered = settings.load()
        self._sizer = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        self._sizer.AddGrowableCol(1)

        own, system = library.names("machine")
        self.printer = self._choice("slice.printer", own + system, printer or remembered.get("printer"))
        self.process = self._choice("slice.process", [], None)
        self.filament = self._choice("slice.filament", [], None)
        self.layer_height = self._text("slice.layer_height")
        self.infill = self._text("slice.infill")
        self.walls = self._text("slice.walls")
        self.support = self._choice("slice.support", [t(f"slice.support.{value}") for value in SUPPORT], None)
        self.brim = self._choice("slice.brim", [t(f"slice.brim.{value}") for value in BRIM], None)
        self.is_stl = source.suffix.lower() == ".stl"
        if self.is_stl:   # Bambu Studio cannot copy a 3MF on the command line
            self.count, self.scale = self._text("slice.count", "1"), self._text("slice.scale", "100")

        self.printer.Bind(wx.EVT_CHOICE, lambda _event: self._fill_profiles({}))
        self.process.Bind(wx.EVT_CHOICE, lambda _event: self._fill_values())
        self._fill_profiles(remembered)

        outer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        outer.Add(self._sizer, 1, wx.EXPAND | wx.ALL, 8)
        start = wx.Button(self, wx.ID_OK, t("slice.start"))
        start.SetDefault()
        start.Bind(wx.EVT_BUTTON, self._on_start)
        row.Add(start, 0, wx.ALL, 4)
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.cancel")), 0, wx.ALL, 4)
        outer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(outer)
        self.process.SetFocus()

    def _label(self, key):
        self._sizer.Add(wx.StaticText(self, label=t(key)), 0, wx.ALIGN_CENTER_VERTICAL)

    def _choice(self, key, names, selected):
        self._label(key)
        choice = wx.Choice(self, choices=names, size=(380, -1))
        self._select(choice, selected)
        self._sizer.Add(choice, 1, wx.EXPAND)
        return choice

    def _text(self, key, value=""):
        self._label(key)
        text = wx.TextCtrl(self, value=value)
        self._sizer.Add(text, 1, wx.EXPAND)
        return text

    @staticmethod
    def _select(choice, name):
        if choice.GetCount():
            index = choice.FindString(name, caseSensitive=True) if name else wx.NOT_FOUND
            choice.SetSelection(0 if index == wx.NOT_FOUND else index)

    def _fill_profiles(self, remembered):
        printer = self.printer.GetStringSelection()
        machine = self.library.flat("machine", printer) if printer else {}
        for choice, kind, default in ((self.process, "process", machine.get("default_print_profile")),
                                      (self.filament, "filament", first(machine.get("default_filament_profile")))):
            own, system = self.library.names(kind, printer) if printer else ([], [])
            choice.Set(own + system)
            wanted = remembered.get(kind)
            self._select(choice, wanted if wanted in own + system else default)
        self._fill_values()

    def _fill_values(self):
        name = self.process.GetStringSelection()
        self.profile = self.library.flat("process", name) if name else {}
        self.layer_height.SetValue(str(self.profile.get("layer_height", "")))
        self.infill.SetValue(str(self.profile.get("sparse_infill_density", "")).rstrip("%"))
        self.walls.SetValue(str(self.profile.get("wall_loops", "")))
        self.support.SetSelection(SUPPORT.index("1" if self.profile.get("enable_support") == "1" else "0"))
        brim = self.profile.get("brim_type", BRIM[0])
        # A profile may use a kind of brim that we do not offer. Then nothing is selected and nothing changed.
        self.brim.SetSelection(BRIM.index(brim) if brim in BRIM else wx.NOT_FOUND)

    def _number(self, field, key, low, high, kind=float):
        try:
            value = kind(field.GetValue().strip().rstrip("%").strip().replace(",", "."))
            if low <= value <= high:
                return value
        except ValueError:
            pass
        wx.MessageBox(t("slice.bad_number", field=t(key).replace("&", "").rstrip(":"), low=low, high=high),
                      t("app.name"), wx.OK | wx.ICON_ERROR, self)
        field.SetFocus()
        field.SelectAll()
        return None

    def _on_start(self, _event):
        job = self.read()
        if job:
            self.job = job
            settings.save(printer=job.printer, process=job.process, filament=job.filament)
            self.EndModal(wx.ID_OK)

    def read(self):
        """The job, or None if a value is wrong."""
        printer, process, filament = (choice.GetStringSelection()
                                      for choice in (self.printer, self.process, self.filament))
        if not (printer and process and filament):
            wx.MessageBox(t("slice.no_profiles"), t("app.name"), wx.OK | wx.ICON_ERROR, self)
            return None
        nozzle = float(first(self.library.flat("machine", printer).get("nozzle_diameter", "0.4")))
        numbers = []
        fields = [(self.layer_height, "slice.layer_height", 0.04, nozzle, float),
                  (self.infill, "slice.infill", 0, 100, float), (self.walls, "slice.walls", 0, 50, int)]
        if self.is_stl:
            fields += [(self.count, "slice.count", 1, 200, int), (self.scale, "slice.scale", 1, 10000, float)]
        for field in fields:
            number = self._number(*field)
            if number is None:
                return None
            numbers.append(number)
        layer_height, infill, walls, *rest = numbers
        values = {"layer_height": f"{layer_height:g}", "sparse_infill_density": f"{infill:g}%",
                  "wall_loops": str(walls), "enable_support": SUPPORT[self.support.GetSelection()]}
        if self.brim.GetSelection() != wx.NOT_FOUND:
            values["brim_type"] = BRIM[self.brim.GetSelection()]
        defaults = {"brim_type": BRIM[0], "enable_support": "0", **self.profile}
        changes = {key: value for key, value in values.items() if value != str(defaults.get(key))}
        count, scale = rest or (1, 100)
        return Job(self.source, printer, process, filament, changes, count, scale / 100)


PRINT, SAVE = wx.ID_PRINT, wx.ID_SAVEAS


class ResultDialog(wx.Dialog):
    """Shows the result; returns PRINT, SAVE or wx.ID_CANCEL."""

    def __init__(self, parent, lines):
        super().__init__(parent, title=t("result.title"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(wx.StaticText(self, label=t("result.list")), 0, wx.LEFT | wx.TOP, 8)
        self.list = wx.ListBox(self, choices=lines, size=(600, 200))
        self.list.SetSelection(0)
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)
        for identifier, key in ((PRINT, "result.print"), (SAVE, "result.save")):
            button = wx.Button(self, identifier, t(key))
            button.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(event.GetId()))
            row.Add(button, 0, wx.ALL, 4)
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.close")), 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(sizer)
        self.list.SetFocus()
