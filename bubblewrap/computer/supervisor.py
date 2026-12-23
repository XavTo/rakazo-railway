"""Private Rakazo supervisor backed by unprivileged Bubblewrap workstations."""
import asyncio
import contextlib
import hmac
import ipaddress
import os
import re
import secrets
import signal
import shutil
import socket
import stat
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import aiohttp
from aiohttp import WSMsgType, web

from outbound import HttpsProxy, LimitedProxy

MAX_BODY = 12 * 1024 * 1024
TOKEN = os.environ.get("SANDBOX_SUPERVISOR_TOKEN", "")
if len(TOKEN) < 32:
    raise RuntimeError("The supervisor requires a generated internal token")
HOST = os.environ["RAILWAY_PRIVATE_DOMAIN"]
IDENTITY = re.compile(r"[A-Za-z0-9_-]{1,128}")
root = tempfile.TemporaryDirectory(prefix="rz-")
machines = {}
lifecycle_lock = asyncio.Lock()


@dataclass
class Workstation:
    id: str
    space: str
    owner: str
    directory: Path
    proc: asyncio.subprocess.Process
    lease: str | None = None
    caps: dict = field(default_factory=dict)
    active: dict = field(default_factory=dict)

    @property
    def socket(self):
        return self.directory / "bridge" / "guest.sock"


@contextlib.asynccontextmanager
async def guest_session(machine):
    fd = os.open(machine.socket, os.O_PATH | os.O_NOFOLLOW)
    try:
        if not stat.S_ISSOCK(os.fstat(fd).st_mode):
            raise web.HTTPServiceUnavailable(text="workspace control unavailable")
        connector = aiohttp.UnixConnector(path=f"/proc/self/fd/{fd}")
        async with aiohttp.ClientSession(connector=connector, timeout=aiohttp.ClientTimeout(total=110)) as session:
            yield session
    finally:
        os.close(fd)


async def guest_call(machine, route, request=None, body=None, method=None):
    if not machine or machine.proc.returncode is not None:
        raise web.HTTPNotFound(text="computer not found")
    async with guest_session(machine) as session:
        async with session.request(method or request.method, "http://guest" + route, json=body,
                                   params=request.query if request else None) as response:
            result = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                if len(result) + len(chunk) > MAX_BODY:
                    raise web.HTTPBadGateway(text="workspace response too large")
                result.extend(chunk)
            return web.Response(body=bytes(result), status=response.status, content_type=response.content_type)


def identity(request):
    space = request.headers.get("x-rakazo-space-id", "")
    bot = request.headers.get("x-rakazo-bot-id", "")
    if not IDENTITY.fullmatch(space) or not IDENTITY.fullmatch(bot):
        raise web.HTTPBadRequest(text="invalid computer identity")
    return space, bot


def machine_for(request):
    space, bot = identity(request)
    machine = machines.get(request.match_info["id"])
    if machine is not None and (space, bot) != (machine.space, machine.owner):
        raise web.HTTPNotFound(text="computer not found")
    return machine


