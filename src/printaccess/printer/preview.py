"""Find the preview picture at the start of a sliced file while it is still being transferred.

The printer sends about 90 KB per second and cannot start in the middle of a file. Bambu Studio writes the picture
first, so the beginning is enough. No network here.
"""
import struct
import zlib

ENOUGH = 1_500_000      # bytes; if there is no picture by then, there is none at the start
_HEADER = b"PK\x03\x04"
_PNG = b"\x89PNG\r\n\x1a\n"


def _png_length(data):
    """Length of the PNG at the start of data, None if it is not complete yet."""
    position = len(_PNG)
    while position + 8 <= len(data):
        length = struct.unpack(">I", data[position:position + 4])[0]
        last = data[position + 4:position + 8] == b"IEND"
        position += 12 + length
        if last:
            return position if position <= len(data) else None
    return None


def find(data, plate=1):
    """The PNG of this plate, or None if it is not (completely) in data."""
    name = f"Metadata/plate_{plate}.png".encode()
    start = data.find(name)
    while start >= 30:
        header = data[start - 30:start]
        if header.startswith(_HEADER):
            method, extra = struct.unpack("<H", header[8:10])[0], struct.unpack("<H", header[28:30])[0]
            content = bytes(data[start + len(name) + extra:])
            if method == 8:
                unpacker = zlib.decompressobj(-15)
                try:
                    content = unpacker.decompress(content, 20_000_000)
                except zlib.error:
                    return None
            if content.startswith(_PNG):
                length = _png_length(content)
                return content[:length] if length else None
        start = data.find(name, start + 1)
    return None
