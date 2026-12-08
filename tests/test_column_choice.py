"""Kiểm chọn cột đối soát: người dùng chọn cột mã, cách ghép, cột tiền cho một cặp bảng; lựa chọn
được lưu, áp dụng cho lần chạy sau (kể cả chuỗi), ghi nhật ký; lựa chọn không dùng được bị từ chối.
"""

from datetime import date
from decimal import Decimal
from typing import Any

import polars as pl
import pytest
from conftest import FIXTURES
from fastapi.testclient import TestClient

from studio import main
from studio.reading import ROW_REF
from studio.reconciliation import ColumnChoice, suggest_config

client = TestClient(main.app)


def upload(name: str) -> list[dict[str, Any]]:
    reply = client.post("/api/datasets", files={"file": (name, (FIXTURES / name).read_bytes())})
    tables: list[dict[str, Any]] = client.get(
        f"/api/datasets/{reply.json()['dataset']['id']}"
    ).json()["tables"]
    return tables


def pair(left: str, right: str) -> dict[str, str]:
    return {"left_table_id": left, "right_table_id": right}


def latest_audit(action: str) -> dict[str, Any] | None:
    items = client.get("/api/audit", params={"limit": 10}).json()["items"]
    return next((entry for entry in items if entry["action"] == action), None)


# ---------------------------------------------------------------- engine


def _frames() -> tuple[pl.DataFrame, pl.DataFrame]:
    left = pl.DataFrame(
        {
            ROW_REF: [2, 3, 4],
            "order_id": ["HD1", "HD2", "HD3"],
            "payment_id": ["P1", "P2", "P3"],
            "amount": [Decimal(100), Decimal(200), Decimal(300)],
            "order_date": [date(2026, 10, 1)] * 3,
        }
    )
    right = pl.DataFrame(
        {
            ROW_REF: [2, 3, 4],
            "order_id": ["HD1", "HD2", "HD3"],
            "payment_id": ["P1", "P2", "P3"],
            "amount": [Decimal(100), Decimal(200), Decimal(300)],
            "transaction_date": [date(2026, 10, 1)] * 3,
        }
    )
    return left, right


def test_engine_follows_the_chosen_key_mode() -> None:
    left, right = _frames()
    config, _ = suggest_config(left, right)
    assert config.key_left is not None  # tự chọn: có cột mã

    chosen, _ = suggest_config(
        left, right, ColumnChoice(key="COLUMNS", key_left="payment_id", key_right="payment_id")
    )
    assert (chosen.key_left, chosen.key_right) == ("payment_id", "payment_id")

    none, _ = suggest_config(left, right, ColumnChoice(key="NONE"))
    assert none.key_left is None and none.key_right is None and none.extract is None


def test_engine_refuses_choices_it_cannot_use() -> None:
    left, right = _frames()
    with pytest.raises(ValueError, match="Cột mã đã chọn"):
        suggest_config(
            left, right, ColumnChoice(key="COLUMNS", key_left="order_id", key_right="bank_ref")
        )
    with pytest.raises(ValueError, match="Không tách được mã"):
        suggest_config(left, right, ColumnChoice(key="EXTRACT"))
    with pytest.raises(ValueError, match="Cột tiền đã chọn"):
        suggest_config(left, right, ColumnChoice(amount_left="amount", amount_right="fee"))


def test_column_choice_round_trips_through_json() -> None:
    choice = ColumnChoice(key="COLUMNS", key_left="order_id", key_right="order_id")
    assert ColumnChoice.from_json(choice.to_json()) == choice
    assert ColumnChoice().is_auto() and not ColumnChoice(key="NONE").is_auto()


# ---------------------------------------------------------------- API