async def boot(space, bot):
    uid = secrets.token_hex(18)
    path = Path(root.name) / uid
    (path / "bridge").mkdir(parents=True, mode=0o700)
    (path / "home").mkdir(mode=0o700)
    args = [
        "bwrap", "--unshare-user", "--unshare-pid", "--unshare-net", "--unshare-ipc",
        "--unshare-uts", "--die-with-parent", "--new-session", "--cap-drop", "ALL",
        "--uid", "1000", "--gid", "1000", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--ro-bind", "/opt", "/opt", "--ro-bind", "/app/etc", "/etc",
        "--symlink", "usr/bin", "/bin", "--symlink", "usr/sbin", "/sbin",
        "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
        "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/dev/shm",
        "--bind", str(path / "home"), "/home/rakazo", "--bind", str(path / "bridge"), "/run/bridge",
        "--ro-bind", root.name + "/outbound.sock", "/run/outbound.sock",
        "--ro-bind", "/app/guest.py", "/app/guest.py", "--ro-bind", "/app/terminal.py", "/app/terminal.py",
        "--setenv", "PATH", "/usr/local/bin:/usr/bin:/usr/sbin:/bin", "--setenv", "HOME", "/home/rakazo",
        "--setenv", "NSS_WRAPPER_PASSWD", "/tmp/rakazo-nss/passwd",
        "--setenv", "NSS_WRAPPER_GROUP", "/tmp/rakazo-nss/group",
        "--setenv", "DBUS_SESSION_BUS_ADDRESS", "unix:path=/tmp/rakazo/session-bus",
        "--chdir", "/home/rakazo", "/usr/bin/python3", "-I", "/app/guest.py",
    ]
    proc = await asyncio.create_subprocess_exec(*args, start_new_session=True)
    machine = Workstation(uid, space, bot, path, proc)
    try:
        for _ in range(50):
            if proc.returncode is not None:
                break
            if machine.socket.exists():
                result = await guest_call(machine, "/rpc/health", method="GET")
                if result.status == 200:
                    return machine
            await asyncio.sleep(.2)
        raise web.HTTPServiceUnavailable(text="isolated workstation failed to start")
    except BaseException:
        await stop(machine)
        raise


async def stop(machine):
    if machine is None:
        return
    await revoke(machine)
    if machine.proc.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(machine.proc.pid, signal.SIGKILL)
        await machine.proc.wait()
    machines.pop(machine.id, None)
    if not shutil.rmtree.avoids_symlink_attacks:
        raise RuntimeError("Safe workspace cleanup is unavailable")
    await asyncio.to_thread(shutil.rmtree, machine.directory)


async def revoke(machine):
    machine.lease = None
    machine.caps = {key: value for key, value in machine.caps.items() if value[0] == "view"}
    closing = [ws.close() for ws, kind in machine.active.items() if kind != "view"]
    await asyncio.gather(*closing, return_exceptions=True)


async def create(request):
    space, bot = identity(request)
    body = await request.json()
    if (space, bot) != (body.get("spaceId"), body.get("botId")):
        raise web.HTTPBadRequest(text="computer identity mismatch")
    async with lifecycle_lock:
        for machine in list(machines.values()):
            if machine.proc.returncode is not None:
                machines.pop(machine.id)
            elif (machine.space, machine.owner) == (space, bot):
                return web.json_response({"id": machine.id, "resumed": True})
        if len(machines) >= 2:
            raise web.HTTPTooManyRequests(text="Computer limit reached for space (max: 2)")
        machine = await boot(space, bot)
        machines[machine.id] = machine
        return web.json_response({"id": machine.id})


def capability(machine, kind):
    now = time.monotonic()
    machine.caps = {key: value for key, value in machine.caps.items() if now < value[1]}
    if len(machine.caps) >= 24:
        raise web.HTTPTooManyRequests()
    token = secrets.token_urlsafe(24)
    machine.caps[token] = (kind, now + 120)
    address = socket.getaddrinfo(HOST, 7091, socket.AF_INET6, socket.SOCK_STREAM)[0][4][0]
    if ipaddress.IPv6Address(address) not in ipaddress.IPv6Network("fc00::/7"):
        raise web.HTTPServiceUnavailable(text="private screen address required")
    return (
        f"http://[{address}]:7091/embed.html?path=/websockify%3Fcap%3D{token}&"
        f"view_only={'true' if kind == 'view' else 'false'}"
    )


