"""Workstation-side operations. This process runs entirely inside Bubblewrap."""
import asyncio
import base64
import contextlib
import importlib.machinery
import importlib.util
import os
import re
import signal
import stat
from pathlib import PurePosixPath

from aiohttp import WSMsgType, web

HOME = "/home/rakazo"
MAX_FILE = 8 * 1024 * 1024
MAX_OUTPUT = 2 * 1024 * 1024
desktop = None
browser = None
terminal = None
control = None
startup_lock = asyncio.Lock()


def parts(value):
    if not isinstance(value, str) or len(value) > 1024 or "\x00" in value or value.startswith("/"):
        raise web.HTTPBadRequest(text="invalid workspace path")
    path = PurePosixPath(value)
    if ".." in path.parts:
        raise web.HTTPBadRequest(text="invalid workspace path")
    return path.parts


@contextlib.contextmanager
def directory(items, create=False):
    fd = os.open(HOME, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for name in items:
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


async def capture_output(stream):
    data = bytearray()
    while chunk := await stream.read(65536):
        if len(data) + len(chunk) > MAX_OUTPUT:
            raise ValueError("command produced too much output")
        data.extend(chunk)
    return bytes(data)


async def run(argv, cwd=HOME, timeout=20, stdin=None):
    if not isinstance(argv, list) or not argv or len(argv) > 200 or any(
        not isinstance(arg, str) or len(arg) > 65536 for arg in argv
    ):
        raise web.HTTPBadRequest(text="invalid argv")
    child = await asyncio.create_subprocess_exec(
        *argv, cwd=cwd, stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, start_new_session=True,
    )
    try:
        async with asyncio.timeout(timeout):
            if stdin is not None:
                child.stdin.write(stdin)
                await child.stdin.drain()
                child.stdin.close()
            out, err = await asyncio.gather(capture_output(child.stdout), capture_output(child.stderr))
            return {"stdout": out.decode(errors="replace"), "stderr": err.decode(errors="replace"), "code": await child.wait()}
    except (TimeoutError, ValueError):
        return {"stdout": "", "stderr": "command timed out or exceeded output limit", "code": 124}
    finally:
        if child.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)
            await child.wait()


async def wait_port(port, limit=15):
    for _ in range(limit * 5):
        try:
            _, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.close()
            await writer.wait_closed()
            return
        except OSError:
            await asyncio.sleep(.2)
    raise web.HTTPServiceUnavailable(text="workstation startup timeout")


async def ensure_desktop():
    global desktop
    async with startup_lock:
        if desktop is None or desktop.returncode is not None:
            desktop = await asyncio.create_subprocess_exec(
                "/usr/local/bin/rakazo-computer", stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
            )
        await wait_port(5900)


