"""Run the vendored converter in the studio process behind its existing login."""
import importlib
import json
import re
from contextlib import asynccontextmanager

from fastapi import HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.requests import Request


URL_FIELDS = {"url", "download_url", "folder_url", "retry_url", "confirm_url", "status_url", "autosave_url"}


class NamespacedConverter:
    def __init__(self, authorize, prefix="/clipconvert"):
        self.authorize, self.prefix = authorize, prefix.rstrip("/")
        self.core = None

    def load(self):
        if self.core is None:
            self.core = importlib.import_module("clipconvert_core.app")
        return self.core

    @asynccontextmanager
    async def lifespan(self):
        core = self.load()
        # Starlette does not automatically run the lifespan of mounted apps.
        async with core.app.router.lifespan_context(core.app):
            yield

    def url(self, value):
        if isinstance(value, str) and value.startswith(("/api/", "/assets/")):
            return self.prefix + value
        return value

    def json_urls(self, value):
        if isinstance(value, dict):
            return {key: self.url(item) if key in URL_FIELDS and isinstance(item, str)
                    else self.json_urls(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.json_urls(item) for item in value]
        return value

    def text(self, body, content_type):
        text = body.decode("utf-8")
        if "application/json" in content_type:
            return json.dumps(self.json_urls(json.loads(text)), ensure_ascii=False).encode()
        if "text/html" in content_type:
            text = re.sub(r"<html\b", '<html data-base-path="' + self.prefix + '"', text, count=1)
        # Only local navigation/assets are rebased. User titles, source URLs,
        # external resources, and arbitrary JSON strings are never rewritten.
        text = re.sub(r"((?:href|src|action)=\\?[\"'])/(?!/)",
                      lambda match: match[1] + self.prefix + "/", text)
        if "javascript" in content_type:
            for route in ("/api/", "/assets/"):
                text = text.replace('"' + route, '"' + self.prefix + route)
                text = text.replace("'" + route, "'" + self.prefix + route)
                text = text.replace("`" + route, "`" + self.prefix + route)
            text = text.replace('window.location.origin+"/?format="',
                                'window.location.origin+"' + self.prefix + '/?format="')
            text = text.replace('href="/#converter"', 'href="' + self.prefix + '/#converter"')
            text = text.replace('a.getAttribute("href")===path',
                                'a.getAttribute("href").replace("' + self.prefix + '","")===path')
        if "text/css" in content_type:
            text = re.sub(r"(url\([\"']?)/assets/", lambda match: match[1] + self.prefix + "/assets/", text)
        return text.encode("utf-8")

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        request = Request(scope)
        try:
            self.authorize(request)
        except HTTPException as exc:
            if "/api/" in scope.get("path", ""):
                response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
            else:
                response = HTMLResponse(
                    '<!doctype html><html><body style="background:#07111f;color:#eef3ff;'
                    'font:18px system-ui;padding:40px"><h1>Open ClipConvert</h1>'
                    '<p>Unlock Shorts Factory first, then select ClipConvert.</p>'
                    '<a href="/" target="_top" style="color:#8ad8ff">Open Shorts Factory</a>'
                    '</body></html>', status_code=exc.status_code,
                    headers={"Cache-Control": "no-store"})
            return await response(scope, receive, send)
        relative = scope["path"]
        if relative.startswith(self.prefix):
            relative = relative[len(self.prefix):] or "/"
        inner = {**scope, "path": relative, "raw_path": relative.encode(), "root_path": ""}
        start, parts, transform = None, [], False

        async def scoped_send(message):
            nonlocal start, transform
            if message["type"] == "http.response.start":
                headers = []
                content_type = ""
                for key, value in message.get("headers", []):
                    lower = key.lower()
                    if lower == b"content-type":
                        content_type = value.decode("latin1")
                    elif lower == b"x-frame-options":
                        value = b"SAMEORIGIN"
                    elif lower == b"content-security-policy":
                        value = value.replace(b"frame-ancestors 'none'", b"frame-ancestors 'self'")
                    elif lower == b"set-cookie":
                        value = re.sub(rb"(?i)(;\s*path=)/(;|$)",
                                       lambda m: m[1] + self.prefix.encode() + b"/" + m[2], value)
                    elif lower in (b"location", b"x-clipconvert-confirm") and value.startswith(b"/") and not value.startswith(b"//"):
                        value = self.prefix.encode() + value
                    headers.append((key, value))
                transform = any(kind in content_type for kind in
                                ("application/json", "text/html", "javascript", "text/css"))
                start = {**message, "headers": headers, "_content_type": content_type}
                if not transform:
                    await send({k: v for k, v in start.items() if k != "_content_type"})
                return
            if transform and message["type"] == "http.response.body":
                parts.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = self.text(b"".join(parts), start["_content_type"])
                headers = [(k, v) for k, v in start["headers"] if k.lower() not in (b"content-length", b"etag")]
                headers.append((b"content-length", str(len(body)).encode()))
                await send({k: v for k, v in start.items() if k not in ("_content_type", "headers")} | {"headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        await self.load().app(inner, receive, scoped_send)
