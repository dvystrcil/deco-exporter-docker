"""A local HTTP server that speaks enough of the Deco's `luci` API to log in.

conftest.FakeDecoClient replaces the library, so it cannot see a retry that
happens *inside* the library. This sits on the other side of the real client
and records what the router would receive.
"""

import base64
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from Crypto.Cipher import AES, PKCS1_v1_5
from Crypto.PublicKey import RSA
from Crypto.Util.Padding import pad

STOK = "fakestok"
KEY = RSA.generate(1024)  # test-only, made per run
LOGIN = "login?form=login"

# What to do with a path instead of answering it from `responses`.
STALL = "stall"  # say nothing until the client has timed out
ERROR = "error"  # answer, but with a non-zero error_code


class FakeDeco:
    def __init__(self, responses, stall_s=1.0):
        self.responses = responses
        self.stall_s = stall_s
        self.faults = {}
        self.requests = []
        self._aes = None
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                fake._handle(self)

            def log_message(self, *a):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()

    def count(self, path):
        return self.requests.count(path)

    # -- one request ------------------------------------------------------

    def _handle(self, h):
        body = h.rfile.read(int(h.headers.get("Content-Length", 0))).decode()
        url = urlsplit(h.path)
        path = url.path.split("/", 4)[4] + "?form=" + parse_qs(url.query)["form"][0]
        self.requests.append(path)

        fault = self.faults.get(path)
        if fault == STALL:
            time.sleep(self.stall_s)
            return
        if path == "login?form=keys":
            return self._send(h, {"result": {"password": self._public_key()}})
        if path == "login?form=auth":
            return self._send(h, {"result": {"key": self._public_key(), "seq": 1000}})
        if path == LOGIN:
            self._aes = self._session_key(body)
            return self._send_encrypted(h, {"error_code": 0, "result": {"stok": STOK}})
        if fault == ERROR:
            return self._send_encrypted(h, {"error_code": -1})
        self._send_encrypted(h, {"error_code": 0, "result": self.responses.get(path, {})})

    @staticmethod
    def _public_key():
        return [format(KEY.n, "x"), format(KEY.e, "x")]

    @staticmethod
    def _session_key(body):
        """The client picks the AES key and sends it inside the RSA-signed login."""
        sign = bytes.fromhex(parse_qs(body)["sign"][0])
        size = KEY.size_in_bytes()
        cipher = PKCS1_v1_5.new(KEY)
        text = b"".join(cipher.decrypt(sign[i:i + size], b"") for i in range(0, len(sign), size))
        k, i = re.match(r"k=(\w+)&i=(\w+)&", text.decode()).groups()
        return k.encode(), i.encode()

    def _send_encrypted(self, h, obj):
        k, i = self._aes
        raw = AES.new(k, AES.MODE_CBC, i).encrypt(pad(json.dumps(obj).encode(), 16))
        self._send(h, {"data": base64.b64encode(raw).decode()})

    @staticmethod
    def _send(h, obj):
        body = json.dumps(obj).encode()
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.send_header("Set-Cookie", "sysauth=fake; path=/")
        h.send_header("Content-Length", str(len(body)))
        h.end_headers()
        h.wfile.write(body)
