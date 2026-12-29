"""Set up the AI connection and read a description."""
import io
import threading

import wx

from .. import vision
from ..i18n import t

# Share of the picture that is cut off. On the A1 mini the plate starts about 13 percent from the left and reaches
# the right edge, and the print head is almost at the top. So there is not much to cut without losing the print.
CROP_LEFT, CROP_TOP = 0.10, 0.05


def crop(picture):
    """Cut off the left and upper edge of a JPEG."""
    image = wx.Image(io.BytesIO(picture), wx.BITMAP_TYPE_JPEG)
    width, height = image.GetSize()
    left, top = int(width * CROP_LEFT), int(height * CROP_TOP)
    part = image.GetSubImage(wx.Rect(left, top, width - left, height - top))
    part.SetOption(wx.IMAGE_OPTION_QUALITY, 90)
    stream = io.BytesIO()
    part.SaveFile(stream, wx.BITMAP_TYPE_JPEG)
    return stream.getvalue()


class VisionSettingsDialog(wx.Dialog):
    """Choose a provider; only the fields it needs are shown."""

    def __init__(self, parent, config):
        super().__init__(parent, title=t("vision.title"))
        outer = wx.BoxSizer(wx.VERTICAL)
        self._sizer = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        self._sizer.AddGrowableCol(1)
        self._labels = {}
        names = [provider.name for provider in vision.PROVIDERS] + [t("vision.provider.other")]
        self.provider = self._field("vision.provider", lambda: wx.Choice(self, choices=names))
        self.address = self._field("vision.address", lambda: wx.TextCtrl(self))
        self.key = self._field("vision.key", lambda: wx.TextCtrl(self, style=wx.TE_PASSWORD))
        self.model = self._field("vision.model", lambda: wx.ComboBox(self, size=(380, -1)))
        outer.Add(self._sizer, 0, wx.EXPAND | wx.ALL, 8)
        self.crop = wx.CheckBox(self, label=t("vision.crop"))
        self.crop.SetValue(config.crop)
        outer.Add(self.crop, 0, wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        save = wx.Button(self, wx.ID_OK, t("vision.save"))
        save.SetDefault()
        save.Bind(wx.EVT_BUTTON, self._on_save)
        self.get_key = wx.Button(self, label=t("vision.get_key"))
        self.get_key.Bind(wx.EVT_BUTTON, lambda _event: wx.LaunchDefaultBrowser(self._provider().key_page))
        for button in (save, self.get_key, wx.Button(self, wx.ID_CANCEL, t("button.cancel"))):
            row.Add(button, 0, wx.ALL, 4)
        outer.Add(row, 0, wx.ALL, 4)
        self.SetSizer(outer)

        known = vision.provider_for(config.address)
        self.provider.SetSelection(vision.PROVIDERS.index(known) if known else len(vision.PROVIDERS))
        self.provider.Bind(wx.EVT_CHOICE, lambda _event: self._show_provider())
        self._show_provider(config)
        self.provider.SetFocus()

    def _field(self, key, create):
        # The label has to be created first, that is where screen readers look for the name.
        self._labels[key] = wx.StaticText(self, label=t(key))
        self._sizer.Add(self._labels[key], 0, wx.ALIGN_CENTER_VERTICAL)
        control = create()
        self._sizer.Add(control, 1, wx.EXPAND)
        return control

    def _provider(self):
        """Selected provider or None for "other"."""
        index = self.provider.GetSelection()
        return vision.PROVIDERS[index] if index < len(vision.PROVIDERS) else None

    def _show_provider(self, config=None):
        """Fill the fields for the selected provider; config: the saved settings at the start."""
        provider = self._provider()
        address = config.address if config else provider.address if provider else ""
        self.address.SetValue(address)
        self.key.SetValue("")
        self.model.Set(provider.models if provider else [])
        self.model.SetValue(config.model if config else vision.saved_model(address))
        saved = bool(config.key if config else address and vision.saved_key(address))
        self._labels["vision.key"].SetLabel(t("vision.key_saved" if saved else "vision.key"))
        self._labels["vision.address"].Show(provider is None)
        self.address.Show(provider is None)
        needs_key = provider is None or bool(provider.key_page)
        self._labels["vision.key"].Show(needs_key)
        self.key.Show(needs_key)
        self.get_key.Show(bool(provider and provider.key_page))
        self.GetSizer().SetSizeHints(self)
        self.Layout()
        if provider and not provider.key_page:
            threading.Thread(target=self._load_ollama_models, args=(provider,), daemon=True).start()

    def _load_ollama_models(self, provider):
        names = vision.ollama_models(provider.address)

        def show():
            if self and names and self._provider() is provider:
                current = self.model.GetValue()
                self.model.Set(names)
                self.model.SetValue(current if current in names else names[0])
        wx.CallAfter(show)

    def read(self):
        """An empty key field keeps the saved key of exactly this address."""
        provider = self._provider()
        address = provider.address if provider else self.address.GetValue().strip().rstrip("/")
        key = self.key.GetValue().strip()
        if not key and address and (provider is None or provider.key_page):
            key = vision.saved_key(address)
        return vision.Config(address, self.model.GetValue().strip(), self.crop.GetValue(), key)

    def _problem(self, config):
        """(key of a text, field to correct) or None"""
        problem = vision.check_address(config.address)
        if problem:
            return problem, self.address
        if not config.key and not config.local:
            return "vision.error.no_key", self.key
        if not config.model:
            return "vision.no_model", self.model
        try:
            vision.save_config(config)
        except vision.VisionError as error:
            return error.args[0], self.key
        return None

    def _on_save(self, _event):
        problem = self._problem(self.read())
        if problem:
            text, field = problem
            wx.MessageBox(t(text), t("app.name"), wx.OK | wx.ICON_ERROR, self)
            field.SetFocus()
            return
        self.EndModal(wx.ID_OK)


class DescriptionDialog(wx.Dialog):
    """The description as a text field, so that it can be read line by line. Returns wx.ID_SAVEAS or cancel."""

    def __init__(self, parent, text):
        super().__init__(parent, title=t("vision.result"), style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        sizer, row = wx.BoxSizer(wx.VERTICAL), wx.BoxSizer(wx.HORIZONTAL)
        sizer.Add(wx.StaticText(self, label=t("vision.description")), 0, wx.LEFT | wx.TOP, 8)
        self.text = wx.TextCtrl(self, value=f"{text}\n\n{t('vision.can_be_wrong')}", size=(620, 280),
                                style=wx.TE_MULTILINE | wx.TE_READONLY)
        sizer.Add(self.text, 1, wx.EXPAND | wx.ALL, 8)
        save = wx.Button(self, wx.ID_SAVEAS, t("vision.save_picture"))
        save.Bind(wx.EVT_BUTTON, lambda _event: self.EndModal(wx.ID_SAVEAS))
        row.Add(save, 0, wx.ALL, 4)
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.close")), 0, wx.ALL, 4)
        sizer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(sizer)
        self.text.SetFocus()
        self.text.SetInsertionPoint(0)