async def ensure_browser():
    global browser
    await ensure_desktop()
    async with startup_lock:
        if browser is None or browser.returncode is not None:
            browser = await asyncio.create_subprocess_exec(
                "/usr/local/bin/rakazo-browser", "--user-data-dir=/tmp/rakazo-browser-profile",
                "--proxy-server=http://127.0.0.1:3128", "about:blank",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
        await wait_port(9222)


async def rpc(request):
    global terminal, control
    op = request.match_info["op"]
    body = await request.json() if request.method == "POST" else {}
    if op == "health":
        return web.json_response({"ok": True})
    if op == "exec":
        cwd = body.get("cwd", HOME)
        if cwd != HOME and not cwd.startswith(HOME + "/"):
            raise web.HTTPBadRequest()
        parts(cwd[len(HOME):].lstrip("/"))
        return web.json_response(await run(body.get("argv"), cwd=cwd, timeout=min(90, max(1, body.get("timeoutMs", 20000) / 1000))))
    if op == "browser":
        if body.get("command") not in {"navigate", "snapshot", "purchase_check", "act"}:
            raise web.HTTPBadRequest()
        await ensure_browser()
        import json
        result = await run(
            ["env", "RAKAZO_BROWSER_ARGS_STDIN=1", "/usr/local/bin/rakazo-page-browser", body["command"]],
            stdin=(json.dumps(body) + "\n").encode(),
        )
        if result["code"] not in (0, 2):
            return web.json_response({"ok": False, "error": "browser helper failed"})
        return web.json_response(json.loads(result["stdout"]))
    if op == "observe":
        await ensure_desktop()
        loader = importlib.machinery.SourceFileLoader("capture", "/usr/local/bin/rakazo-computer-control")
        mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(mod)
        return web.json_response(await asyncio.to_thread(mod.capture, ":1"))
    if op == "mode":
        await ensure_desktop()
        if body.get("interactive"):
            if control is None or control.returncode is not None:
                control = await asyncio.create_subprocess_exec(
                    "/usr/bin/x11vnc", "-display", ":1", "-forever", "-shared", "-nopw",
                    "-listen", "127.0.0.1", "-rfbport", "5901", "-xkb",
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                )
            await wait_port(5901)
        elif body.get("revoke", True):
            for proc in (control, terminal):
                if proc is not None and proc.returncode is None:
                    proc.terminate()
                    await proc.wait()
            control = terminal = None
        return web.json_response({"ok": True})
    if op == "terminal":
        cwd = HOME + "/" + "/".join(parts(body.get("cwd", "")))
        if terminal is None or terminal.returncode is not None:
            terminal = await asyncio.create_subprocess_exec(
                "/usr/bin/python3", "-I", "/app/terminal.py", "/tmp/rakazo-pty.sock", cwd, "/tmp/rakazo-pty",
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            )
            for _ in range(30):
                if os.path.exists("/tmp/rakazo-pty.sock"):
                    break
                await asyncio.sleep(.1)
            else:
                raise web.HTTPServiceUnavailable()
        return web.json_response({"ok": True})
    raise web.HTTPNotFound()


async def files(request):
    body = await request.json() if request.method == "POST" else {}
    rel = body.get("path", request.query.get("path", ""))
    items = parts(rel)
    try:
        if request.method == "GET" and request.query.get("mode") != "read":
            with directory(items) as fd, os.scandir(fd) as entries:
                result = []
                for item in entries:
                    info = item.stat(follow_symlinks=False)
                    if stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode):
                        result.append({"path": "/".join((*items, item.name)), "kind": "dir" if stat.S_ISDIR(info.st_mode) else "file",
                                       "size": info.st_size, "executable": bool(info.st_mode & stat.S_IXUSR)})
                    if len(result) > 10000:
                        raise web.HTTPRequestEntityTooLarge(max_size=10000, actual_size=len(result))
                return web.json_response(result)
        if not items:
            raise web.HTTPBadRequest()
        if request.method == "POST":
            data = base64.b64decode(body.get("content", ""), validate=True)
            if len(data) > MAX_FILE:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_FILE, actual_size=len(data))
            with directory(items[:-1], create=True) as fd:
                flags = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
                with os.fdopen(os.open(items[-1], flags, 0o600, dir_fd=fd), "wb") as target:
                    if not stat.S_ISREG(os.fstat(target.fileno()).st_mode):
                        raise web.HTTPBadRequest()
                    target.truncate(0)
                    target.write(data)
                    os.fchmod(target.fileno(), 0o700 if body.get("executable") else 0o600)
            return web.json_response({"ok": True})
        limit = min(MAX_FILE, max(0, int(request.query.get("maxBytes", MAX_FILE))))
        with directory(items[:-1]) as fd, os.fdopen(os.open(items[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                raise web.HTTPBadRequest()
            data = source.read(limit + 1)
        if len(data) > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(data))
        return web.json_response({"content": base64.b64encode(data).decode()})
    except (OSError, ValueError) as error:
        raise web.HTTPNotFound(text="workspace file unavailable") from error


async def stream(request):
    kind = request.match_info["kind"]
    if kind == "terminal":
        reader, writer = await asyncio.open_unix_connection("/tmp/rakazo-pty.sock")
    elif kind in {"view", "control"}:
        reader, writer = await asyncio.open_connection("127.0.0.1", 5900 if kind == "view" else 5901)
    else:
        raise web.HTTPNotFound()
    ws = web.WebSocketResponse(max_msg_size=1024 * 1024)
    await ws.prepare(request)
    async def from_desktop():
        while data := await reader.read(65536):
            await ws.send_bytes(data)
    async def to_desktop():
        async for message in ws:
            if message.type == WSMsgType.BINARY:
                writer.write(message.data)
                await writer.drain()
    tasks = (asyncio.create_task(from_desktop()), asyncio.create_task(to_desktop()))
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        writer.close()
        await ws.close()
    return ws


if __name__ == "__main__":
    os.umask(0o077)
    proxy = asyncio.subprocess.DEVNULL
    import subprocess
    subprocess.Popen(["socat", "TCP4-LISTEN:3128,bind=127.0.0.1,reuseaddr,fork", "UNIX-CONNECT:/run/outbound.sock"],
                     stdout=proxy, stderr=proxy)
    os.environ.update(DISPLAY=":1", RAKAZO_CDP_PORT="9222", http_proxy="http://127.0.0.1:3128",
                      https_proxy="http://127.0.0.1:3128", no_proxy="localhost,127.0.0.1,::1")
    app = web.Application(client_max_size=12 * 1024 * 1024)
    app.router.add_route("*", "/rpc/{op}", rpc)
    app.router.add_route("*", "/files", files)
    app.router.add_get("/stream/{kind}", stream)
    web.run_app(app, path="/run/bridge/guest.sock", access_log=None, print=None)
