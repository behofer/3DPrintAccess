"""Copy a file to or from the printer: FTP with immediate TLS on port 990."""
import ftplib
import ssl

from . import preview

PORT = 990
FOLDERS = ("", "cache/")      # prints of this app, prints of Bambu Studio and the cloud


class UploadError(Exception):
    pass


class _ImplicitFTPS(ftplib.FTP_TLS):
    """ftplib only knows explicit TLS. The printer also has two habits of its own, see below."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sock = None

    @property
    def sock(self):
        return self._sock

    @sock.setter
    def sock(self, value):
        if value is not None and not isinstance(value, ssl.SSLSocket):
            value = self.context.wrap_socket(value)
        self._sock = value

    def ntransfercmd(self, cmd, rest=None):
        # Habit 1: the data channel must reuse the TLS session of the control channel.
        connection, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        return self.context.wrap_socket(connection, server_hostname=self.host, session=self.sock.session), size

    def storbinary(self, cmd, fp, blocksize=65536):
        # Habit 2: the printer never answers the end of TLS, so there is no unwrap() here.
        self.voidcmd("TYPE I")
        with self.transfercmd(cmd) as connection:
            while block := fp.read(blocksize):
                connection.sendall(block)
        return self.voidresp()

    def preview(self, name, plate):
        """Preview picture from the start of a sliced file or None. The connection is not usable afterwards."""
        self.voidcmd("TYPE I")
        data = bytearray()
        with self.transfercmd(f"RETR {name}") as connection:
            while len(data) < preview.ENOUGH and (block := connection.recv(65536)):
                data += block
                picture = preview.find(data, plate)
                if picture:
                    return picture
        return None


def _login(ftp, address, access_code):
    ftp.connect(address, PORT, timeout=30)
    ftp.login("bblp", access_code)
    ftp.prot_p()


def download_preview(address, access_code, context, names, plate=1):
    """Preview picture (PNG) of the first of these files that exists, or None. Only reads.

    Blocks; raises UploadError.
    """
    ftp = _ImplicitFTPS(context=context)
    try:
        _login(ftp, address, access_code)
        for name in (folder + name for name in names for folder in FOLDERS):
            try:
                ftp.size(name)
            except ftplib.error_perm:
                continue     # does not exist
            return ftp.preview(name, plate)
        return None
    except (OSError, EOFError, ftplib.Error):
        raise UploadError from None   # the original error could contain the address
    finally:
        ftp.close()


def upload(address, access_code, context, file, name):
    ftp = _ImplicitFTPS(context=context)
    try:
        _login(ftp, address, access_code)
        with open(file, "rb") as source:
            ftp.storbinary(f"STOR {name}", source)
        if ftp.size(name) != file.stat().st_size:
            raise UploadError
    except (OSError, EOFError, ftplib.Error):
        raise UploadError from None   # the original error could contain the address
    finally:
        ftp.close()
