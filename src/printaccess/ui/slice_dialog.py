"""Choose profiles and change values, then read the result."""
import wx

from .. import model, options, render, settings
from ..i18n import t
from ..profiles import first
from ..slicing import Job, SliceError
from .advanced_dialog import AdvancedDialog

SUPPORT = ("0", "1")
BRIM = ("auto_brim", "no_brim", "outer_only")
KINDS = ("process", "filament")
DESCRIBE_KEY = (wx.ACCEL_CTRL, ord("B"))


def add_describe_button(dialog, row, describe):
    """Button and Ctrl+B: the menu of the main window does not work while a dialog is open."""
    button = wx.Button(dialog, label=t("object.describe"))
    dialog.Bind(wx.EVT_BUTTON, lambda _event: describe(), button)
    dialog.SetAcceleratorTable(wx.AcceleratorTable([(*DESCRIBE_KEY, button.GetId())]))
    row.Add(button, 0, wx.ALL, 4)
    return button


class SliceDialog(wx.Dialog):
    def __init__(self, parent, source, library, printer):
        super().__init__(parent, title=t("slice.title", file=source.name))
        self.window = parent
        self.advanced = {kind: {} for kind in KINDS}      # changes without a field in this dialog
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
        self.count, self.scale = self._text("slice.count", "1"), self._text("slice.scale", "100")

        self.printer.Bind(wx.EVT_CHOICE, lambda _event: self._fill_profiles({}))
        self.process.Bind(wx.EVT_CHOICE, lambda _event: self._fill_values())
        self.filament.Bind(wx.EVT_CHOICE, lambda _event: self._forget_advanced("filament"))
        outer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        outer.Add(self._sizer, 1, wx.EXPAND | wx.ALL, 8)
        start = wx.Button(self, wx.ID_OK, t("slice.start"))
        start.SetDefault()
        start.Bind(wx.EVT_BUTTON, self._on_start)
        self.more = wx.Button(self, label=t("slice.advanced"))
        self.more.Bind(wx.EVT_BUTTON, lambda _event: self.show_advanced())
        fill = wx.Button(self, label=t("slice.fill"))
        fill.Bind(wx.EVT_BUTTON, lambda _event: self.fill_plate())
        row.Add(fill, 0, wx.ALL, 4)
        row.Add(self.more, 0, wx.ALL, 4)
        row.Add(start, 0, wx.ALL, 4)
        add_describe_button(self, row, self.describe)
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.cancel")), 0, wx.ALL, 4)
        outer.Add(row, 0, wx.ALL, 4)
        self._fill_profiles(remembered)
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
        self._forget_advanced("filament")
        self._fill_values()

    def _forget_advanced(self, kind):
        """Values for one profile can be wrong for another, a temperature for example."""
        if self.advanced[kind]:
            self.window.speak(t("slice.advanced_dropped", count=len(self.advanced[kind])))
            self.advanced[kind] = {}
        self._count_advanced()

    def _count_advanced(self):
        count = sum(map(len, self.advanced.values()))
        self.more.SetLabel(t("slice.advanced_count", count=count) if count else t("slice.advanced"))

    def _fill_values(self):
        name = self.process.GetStringSelection()
        self.profile = self.library.flat("process", name) if name else {}
        self._forget_advanced("process")
        self._show_values(self.profile)

    def _show_values(self, profile):
        self.layer_height.SetValue(str(profile.get("layer_height", "")))
        self.infill.SetValue(str(profile.get("sparse_infill_density", "")).rstrip("%"))
        self.walls.SetValue(str(profile.get("wall_loops", "")))
        self.support.SetSelection(SUPPORT.index("1" if profile.get("enable_support") == "1" else "0"))
        brim = profile.get("brim_type", BRIM[0])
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

    def show_advanced(self):
        """The fields of this dialog and the list show the same values."""
        job = self.read()
        if job is None:
            return
        profiles = {"process": self.profile, "filament": self.library.flat("filament", job.filament)}
        with AdvancedDialog(self, profiles, {"process": job.changes, "filament": job.filament_changes},
                            self.window.speak) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.take(dialog.changes)
        self.more.SetFocus()

    def take(self, changes):
        """Changes from the advanced settings."""
        process = changes["process"]
        self._show_values({**self.profile, **process})
        own = {"layer_height", "sparse_infill_density", "wall_loops", "enable_support"}
        if self.brim.GetSelection() != wx.NOT_FOUND:
            own.add("brim_type")
        self.advanced = {"process": {key: value for key, value in process.items() if key not in own},
                         "filament": dict(changes["filament"])}
        self._count_advanced()

    def fill_plate(self):
        """As many copies as fit on one plate."""
        job = self.read()
        if job:
            self.window.find_room(job, self._set_count)

    def _set_count(self, count):
        if self:      # the dialog may be closed by now
            self.count.SetValue(str(count))
            self.window.speak(t("slice.filled", count=count))

    def describe(self):
        """Have the AI describe the object."""
        source = self.source
        facts = [f"File name: {source.name}",
                 f"Supports switched on: {'yes' if self.support.GetSelection() else 'no'}",
                 f"Layer height in mm: {self.layer_height.GetValue()}",
                 f"Filament: {self.filament.GetStringSelection()}", f"Printer: {self.printer.GetStringSelection()}"]
        if self.scale.GetValue().strip() not in ("", "100"):
            facts.append(f"It will be scaled to {self.scale.GetValue()} percent, the size below is without that.")

        def draw():
            try:
                mesh = render.Mesh(model.read(source))
            except model.ModelError as error:
                raise SliceError(*error.args) from None
            low, high = mesh.bounds()
            size = " x ".join(f"{value:.1f}" for value in high - low)
            return render.draw(mesh), [*facts, f"Width x depth x height in mm: {size}"], True
        self.window.describe_object(draw)

    def _accept_temperatures(self, job):
        """Warn about unusual temperatures. The user decides."""
        profile = self.library.flat("filament", job.filament)
        found = options.temperature_warnings(profile, job.filament_changes)
        return not found or self.window.confirm("temperature", low=found[0][1], high=found[0][2],
                                                value=", ".join(str(value) for value, _low, _high in found))

    def _on_start(self, _event):
        job = self.read()
        if job and self._accept_temperatures(job):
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
                  (self.infill, "slice.infill", 0, 100, float), (self.walls, "slice.walls", 0, 50, int),
                  (self.count, "slice.count", 1, 1000, int), (self.scale, "slice.scale", 1, 10000, float)]
        for field in fields:
            number = self._number(*field)
            if number is None:
                return None
            numbers.append(number)
        layer_height, infill, walls, count, scale = numbers
        values = {"layer_height": f"{layer_height:g}", "sparse_infill_density": f"{infill:g}%",
                  "wall_loops": str(walls), "enable_support": SUPPORT[self.support.GetSelection()]}
        if self.brim.GetSelection() != wx.NOT_FOUND:
            values["brim_type"] = BRIM[self.brim.GetSelection()]
        defaults = {"brim_type": BRIM[0], "enable_support": "0", **self.profile}
        changes = {key: value for key, value in values.items() if value != str(defaults.get(key))}
        extra = {key: value for key, value in self.advanced["process"].items()
                 if key != "brim_type" or self.brim.GetSelection() == wx.NOT_FOUND}
        return Job(self.source, printer, process, filament, {**changes, **extra}, count, scale / 100,
                   dict(self.advanced["filament"]))


