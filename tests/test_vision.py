import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from printaccess import i18n, settings, vision


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    i18n.set_language("de")
    monkeypatch.setattr(settings, "_file", lambda: tmp_path / "settings.json")


@pytest.fixture
def server():
    """Small OpenAI compatible server. server.reply = (status, body or bytes, headers)"""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            self.server.requests.append((self.path, dict(self.headers), json.loads(body)))
            time.sleep(self.server.delay)
            code, data, headers = self.server.reply
            self.send_response(code)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data if isinstance(data, bytes) else json.dumps(data).encode())

        def do_GET(self):
            self.send_response(200 if self.path == "/api/tags" else 404)
            self.end_headers()
            self.wfile.write(json.dumps(self.server.tags).encode())

        def log_message(self, *_args):
            pass
    result = HTTPServer(("127.0.0.1", 0), Handler)
    result.delay = 0
    result.requests, result.reply = [], (200, {"choices": [{"message": {"content": " Sieht gut aus. "}}]}, {})
    threading.Thread(target=result.serve_forever, daemon=True).start()
    result.config = vision.Config(f"http://127.0.0.1:{result.server_port}/v1", "some/model", False, "secret")
    yield result
    result.shutdown()
    result.server_close()


def test_describe(server):
    assert vision.describe(server.config, b"JPEG", "Drucker druckt.", True) == "Sieht gut aus."
    (path, headers, body), = server.requests
    assert path == "/v1/chat/completions" and headers["Authorization"] == "Bearer secret"
    text, image = body["messages"][0]["content"]
    assert "German" in text["text"] and "Drucker druckt." in text["text"] and "comes out of the nozzle" in text["text"]
    assert base64.b64decode(image["image_url"]["url"].split(",")[1]) == b"JPEG"


@pytest.mark.parametrize("reply, key", [
    ((401, {}, {}), "vision.error.key"), ((402, {}, {}), "vision.error.credit"),
    ((404, {}, {}), "vision.error.model"), ((429, {}, {}), "vision.error.busy"),
    ((400, {"error": {"message": "API key not valid."}}, {}), "vision.error.key"),
    ((500, {}, {}), "vision.error.http"), ((200, b"<html>", {}), "vision.error.answer"),
    ((200, {"choices": []}, {}), "vision.error.answer"),
    ((200, {"choices": [{"message": {"content": None}}]}, {}), "vision.error.answer"),
    ((302, {}, {"Location": "http://127.0.0.1:1/"}), "vision.error.http"),   # the key must not travel on
])
def test_errors_are_explained(server, reply, key):
    server.reply = reply
    with pytest.raises(vision.VisionError) as error:
        vision.describe(server.config, b"x", "")
    assert error.value.args[0] == key
    assert i18n.t(key, **error.value.args[1])
    assert len(server.requests) == (2 if reply[0] == 400 else 1)   # 400: tried again without reasoning_effort


def test_openai_gets_the_new_name_for_the_limit():
    for provider in vision.PROVIDERS:
        body = vision.request_body(vision.Config(provider.address, "m", False), b"x", "", False)
        assert ("max_completion_tokens" in body) == (provider.name == "OpenAI") != ("max_tokens" in body)


def test_ollama_models(server):
    server.tags = {"models": [{"name": "sees", "capabilities": ["vision"]}, {"name": "blind", "capabilities": []}]}
    assert vision.ollama_models(server.config.address) == ["sees"]
    server.tags = []
    assert vision.ollama_models(server.config.address) == []
    assert vision.ollama_models("http://127.0.0.1:1/v1") == []


def test_slow_service_is_not_called_unreachable(server, monkeypatch):
    monkeypatch.setattr(vision, "LOCAL_TIMEOUT_SECONDS", 0.2)
    server.delay = 1
    with pytest.raises(vision.VisionError) as error:
        vision.describe(server.config, b"x", "")
    assert error.value.args[0] == "vision.error.timeout"


def test_thinking_is_only_switched_off_for_local_models(server):
    def body(address):
        return vision.request_body(vision.Config(address, "m", False), b"x", "", False)
    assert body("http://localhost:11434/v1")["reasoning_effort"] == "none"
    assert "reasoning_effort" not in body(vision.DEFAULT_ADDRESS)
    server.reply = (400, {}, {})                # a server that does not know the value
    with pytest.raises(vision.VisionError):
        vision.describe(server.config, b"x", "")
    assert ["reasoning_effort" in request[2] for request in server.requests] == [True, False]


def test_unreachable_service():
    with pytest.raises(vision.VisionError) as error:
        vision.describe(vision.Config("http://127.0.0.1:1/v1", "m", False), b"x", "")
    assert error.value.args == ("vision.error.network", {"host": "127.0.0.1"})


@pytest.mark.parametrize("address, problem", [
    ("https://openrouter.ai/api/v1", None), ("http://localhost:11434/v1", None), ("http://192.168.1.5/v1", None),
    ("http://example.org/v1", "vision.error.needs_https"), ("openrouter.ai", "vision.error.bad_address"),
    ("file:///c:/x", "vision.error.bad_address")])
def test_addresses(address, problem):
    assert vision.check_address(address) == problem


def test_consent_is_per_service_and_not_needed_at_home():
    service = vision.Config("https://openrouter.ai/api/v1", "m", False)
    assert not vision.consent_given(service)
    vision.remember_consent(service)
    assert vision.consent_given(service)
    assert not vision.consent_given(vision.Config("https://example.org", "m", False))
    assert vision.consent_given(vision.Config("http://localhost:11434/v1", "m", False))


def test_key_is_not_in_the_settings_file(monkeypatch):
    monkeypatch.setattr(vision.keyring, "set_password", lambda *_args: None)
    config = vision.Config(vision.DEFAULT_ADDRESS, "m", True, "secret")
    vision.save_config(config)
    assert "secret" not in settings._file().read_text(encoding="utf-8") and "secret" not in repr(config)
