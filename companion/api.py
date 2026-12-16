import ctypes as ct
import json
import logging
import secrets
import socket
import tempfile
import threading
import time
from collections import deque
from hashlib import sha256
from pathlib import Path

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .imports import MAX_REPLAY, replay
from .model import Build, Model


class Blob(ct.Structure):
    _fields_ = [("size", ct.c_uint32), ("data", ct.c_void_p)]


def protect(data, encrypt):
    buf = ct.create_string_buffer(data)
    src = Blob(len(data), ct.addressof(buf))
    dst = Blob()
    fn = ct.windll.crypt32.CryptProtectData if encrypt else ct.windll.crypt32.CryptUnprotectData
    if not fn(ct.byref(src), None, None, None, None, 1, ct.byref(dst)):
        raise ct.WinError()
    try:
        return ct.string_at(dst.data, dst.size)
    finally:
        ct.windll.kernel32.LocalFree(ct.c_void_p(dst.data))


def install_token(folder):
    path = folder / "api.token"
    if not path.exists():
        encrypted = protect(secrets.token_urlsafe(32).encode(), True)
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            target = Path(temp) / "new.token"
            target.write_bytes(encrypted)
            target.replace(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 16384:
        raise ValueError("Invalid API token file")
    token = protect(path.read_bytes(), False).decode("ascii")
    if len(token) != 43 or not token.isprintable():
        raise ValueError("Invalid API token")
    return token


class Control(Model):
    action: str
    id: int | None = None


def candidate_key(build):
    # A client may rename, favorite or shorten a reviewed candidate. It cannot
    # attest to the underlying replay, slot or cue sequence simply by sending JSON.
    data = build.model_dump(mode="json", exclude={"name", "favorite", "cutoff"})
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).digest()


def create_app(s, token):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    # Session-local proof of a successful decode without retaining any replay bytes.
    candidates = deque(maxlen=64)

    @app.middleware("http")
    async def authorize(req: Request, call_next):
        h = req.headers
        if (
            h.get("host") not in {"127.0.0.1", f"127.0.0.1:{req.scope['server'][1]}"}
            or "origin" in h
            or not secrets.compare_digest(
                h.get("authorization", "").encode(), f"Bearer {token}".encode()
            )
        ):
            return JSONResponse({"detail": "Unauthorized"}, 401)
        limit = MAX_REPLAY if req.url.path == "/imports/replay" else 2_000_000
        size = h.get("content-length", "0")
        if "transfer-encoding" in h or not size.isdecimal() or len(size) > 9 or int(size) > limit:
            return JSONResponse({"detail": "Invalid payload size"}, 413)
        return await call_next(req)

    @app.exception_handler(KeyError)
    async def missing(req, exc):
        return JSONResponse({"detail": "Build not found"}, 404)

    @app.exception_handler(ValueError)
    async def invalid(req, exc):
        return JSONResponse({"detail": str(exc).splitlines()[0][:200]}, 422)

    @app.exception_handler(RequestValidationError)
    async def malformed(req, exc):
        return JSONResponse({"detail": "Check request fields"}, 422)

    @app.post("/imports/replay")
    def local(data: bytes = Body(media_type="application/octet-stream")):
        builds = [b for b in replay(data, folder=s.folder) if b.track is not None]
        if not builds:
            raise ValueError("No Terran practice opening with a verified player slot.")
        keys = [candidate_key(b) for b in builds]
        with s.lock:
            candidates.extend(keys)
        return builds

    @app.post("/imports/text")
    @app.post("/imports/spawning-tool")
    def retired():
        raise HTTPException(
            410, "Sheet imports are retired. Use /imports/replay with a .SC2Replay."
        )

    @app.get("/builds")
    def listing():
        with s.lock:
            return [{"id": k, **v.model_dump()} for k, v in s.builds.items()]

    @app.post("/builds", status_code=201)
    def create(build: Build):
        key = candidate_key(build)
        with s.lock:
            if key not in candidates:
                raise ValueError("Import the original .SC2Replay before saving this opening.")
            return {"id": s.save(build, select_saved=False)}

    @app.get("/builds/{i}")
    def get(i: int):
        return s.get(i)

    @app.patch("/builds/{i}")
    def patch(i: int, changes: dict):
        # Old sheets and personal edits stay usable, with their original provenance.
        with s.lock:
            protected = changes.keys() & {"source", "origin", "team", "track", "plan"}
            if protected:
                original = s.get(i).model_dump(mode="json")
                if any(changes[k] != original[k] for k in protected):
                    raise ValueError("Cannot replace the source or recorded player of an opening.")
            return s.patch(i, changes)

    @app.delete("/builds/{i}")
    def delete(i: int):
        s.delete(i)
        return {"deleted": i}

    @app.post("/builds/{i}/activate")
    def activate(i: int):
        s.choose(i, True)
        return s.snapshot()

    @app.get("/session")
    def session():
        return s.snapshot()

    @app.post("/session/control")
    def control(payload: Control):
        try:
            return s.control(payload.action, payload.id)
        except KeyError:
            raise HTTPException(404, "Choose a build first")

    return app


class Server:
    def __init__(self, service, token, port=0):
        self.socket = socket.socket()
        try:
            self.socket.bind(("127.0.0.1", port))
        except OSError:
            self.socket.close()
            raise
        self.port = self.socket.getsockname()[1]
        cfg = uvicorn.Config(
            create_app(service, token),
            log_config=None,
            access_log=False,
            proxy_headers=False,
            ws="none",
            loop="asyncio",
            http="h11",
            lifespan="off",
            timeout_graceful_shutdown=2,
            timeout_keep_alive=1,
        )
        logger = logging.getLogger("uvicorn.error")
        if not logger.handlers:
            logger.addHandler(logging.NullHandler())
        self.server = uvicorn.Server(cfg)
        self.thread = threading.Thread(
            target=self.server.run, kwargs={"sockets": [self.socket]}, daemon=True
        )
        self.thread.start()
        for _ in range(200):
            if self.server.started:
                return
            if not self.thread.is_alive():
                break
            time.sleep(0.01)
        self.close()
        raise RuntimeError("API could not start")

    def close(self):
        self.server.should_exit = True
        self.thread.join(4)
        self.socket.close()