PRINT, SAVE = wx.ID_PRINT, wx.ID_SAVEAS


class ResultDialog(wx.Dialog):
    """Shows the result; returns PRINT, SAVE or wx.ID_CANCEL.

    plates: [(name, lines)]. self.index is the chosen one. describe(index) has the object described.
    """

    def __init__(self, parent, plates, describe, index=0):
        super().__init__(parent, title=t("result.title"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        self.index, self._plates = index, plates
        if len(plates) > 1:
            sizer.Add(wx.StaticText(self, label=t("result.choose_plate")), 0, wx.LEFT | wx.TOP, 8)
            self.plate = wx.Choice(self, choices=[name for name, _lines in plates])
            self.plate.SetSelection(index)
            self.plate.Bind(wx.EVT_CHOICE, lambda _event: self._show(self.plate.GetSelection()))
            sizer.Add(self.plate, 0, wx.EXPAND | wx.ALL, 8)
        sizer.Add(wx.StaticText(self, label=t("result.list")), 0, wx.LEFT | wx.TOP, 8)
        self.list = wx.ListBox(self, size=(600, 200))
        self._show(index)
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 8)
        for identifier, key in ((PRINT, "result.print"), (SAVE, "result.save")):
            button = wx.Button(self, identifier, t(key))
            button.Bind(wx.EVT_BUTTON, lambda event: self.EndModal(event.GetId()))
            row.Add(button, 0, wx.ALL, 4)
        add_describe_button(self, row, lambda: describe(self.index))
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.close")), 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(sizer)
        self.list.SetFocus()

    def _show(self, index):
        self.index = index
        self.list.Set(self._plates[index][1])
        self.list.SetSelection(0)
