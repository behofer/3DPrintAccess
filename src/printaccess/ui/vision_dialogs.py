"""Set up the AI connection and read a description."""
import io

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
    def __init__(self, parent, config):
        super().__init__(parent, title=t("vision.title"))
        self._old = config
        outer = wx.BoxSizer(wx.VERTICAL)
        self._sizer = wx.FlexGridSizer(cols=2, vgap=6, hgap=8)
        self._sizer.AddGrowableCol(1)
        self.key = self._text("vision.key_saved" if config.key else "vision.key", "", wx.TE_PASSWORD)
        self.model = self._text("vision.model", config.model)
        self.address = self._text("vision.address", config.address)
        outer.Add(self._sizer, 0, wx.EXPAND | wx.ALL, 8)
        self.crop = wx.CheckBox(self, label=t("vision.crop"))
        self.crop.SetValue(config.crop)
        outer.Add(self.crop, 0, wx.ALL, 8)
        row = wx.BoxSizer(wx.HORIZONTAL)
        save = wx.Button(self, wx.ID_OK, t("vision.save"))
        save.SetDefault()
        save.Bind(wx.EVT_BUTTON, self._on_save)
        row.Add(save, 0, wx.ALL, 4)
        row.Add(wx.Button(self, wx.ID_CANCEL, t("button.cancel")), 0, wx.ALL, 4)
        outer.Add(row, 0, wx.ALL, 4)
        self.SetSizerAndFit(outer)
        self.key.SetFocus()

    def _text(self, key, value, style=0):
        self._sizer.Add(wx.StaticText(self, label=t(key)), 0, wx.ALIGN_CENTER_VERTICAL)
        text = wx.TextCtrl(self, value=value, size=(380, -1), style=style)
        self._sizer.Add(text, 1, wx.EXPAND)
        return text

    def read(self):
        """An empty key field keeps the saved key, but only for the same address."""
        address = self.address.GetValue().strip().rstrip("/") or vision.DEFAULT_ADDRESS
        key = self.key.GetValue().strip()
        if not key and address == self._old.address:
            key = self._old.key
        return vision.Config(address, self.model.GetValue().strip() or vision.DEFAULT_MODEL,
                             self.crop.GetValue(), key)

    def _on_save(self, _event):
        config = self.read()
        problem, field = vision.check_address(config.address), self.address
        if not problem and not config.key and not config.local:
            problem, field = "vision.error.no_key", self.key
        if not problem:
            try:
                vision.save_config(config)
            except vision.VisionError as error:
                problem, field = error.args[0], self.key
        if problem:
            wx.MessageBox(t(problem), t("app.name"), wx.OK | wx.ICON_ERROR, self)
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
