"""HTTPS CONNECT gateway. Only enrolled public hosts are reachable."""
import ipaddress
import os
import re
import select
import socket
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler

HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,62})(?:\.[a-z0-9](?:[a-z0-9-]{0,62}))+")
CAPACITY = threading.BoundedSemaphore(24)


def allowed_hosts(value):
    names = {name.strip().lower() for name in value.split(",") if name.strip()}
    if not names or len(names) > 64 or any(len(name) > 253 or not HOSTNAME.fullmatch(name) for name in names):
        raise ValueError("Set allowed HTTPS destinations as exact DNS names")
    return names


ALLOWED = allowed_hosts(os.environ.get("BUBBLEWRAP_HTTPS_HOSTS", "example.com,www.iana.org"))


class LimitedProxy(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def process_request(self, request, client_address):
        if not CAPACITY.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            CAPACITY.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            CAPACITY.release()


class HttpsProxy(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(8)

    def log_message(self, *_):
        pass

    def do_CONNECT(self):
        name, sep, port = self.path.lower().partition(":")
        if not sep or port != "443" or name not in ALLOWED:
            self.send_error(403)
            return
        try:
            addresses = socket.getaddrinfo(name, 443, socket.AF_INET, socket.SOCK_STREAM)
            resolved = list(dict.fromkeys(item[4][0] for item in addresses))
        except OSError:
            self.send_error(502, "HTTPS host resolution failed")
            return
        if not resolved or not all(
            ipaddress.IPv4Address(ip).is_global and not ipaddress.IPv4Address(ip).is_multicast
            for ip in resolved
        ):
            self.send_error(403)
            return
        for ip in resolved[:4]:
            try:
                remote = socket.create_connection((ip, 443), timeout=3)
                remote.settimeout(8)
                break
            except OSError:
                continue
        else:
            self.send_error(502, "HTTPS upstream unreachable")
            return
        with remote:
            self.send_response(200)
            self.end_headers()
            self.wfile.flush()
            end = time.monotonic() + 120
            try:
                while time.monotonic() < end:
                    readable, _, _ = select.select([self.connection, remote], [], [], 4)
                    for source in readable:
                        data = source.recv(65536)
                        if not data:
                            return
                        (remote if source is self.connection else self.connection).sendall(data)
            except OSError:
                return