async def route(request):
    machine = machine_for(request)
    op = request.match_info.get("op")
    if op is None and request.method == "GET":
        return web.json_response({"running": bool(machine and machine.proc.returncode is None)})
    if request.method == "DELETE" and op in (None, "screen") or op == "stop" and request.method == "POST":
        async with lifecycle_lock:
            if op == "screen":
                if machine and request.headers.get("x-rakazo-preserve-screen") != "1":
                    await revoke(machine)
                    await guest_call(machine, "/rpc/mode", body={"interactive": False}, method="POST")
            else:
                await stop(machine)
        return web.json_response({"ok": True})
    if not machine:
        raise web.HTTPNotFound(text="computer not found")
    if op in {"screen-mode", "terminal"} and request.method == "POST":
        body = await request.json()
        async with lifecycle_lock:
            if op == "terminal":
                if not machine.lease or machine.lease != body.get("controlToken"):
                    raise web.HTTPConflict(text="screen control is not active")
                result = await guest_call(machine, "/rpc/terminal", body={"cwd": body.get("cwd", "")}, method="POST")
                return web.json_response({"terminalUrl": capability(machine, "terminal")}) if result.status == 200 else result
            interactive = body.get("interactive") is True
            lease = body.get("controlToken")
            if interactive and (not isinstance(lease, str) or not IDENTITY.fullmatch(lease)):
                raise web.HTTPBadRequest()
            if interactive and machine.lease != lease or not interactive and body.get("revokeControl") is not False:
                await revoke(machine)
            result = await guest_call(machine, "/rpc/mode",
                                      body={"interactive": interactive, "revoke": body.get("revokeControl") is not False}, method="POST")
            if result.status != 200:
                return result
            if interactive:
                machine.lease = lease
            return web.json_response({"screenUrl": capability(machine, "control" if interactive else "view")})
    if op == "files":
        return await guest_call(machine, "/files", request, await request.json() if request.method == "POST" else None)
    if op in {"exec", "browser", "observe"} and request.method == "POST":
        body = {} if op == "observe" else await request.json()
        return await guest_call(machine, "/rpc/" + op, request, body)
    raise web.HTTPNotFound()


async def websocket(request):
    cap = request.query.get("cap", "")
    machine = next((value for value in machines.values() if cap in value.caps), None)
    if not machine or machine.proc.returncode is not None:
        raise web.HTTPForbidden()
    kind, expires = machine.caps[cap]
    if expires < time.monotonic() or kind != "view" and not machine.lease:
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(max_msg_size=1024 * 1024)
    async with guest_session(machine) as session:
        async with session.ws_connect(f"http://guest/stream/{kind}", max_msg_size=1024 * 1024) as peer:
            if cap not in machine.caps:
                raise web.HTTPForbidden()
            await ws.prepare(request)
            machine.active[ws] = kind
            async def relay(source, target):
                async for message in source:
                    if message.type == WSMsgType.BINARY:
                        await target.send_bytes(message.data)
            tasks = (asyncio.create_task(relay(ws, peer)), asyncio.create_task(relay(peer, ws)))
            try:
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED, timeout=max(0, expires - time.monotonic()))
            finally:
                machine.active.pop(ws, None)
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await ws.close()
    return ws


@web.middleware
async def authenticate(request, handler):
    if request.path.startswith("/computers") and not hmac.compare_digest(
        request.headers.get("Authorization", "").encode(), ("Bearer " + TOKEN).encode(),
    ):
        raise web.HTTPUnauthorized()
    try:
        return await handler(request)
    except (OSError, aiohttp.ClientError) as error:
        raise web.HTTPServiceUnavailable(text="workspace control unavailable") from error


async def health(_):
    return web.json_response({"ok": True})


async def embed(_):
    return web.FileResponse("/usr/share/novnc/embed.html")


async def cleanup(_):
    for machine in list(machines.values()):
        await stop(machine)


if __name__ == "__main__":
    os.umask(0o077)
    proxy = LimitedProxy(root.name + "/outbound.sock", HttpsProxy)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    app = web.Application(middlewares=[authenticate], client_max_size=MAX_BODY)
    app.router.add_get("/health", health)
    app.router.add_post("/computers", create)
    app.router.add_route("*", "/computers/{id}", route)
    app.router.add_route("*", "/computers/{id}/{op}", route)
    app.router.add_get("/embed.html", embed)
    app.router.add_get("/websockify", websocket)
    for static_path in ("app", "core", "vendor"):
        app.router.add_static("/" + static_path, "/usr/share/novnc/" + static_path)
    for asset in ("clipboard-bridge.js", "mobile-keyboard.js"):
        app.router.add_get("/" + asset, lambda _, asset=asset: web.FileResponse("/usr/share/novnc/" + asset))
    app.on_cleanup.append(cleanup)
    web.run_app(app, host="::", port=7091, access_log=None)
