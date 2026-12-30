"""Permanent connection to a real printer in the local network.

On its own it only asks for the status. Commands are sent by send(), and only the user triggers that.
"""
import itertools
import json
import socket
import ssl
import threading
import time

import paho.mqtt.client as mqtt

from .camera import snapshot
from .control import NotConnected
from .status import merge
from .upload import download_preview, upload

DISCOVERY_PORT = 2021
DISCOVERY_SECONDS = 20
MQTT_PORT = 8883
PUSH_ALL = {"pushing": {"sequence_id": "0", "command": "pushall"}}


class PortTaken(OSError):
    """Another program listens for printers and does not share."""


def tls_context():
    # The printer uses a self-signed certificate, so there is nothing to verify it against.
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def parse_announcement(data):
    """(serial, address, model id) from the printer's UDP announcement."""
    head = {}
    for line in data.decode(errors="replace").splitlines():
        key, separator, value = line.partition(":")
        if separator:
            head[key.strip().lower()] = value.strip()
    return head.get("usn"), head.get("location"), head.get("devmodel.bambu.com")


def find_address(serial, stop, seconds=DISCOVERY_SECONDS):
    """(address, model id) of this printer as soon as it announces itself, otherwise (None, None)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("", DISCOVERY_PORT))
        except OSError:
            raise PortTaken from None
        listener.settimeout(0.5)
        end = time.monotonic() + seconds
        while time.monotonic() < end and not stop.is_set():
            try:
                data, sender = listener.recvfrom(4096)
            except TimeoutError:
                continue
            found, address, model_id = parse_announcement(data)
            if found == serial:
                return address or sender[0], model_id
    return None, None


class PrinterConnection:
    """Calls on_report(raw), on_reply(reply) and on_problem(text_key) from a background thread."""

    def __init__(self, credentials, on_report, on_reply, on_problem):
        self.serial = credentials.serial
        self._address = None
        self.model_id = None       # known after the printer has been found
        self._code = credentials.access_code
        self._on_report, self._on_reply, self._on_problem = on_report, on_reply, on_problem
        self._raw = {}
        # Other programs see and use the same channel, so do not start at 1.
        self._numbers = itertools.count(20000 + int(time.time()) % 10000)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._client = None
        self._camera = threading.Lock()   # the camera serves one viewer at a time

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def close(self):
        self._stop.set()
        with self._lock:
            client, self._client = self._client, None
        if client:
            client.disconnect()
            client.loop_stop()

    def send(self, command):
        """Send a command, return its sequence number. Never queues: an old command must not run later."""
        client = self._client
        if client is None or not client.is_connected():
            raise NotConnected
        number = str(next(self._numbers))
        result = client.publish(f"device/{self.serial}/request",
                                json.dumps({"print": {**command, "sequence_id": number}}))
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            raise NotConnected
        return number

    def upload(self, file, name):
        """Copy a file to the printer. Blocks; raises UploadError."""
        upload(self._address, self._code, tls_context(), file, name)

    def snapshot(self):
        """JPEG from the camera. Blocks; raises CameraError."""
        with self._camera:
            return snapshot(self._address, self._code, tls_context())

    def preview(self, names, plate=1):
        """Preview picture (PNG) of a sliced file on the printer or None. Blocks; raises UploadError."""
        return download_preview(self._address, self._code, tls_context(), names, plate)

    def _problem(self, key):
        if not self._stop.is_set():
            self._on_problem(key)

    def _run(self):
        try:
            address, self.model_id = find_address(self.serial, self._stop)
            self._address = address
            if not address:
                self._problem("error.printer_not_found")
                return
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            client.username_pw_set("bblp", self._code)
            client.tls_set_context(tls_context())
            client.on_connect = self._connected
            client.on_disconnect = self._disconnected
            client.on_message = self._message
            with self._lock:
                if self._stop.is_set():
                    return
                client.connect(address, MQTT_PORT, 30)
                client.loop_start()   # reconnects on its own
                self._client = client
        except PortTaken:
            self._problem("error.port_taken")
        except OSError:
            self._problem("error.connection_failed")

    def _connected(self, client, _userdata, _flags, reason, _properties=None):
        if reason.is_failure:
            self._problem("error.login_refused")
            client.disconnect()   # retrying with the same code cannot help
            return
        self._raw = {}
        client.subscribe(f"device/{self.serial}/report")
        client.publish(f"device/{self.serial}/request", json.dumps(PUSH_ALL))

    def _disconnected(self, _client, _userdata, _flags, _reason, _properties=None):
        if self._raw:   # only if we were really connected, and only once per interruption
            self._raw = {}
            self._problem("error.connection_lost")

    def _message(self, _client, _userdata, message):
        try:
            report = json.loads(message.payload).get("print")
        except (ValueError, AttributeError):
            return
        if not isinstance(report, dict) or self._stop.is_set():
            return
        if report.get("command", "push_status") != "push_status":
            self._on_reply(report)
            return
        self._raw = merge(self._raw, report)
        if "gcode_state" in self._raw:
            self._on_report(self._raw)
