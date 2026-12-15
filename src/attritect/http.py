"""The HTTP API (C#: CrudController / MapCrudEngine), framework-agnostic: ``handle()`` maps one request to one
response, and ``wsgi_app()`` serves it to any WSGI server (wsgiref, gunicorn, waitress). Flask, Django or FastAPI
adapters are a few lines around ``handle()``.

    GET    {base}/{page}?f.name=x&sort=name:asc&page=1&size=20   list
    GET    {base}/{page}/schema                                  page schema
    GET    {base}/{page}/lookup?q=&ids=1,2&take=20               lookup options
    GET    {base}/{page}/unique?field=&value=&id=                unique check
    GET    {base}/{page}/deleted                                 soft-deleted rows
    GET    {base}/{page}/{id}                                    one row
    POST   {base}/{page}                                         create
    PUT    {base}/{page}/{id}                                    update
    DELETE {base}/{page}/{id}                                    delete
    POST   {base}/{page}/{id}/restore                            restore
    DELETE {base}/{page}/{id}/purge                              purge
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Iterable
from urllib.parse import parse_qsl, unquote

from .engine import CrudEngine, CrudSession
from .errors import CrudError, CrudForbiddenError, CrudValidationError
from .query import PageQuery
from .security import CrudUser, TenantContext

log = logging.getLogger("attritect")

Environ = dict[str, Any]
_REASONS = {200: "OK", 201: "Created", 204: "No Content", 400: "Bad Request", 403: "Forbidden", 404: "Not Found",
            405: "Method Not Allowed", 409: "Conflict", 500: "Internal Server Error"}


def parse_query(query_string: str) -> dict[str, str]:
    """A raw query string as a dict (the last value of a key wins)."""
    return dict(parse_qsl(query_string, keep_blank_values=True))


def problem(error: BaseException) -> tuple[int, Any]:
    """The status and JSON body of an error."""
    if isinstance(error, CrudValidationError):
        return 400, {"title": "One or more validation errors occurred.", "status": 400, "errors": error.errors}
    if isinstance(error, CrudError):
        status = error.status
        title = {403: "Forbidden", 404: "Not Found", 409: "Conflict"}.get(status, "Error")
        return status, {"title": title, "status": status, "detail": str(error)}
    log.exception("Unhandled error", exc_info=error)
    return 500, {"title": "An error occurred.", "status": 500}


def handle(session: CrudSession, method: str, path: str, query: dict[str, str] | None = None,
           body: Any = None) -> tuple[int, Any]:
    """Handles one request. ``path`` is the path after the base, e.g. "/pools/5"; ``body`` is the decoded JSON.
    Returns the status and the JSON-ready body (None for none)."""
    query = query or {}
    dump = session.engine.dump
    try:
        parts = [unquote(s) for s in path.split("/") if s]
        page = session.engine.registry.get(parts[0]) if parts else None
        if page is None or len(parts) > 3:
            return 404, {"title": "Not Found", "status": 404}
        service = session.page(page.id)
        method = method.upper()
        count = len(parts)
        second = parts[1] if count > 1 else None
        third = parts[2] if count > 2 else None
        data = body if isinstance(body, dict) else {}

        def writable() -> None:
            if page.api_read_only:
                raise CrudForbiddenError(f"'{page.id}' is read-only over the API.")

        if method == "GET" and count == 1:
            return 200, dump(service.list(PageQuery.from_http(query)))
        if method == "GET" and count == 2 and second == "schema":
            return 200, service.schema()
        if method == "GET" and count == 2 and second == "lookup":
            ids = [s for s in query["ids"].split(",") if s] if "ids" in query else None
            take = int(query["take"]) if re.fullmatch(r"\d+", query.get("take", "")) else 20
            return 200, dump(service.lookup(query.get("q"), ids, take))
        if method == "GET" and count == 2 and second == "unique":
            others = {k[2:]: v for k, v in query.items() if k.startswith("w.")}
            return 200, {"unique": service.is_unique(query.get("field", ""), query.get("value"),
                                                     query.get("id") or None, others)}
        if method == "GET" and count == 2 and second == "deleted":
            return 200, dump(service.list_deleted(PageQuery.from_http(query)))
        if method == "GET" and count == 2:
            return 200, dump(service.get(second))
        if method == "POST" and count == 1:
            writable()
            return 201, dump(service.create(data))
        if method == "PUT" and count == 2:
            writable()
            return 200, dump(service.update(second, data))
        if method == "DELETE" and count == 2:
            writable()
            service.delete(second)
            return 204, None
        if method == "POST" and count == 3 and third == "restore":
            writable()
            return 200, dump(service.restore(second))
        if method == "DELETE" and count == 3 and third == "purge":
            writable()
            service.purge(second)
            return 204, None
        return 405, {"title": "Method Not Allowed", "status": 405}
    except Exception as error:
        return problem(error)


def user_from_headers(environ: Environ, trust_roles: bool = False) -> CrudUser:
    """The development sign-in the samples use: X-User, X-Permissions and X-Tenants headers (and X-Roles when
    ``trust_roles`` is True; the "host" role can enter any tenant, so it's off by default).
    DEMO ONLY: anyone can send these headers. Replace it with real authentication."""
    user_id = environ.get("HTTP_X_USER", "").strip()
    if not user_id:
        return CrudUser.anonymous()

    def items(name: str) -> list[str]:
        return [s.strip() for s in environ.get(name, "").split(",") if s.strip()]

    return CrudUser(user_id, tuple(items("HTTP_X_ROLES")) if trust_roles else (),
                    {"permission": items("HTTP_X_PERMISSIONS"), "tenant": items("HTTP_X_TENANTS")})


def tenant_from_header(user: CrudUser, environ: Environ) -> TenantContext:
    """The active tenant from the X-Tenant header (C#: HttpTenantContext)."""
    return TenantContext.resolve(user, environ.get("HTTP_X_TENANT"))


def wsgi_app(engine: CrudEngine, resolve_user: Callable[[Environ], CrudUser] = user_from_headers,
             base_path: str = "/api/crud",
             resolve_tenant: Callable[[CrudUser, Environ], TenantContext] = tenant_from_header,
             fallback: Callable[..., Iterable[bytes]] | None = None) -> Callable[..., Iterable[bytes]]:
    """A WSGI app serving the API under ``base_path``. Other paths go to ``fallback``, or answer 404.
    ``resolve_user`` is where your authentication plugs in (session, JWT, ...)."""
    base = base_path.rstrip("/")

    def app(environ: Environ, start_response: Callable[..., Any]) -> Iterable[bytes]:
        path = environ.get("PATH_INFO", "/") or "/"
        if not (path == base or path.startswith(base + "/")):
            if fallback is not None:
                return fallback(environ, start_response)
            return _send(start_response, 404, {"title": "Not Found", "status": 404})
        method = environ.get("REQUEST_METHOD", "GET").upper()
        try:
            body = None
            if method in ("POST", "PUT"):
                length = int(environ.get("CONTENT_LENGTH") or 0)
                text = environ["wsgi.input"].read(length).decode("utf-8") if length else ""
                try:
                    body = json.loads(text) if text.strip() else {}
                except ValueError:
                    return _send(start_response, 400, {"title": "The body isn't valid JSON.", "status": 400})
            user = resolve_user(environ)
            tenant = resolve_tenant(user, environ)
            status, payload = handle(engine.session(user, tenant), method, path[len(base):],
                                     parse_query(environ.get("QUERY_STRING", "")), body)
        except Exception as error:
            status, payload = problem(error)
        return _send(start_response, status, payload)

    return app


def _send(start_response: Callable[..., Any], status: int, payload: Any) -> list[bytes]:
    if payload is None:
        start_response(f"{status} {_REASONS.get(status, '')}", [("Content-Length", "0")])
        return []
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    start_response(f"{status} {_REASONS.get(status, '')}",
                   [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(data)))])
    return [data]


def serve(app: Callable[..., Iterable[bytes]], host: str = "127.0.0.1", port: int = 3000) -> None:
    """Runs a WSGI app with the standard library's threaded server. Fine for development and small apps."""
    from socketserver import ThreadingMixIn
    from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

    class Server(ThreadingMixIn, WSGIServer):
        daemon_threads = True

    class Quiet(WSGIRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            log.info("%s - %s", self.address_string(), format % args)

    with make_server(host, port, app, server_class=Server, handler_class=Quiet) as server:
        print(f"Listening on http://{host}:{port}", flush=True)
        server.serve_forever()