def test_saved_choice_is_used_by_preview_and_runs_and_is_audited() -> None:
    pos = upload("don-hang-cua-hang.csv")[0]["id"]
    gateway = upload("giao-dich-cong-thanh-toan.csv")[0]["id"]

    auto = client.post("/api/recon/preview", json=pair(pos, gateway)).json()
    assert auto["choice"] is None
    assert auto["columns"]["current"]["key"] == "COLUMNS"
    assert auto["columns"]["can_extract"] is False
    assert auto["columns"]["keys"] and auto["columns"]["amounts"]

    saved = client.put("/api/recon/settings", json={**pair(pos, gateway), "key": "NONE"})
    assert saved.status_code == 200, saved.text
    assert saved.json()["columns"]["current"]["key"] == "NONE"
    assert saved.json()["rerun"] is None

    # Xem lại cấu hình và chạy đối soát: dùng đúng lựa chọn đã lưu.
    again = client.post("/api/recon/preview", json=pair(pos, gateway)).json()
    assert again["choice"]["key"] == "NONE"
    assert again["config"]["key_left"] is None
    run = client.post("/api/recon/runs", json=pair(pos, gateway)).json()
    stored = client.get(f"/api/recon/runs/{run['id']}").json()
    assert stored["config"]["key_left"] is None
    assert stored["verification"]["passed"]

    logged = latest_audit("COLUMN_CHOICE")
    assert logged is not None
    assert logged["object_label"] == "don-hang-cua-hang ↔ giao-dich-cong-thanh-toan"
    assert logged["before"] is None and logged["after"]["key"] == "NONE"

    # Lựa chọn không dùng được: báo lỗi, giữ nguyên lựa chọn cũ.
    for body in (
        {"key": "EXTRACT"},  # bảng cổng thanh toán không có cột nội dung chuyển khoản
        {"key": "COLUMNS", "key_left": "order_id", "key_right": "bank_ref"},
        {"amount_left": "amount", "amount_right": "balance"},
    ):
        refused = client.put("/api/recon/settings", json={**pair(pos, gateway), **body})
        assert refused.status_code == 422, body
        assert refused.json()["detail"]["code"] == "CANNOT_RECONCILE"
    assert client.post("/api/recon/preview", json=pair(pos, gateway)).json()["choice"] == {
        "key": "NONE",
        "key_left": None,
        "key_right": None,
        "amount_left": None,
        "amount_right": None,
    }

    # Về "tự chọn": xóa lựa chọn, cấu hình lại như ban đầu.
    reset = client.put("/api/recon/settings", json={**pair(pos, gateway), "key": "AUTO"})
    assert reset.status_code == 200
    back = client.post("/api/recon/preview", json=pair(pos, gateway)).json()
    assert back["choice"] is None
    assert back["columns"]["current"] == auto["columns"]["current"]
    assert latest_audit("COLUMN_CHOICE")["after"] is None  # type: ignore[index]


def test_same_table_and_foreign_chain_are_refused() -> None:
    pos = upload("don-hang-cua-hang.csv")[0]["id"]
    gateway = upload("giao-dich-cong-thanh-toan.csv")[0]["id"]
    same = client.put("/api/recon/settings", json={**pair(pos, pos), "key": "NONE"})
    assert same.status_code == 422
    missing = client.put(
        "/api/recon/settings",
        json={
            **pair(pos, gateway),
            "key": "NONE",
            "chain_id": "00000000-0000-0000-0000-000000000001",
        },
    )
    assert missing.status_code == 404
    # Từ chối thì không lưu gì.
    assert client.post("/api/recon/preview", json=pair(pos, gateway)).json()["choice"] is None


def test_choice_inside_a_chain_reruns_the_chain_with_the_new_columns() -> None:
    for name in (
        "don-hang-cua-hang.csv",
        "giao-dich-cong-thanh-toan.csv",
        "don-hang-san-tmdt.xlsx",
        "sao-ke-ngan-hang.xlsx",
    ):
        upload(name)
    period = client.get("/api/recon/periods").json()[0]
    chain = client.post(
        "/api/recon/chains", json={"table_ids": [table["id"] for table in period["tables"]]}
    ).json()
    runs = client.get(f"/api/recon/chains/{chain['id']}").json()["runs"]
    first = runs[0]
    left, right = first["left"]["id"], first["right"]["id"]
    reply = client.put(
        "/api/recon/settings",
        json={**pair(left, right), "key": "NONE", "chain_id": chain["id"]},
    )
    assert reply.status_code == 200, reply.text
    new_chain = reply.json()["rerun"]["chain_id"]
    assert new_chain and new_chain != chain["id"]
    rerun = client.get(f"/api/recon/chains/{new_chain}").json()
    assert rerun["status"] == "READY" and rerun["verified"]
    # Cặp vẫn thuộc chuỗi (người dùng đã khẳng định hai bảng đối chiếu được) và không dùng mã.
    same = next(
        run for run in rerun["runs"]
        if (run["left"]["id"], run["right"]["id"]) == (left, right)
    )
    detail = client.get(f"/api/recon/runs/{same['id']}").json()
    assert detail["config"]["key_left"] is None
    assert len(rerun["runs"]) == len(runs)
