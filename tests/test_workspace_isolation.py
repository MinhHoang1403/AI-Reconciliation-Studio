"""Quét mọi API mở đối tượng theo mã: mã của phiên A gửi kèm phiên B thì không bao giờ thành công.

Bài kiểm ở test_workspaces.py thử từng đường; bài này tự liệt kê mọi đường của app nên đường
API thêm sau cũng được kiểm (đường mới có tham số lạ thì bài báo lỗi, buộc khai báo cách thử).
Không gọi AI: không có khóa Gemini trong kiểm thử.
"""

import re
from typing import Any

from conftest import FIXTURES
from fastapi.testclient import TestClient

from studio import main

client = TestClient(main.app)
# Đường quản lý chính phiên làm việc: mở theo mã phiên là đúng chức năng, không phải rò dữ liệu.
NOT_WORKSPACE_DATA = re.compile(r"^/api/workspaces/")
# Thân và tham số hợp lệ cho đường cần chúng: thiếu thì yêu cầu bị chặn ở bước kiểm khuôn (422)
# trước bước kiểm phiên, và bài kiểm sẽ đạt mà không chứng minh được gì.
PAYLOADS: dict[tuple[str, str], tuple[Any, dict[str, Any]]] = {
    ("PUT", "/api/tables/{table_id}/mapping/columns/{position}"): ({"field_key": "order_id"}, {}),
    ("POST", "/api/tables/{table_id}/cleaning/cells"): (
        {"row_ref": 2, "field_key": "amount", "value": "1000"}, {}
    ),
    ("POST", "/api/tables/{table_id}/cleaning/suggestions/accept"): (
        None, {"row_ref": 2, "field_key": "amount"}
    ),
    ("POST", "/api/tables/{table_id}/cleaning/rows"): (
        {"row_refs": [2], "decision": "EXCLUDE"}, {}
    ),
    ("PUT", "/api/tables/{table_id}/cleaning/date-order"): (
        {"field_key": "order_date", "order": "MDY"}, {}
    ),
    ("POST", "/api/recon/runs/{run_id}/actions"): ({"action": "RESOLVE", "kind": "ONLY_IN_A"}, {}),
    ("PUT", "/api/recon/results/{result_id}/note"): ({"note": "x"}, {}),
    ("GET", "/api/recon/chains/{chain_id}/trace"): (None, {"table_id": "{table_id}", "row_ref": 2}),
    ("POST", "/api/recon/runs/{run_id}/choose"): (
        {"result_id": "{result_id}", "left_refs": [2], "right_refs": [2]}, {}
    ),
    ("POST", "/api/recon/runs/{run_id}/match"): ({"left_refs": [2], "right_refs": [2]}, {}),
    ("POST", "/api/assistant/messages/{message_id}/actions/{action_id}"): (
        {"decision": "CONFIRM"}, {}
    ),
}


def _fill(value: Any, ids: dict[str, str]) -> Any:
    """Thay "{table_id}"… trong thân, tham số bằng mã thật của phiên chủ."""
    if isinstance(value, str) and value.startswith("{") and value.endswith("}"):
        return ids[value[1:-1]]
    if isinstance(value, dict):
        return {key: _fill(item, ids) for key, item in value.items()}
    return value


def _workspace(name: str) -> dict[str, str]:
    reply = client.post("/api/workspaces", json={"name": name})
    assert reply.status_code == 201, reply.text
    return {"X-Workspace-Id": reply.json()["id"]}


def _ids_of_workspace(headers: dict[str, str]) -> dict[str, str]:
    """Tạo đủ loại đối tượng trong một phiên: bộ dữ liệu, bảng, chuỗi, lần chạy, kết quả,
    hội thoại."""
    tables = []
    dataset_id = ""
    for name in ("don-hang-cua-hang.csv", "giao-dich-cong-thanh-toan.csv"):
        reply = client.post(
            "/api/datasets", files={"file": (name, (FIXTURES / name).read_bytes())},
            headers=headers,
        )
        dataset_id = reply.json()["dataset"]["id"]
        detail = client.get(f"/api/datasets/{dataset_id}", headers=headers).json()
        tables += [table["id"] for table in detail["tables"]]
    reply = client.post("/api/recon/chains", json={"table_ids": tables}, headers=headers)
    chain = client.get(f"/api/recon/chains/{reply.json()['id']}", headers=headers).json()
    assert chain["status"] == "READY", chain
    run_id = chain["runs"][0]["id"]
    page = client.get(
        f"/api/recon/runs/{run_id}/results", params={"group": "todo", "limit": 1},
        headers=headers,
    ).json()
    thread = client.post("/api/assistant/threads", json={}, headers=headers).json()
    return {
        "dataset_id": dataset_id,
        "table_id": tables[0],
        "chain_id": chain["id"],
        "run_id": run_id,
        "result_id": page["items"][0]["id"],
        "thread_id": thread["id"],
        # Tin nhắn và thẻ: mã bất kỳ của phiên A đều không được lộ; dùng mã hội thoại làm mẫu
        # không có thật vẫn phải trả 404 thay vì lỗi 500.
        "message_id": thread["id"],
        "action_id": "x",
        "position": "0",
    }


def test_no_api_opens_an_object_of_another_workspace() -> None:
    owner = _workspace("Phiên chủ")
    stranger = _workspace("Phiên lạ")
    ids = _ids_of_workspace(owner)
    leaks: list[str] = []
    checked = 0
    # Danh sách đường lấy từ OpenAPI của chính app (FastAPI lồng router nên không liệt kê phẳng).
    for path_template, operations in main.app.openapi()["paths"].items():
        if "{" not in path_template or NOT_WORKSPACE_DATA.match(path_template):
            continue
        names = re.findall(r"{(\w+)}", path_template)
        missing = [name for name in names if name not in ids]
        assert not missing, f"Đường mới {path_template}: khai báo cách thử cho {missing}"
        path = path_template.format(**{name: ids[name] for name in names})
        for method in sorted(operation.upper() for operation in operations):
            body, params = PAYLOADS.get(
                (method, path_template), ({} if method in ("POST", "PUT", "PATCH") else None, {})
            )
            reply = client.request(
                method, path, json=_fill(body, ids), params=_fill(params, ids), headers=stranger
            )
            checked += 1
            # Phải là 404 "không tìm thấy": mã khác (kể cả 422) nghĩa là chưa tới bước kiểm phiên.
            if reply.status_code != 404:
                leaks.append(f"{method} {path_template} → {reply.status_code} {reply.text[:120]}")
    assert checked >= 35
    assert not leaks, leaks
    # Chính chủ vẫn mở được (bài kiểm không chỉ đúng vì mọi thứ đều 404).
    assert client.get(f"/api/recon/chains/{ids['chain_id']}", headers=owner).status_code == 200
