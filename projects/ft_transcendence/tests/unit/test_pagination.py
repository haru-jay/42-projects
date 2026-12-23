import base64
import json

from starlette.requests import Request

from crewloom_core.api.access import page_items
from crewloom_core.contracts.shared_schemas import ListQuery


def test_issued_cursor_resumes_after_a_maximum_length_unicode_id():
    request = Request({"type": "http", "path": "/nodes", "headers": [(b"x-internal-service-key", b"test")]})
    items = ["🌱" * 128, "last"]
    query = ListQuery(limit=1)

    first = page_items(request, items, query, str, "scope")
    cursor = first["next_cursor"]
    decoded = json.loads(base64.urlsafe_b64decode(cursor))
    legacy_cursor = base64.urlsafe_b64encode(json.dumps(decoded, ensure_ascii=True).encode()).decode()
    for token in (cursor, legacy_cursor):
        next_query = query.model_copy(update={"cursor": token})
        second = page_items(request, items, next_query, str, "scope")
        assert second == {"items": ["last"], "has_more": False, "next_cursor": None}
