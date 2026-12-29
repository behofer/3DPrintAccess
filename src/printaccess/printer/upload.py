"""Copy a file to the printer: FTP with immediate TLS on port 990."""
import ftplib
import ssl

PORT = 990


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


def upload(address, access_code, context, file, name):
    ftp = _ImplicitFTPS(context=context)
    try:
        ftp.connect(address, PORT, timeout=30)
        ftp.login("bblp", access_code)
        ftp.prot_p()
        with open(file, "rb") as source:
            ftp.storbinary(f"STOR {name}", source)
        if ftp.size(name) != file.stat().st_size:
            raise UploadError
    except (OSError, EOFError, ftplib.Error):
        raise UploadError from None   # the original error could contain the address
    finally:
        ftp.close()
