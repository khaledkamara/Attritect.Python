"""The HTTP routes (C#: MapCrudEndpoints), the WSGI app and the SQL translation."""

from __future__ import annotations

import io
import json

from attritect import Predicate, SqliteStore
from attritect.http import handle, parse_query, wsgi_app

from .conftest import POOLS_ALL, user


def test_routes_query_string_and_status_codes(engine):
    session = engine.session(user("k", POOLS_ALL, ["1"]))

    def call(method: str, path: str, query: str = "", body=None):
        return handle(session, method, path, parse_query(query), body)

    status, created = call("POST", "/pools", body={"name": "Smouha", "cityId": 1, "lengthMeters": 50})
    assert status == 201
    pool_id = created["id"]
    assert call("GET", "/pools", "f.name=Smo&sort=name:asc&page=1&size=5")[0] == 200
    assert call("GET", "/pools", "f.lengthMeters.from=40")[1]["total"] == 1
    assert call("GET", f"/pools/{pool_id}")[0] == 200
    assert call("GET", "/pools/999")[0] == 404
    assert call("GET", "/pools/abc")[0] == 400
    assert call("POST", "/pools", body={"name": ""})[0] == 400
    assert call("GET", "/pools", "f.nope=1")[0] == 400
    assert call("GET", "/pools", "page=x")[0] == 400
    assert call("PUT", f"/pools/{pool_id}", body={"name": "Smouha 2", "cityId": 1})[0] == 200
    assert call("GET", "/cities/lookup", "q=cai")[1] == [{"value": 2, "text": "Cairo"}]
    assert call("GET", "/pools/unique", "field=name&value=Smouha%202")[1] == {"unique": False}
    assert call("GET", "/pools/schema")[1]["page"] == "pools"
    assert call("DELETE", f"/pools/{pool_id}")[0] == 204
    assert call("GET", "/pools/deleted")[1]["total"] == 1
    assert call("DELETE", f"/pools/{pool_id}/purge")[0] == 403, "purge needs its own permission"
    assert call("POST", "/cities", body={"name": "Giza"})[0] == 403
    assert call("GET", "/nothing")[0] == 404
    assert call("PATCH", "/pools")[0] == 405


def test_errors_become_problem_bodies(engine):
    session = engine.session(user("k", POOLS_ALL, ["1"]))
    status, body = handle(session, "POST", "/pools", {}, {"name": "", "cityId": 1})
    assert status == 400
    assert "name" in body["errors"]
    assert parse_query("f.name=a+b&size=5") == {"f.name": "a b", "size": "5"}


def request(app, method: str, path: str, headers: dict[str, str], body: str | None = None, query: str = ""):
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": query,
               "wsgi.input": io.BytesIO((body or "").encode()), "CONTENT_LENGTH": str(len((body or "").encode()))}
    environ |= {"HTTP_" + k.upper().replace("-", "_"): v for k, v in headers.items()}
    answer: dict = {}
    chunks = app(environ, lambda status, headers: answer.update(status=int(status.split()[0])))
    data = b"".join(chunks)
    return answer["status"], json.loads(data) if data else None


def test_the_wsgi_app_reads_headers_json_and_the_tenant(engine):
    app = wsgi_app(engine)
    khaled = {"X-User": "khaled", "X-Permissions": "crud:pools:*,crud:cities:view", "X-Tenants": "1,2",
              "X-Tenant": "1"}
    status, created = request(app, "POST", "/api/crud/pools", khaled, json.dumps({"name": "حمام", "cityId": 1}))
    assert status == 201 and created["name"] == "حمام" and created["kind"] == "public"
    assert request(app, "GET", "/api/crud/pools", khaled, query="f.name=%D8%AD")[1]["total"] == 1
    assert request(app, "GET", "/api/crud/pools", khaled | {"X-Tenant": "2"})[1]["total"] == 0
    assert request(app, "GET", "/api/crud/pools", khaled | {"X-Tenant": "3"})[0] == 403, "a forged tenant"
    assert request(app, "GET", "/api/crud/pools", {})[0] == 403, "anonymous"
    assert request(app, "POST", "/api/crud/pools", khaled, "{not json")[0] == 400
    assert request(app, "DELETE", f"/api/crud/pools/{created['id']}", khaled) == (204, None)
    assert request(app, "GET", "/elsewhere", khaled)[0] == 404


def test_sql_translation_is_parameterized():
    store = SqliteStore(":memory:")
    sql, params = store.where(Predicate.and_(
        Predicate.eq("is_deleted", False),
        Predicate.eq("tenant_id", 1),
        Predicate.or_(Predicate.compare("name", "contains", "50%_off", ignore_case=True), Predicate.in_("id", [1, 2])),
    ))
    assert sql == ('("is_deleted" = ?) AND ("tenant_id" = ?) AND ((attritect_lower("name") LIKE ? ESCAPE \'\\\') '
                   'OR ("id" IN (?, ?)))')
    assert params == [0, 1, "%50\\%\\_off%", 1, 2]
