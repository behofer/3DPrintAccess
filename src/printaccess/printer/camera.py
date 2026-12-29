"""One picture from the camera of the A1 and P1 series: TLS on port 6000, login, then JPEGs in a row.

Other series probably use a different protocol; nobody has tried that yet.
"""
import socket
import struct

PORT = 6000
MAX_BYTES = 20_000_000


class CameraError(Exception):
    pass


def _read(connection, count):
    data = b""
    while len(data) < count:
        part = connection.recv(count - len(data))
        if not part:
            raise CameraError
        data += part
    return data


def snapshot(address, access_code, context):
    login = (struct.pack("<4I", 0x40, 0x3000, 0, 0) + b"bblp".ljust(32, b"\0")
             + access_code.encode().ljust(32, b"\0"))
    try:
        with socket.create_connection((address, PORT), timeout=10) as raw, context.wrap_socket(raw) as connection:
            connection.settimeout(15)
            connection.sendall(login)
            for _ in range(2):   # the first picture can be old
                size = struct.unpack("<I", _read(connection, 16)[:4])[0]
                if size > MAX_BYTES:
                    raise CameraError
                picture = _read(connection, size)
    except OSError:
        raise CameraError from None   # the original error could contain the address
    if not picture.startswith(b"\xff\xd8"):
        raise CameraError
    return picture
