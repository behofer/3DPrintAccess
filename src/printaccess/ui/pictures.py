"""Pictures as JPEG, the way AI services want them. Can be used on background threads."""
import io

import numpy as np
import wx

# Share of the picture that is cut off. On the A1 mini the plate starts about 13 percent from the left and reaches
# the right edge, and the print head is almost at the top. So there is not much to cut without losing the print.
CROP_LEFT, CROP_TOP = 0.10, 0.05


def _jpeg(image):
    image.SetOption(wx.IMAGE_OPTION_QUALITY, 90)
    stream = io.BytesIO()
    image.SaveFile(stream, wx.BITMAP_TYPE_JPEG)
    return stream.getvalue()


def crop(picture):
    """Cut off the left and upper edge of a JPEG."""
    image = wx.Image(io.BytesIO(picture), wx.BITMAP_TYPE_JPEG)
    width, height = image.GetSize()
    left, top = int(width * CROP_LEFT), int(height * CROP_TOP)
    part = image.GetSubImage(wx.Rect(left, top, width - left, height - top))
    return _jpeg(part)


def from_drawing(picture):
    """JPEG of an array (height, width, 3) or of a PNG, transparent parts become white."""
    if not isinstance(picture, bytes):
        height, width, _colours = picture.shape
        return _jpeg(wx.Image(width, height, picture.tobytes()))
    image = wx.Image(io.BytesIO(picture), wx.BITMAP_TYPE_PNG)
    if image.HasAlpha():
        colours = np.frombuffer(bytes(image.GetData()), np.uint8).reshape(-1, 3).astype(np.uint16)
        opacity = np.frombuffer(bytes(image.GetAlpha()), np.uint8).reshape(-1, 1).astype(np.uint16)
        mixed = (colours * opacity + 255 * (255 - opacity)) // 255
        image = wx.Image(image.GetWidth(), image.GetHeight(), mixed.astype(np.uint8).tobytes())
    return _jpeg(image)
