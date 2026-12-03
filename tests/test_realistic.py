"""Kiểm trên bộ dữ liệu "thực tế" (tests/fixtures/thuc-te/, sinh bởi
tools/make_realistic_fixtures.py).

Bộ này mô phỏng tệp xuất thật: bảng đơn gộp hai kênh (website W2612-0001, sàn 2612DD…), mã gõ
tay trong nội dung chuyển khoản (viết thường, mất gạch nối), tiêu đề hai tầng "Phát sinh Nợ/Có",
dòng "Tổng cộng", "Số dư đầu kỳ", hoàn tiền một phần qua ví và sàn. Mỗi lỗi tìm được khi chạy bộ
này trên app thật có một bài kiểm ở đây; bài cuối đo cả chuỗi so với đáp án. Không gọi AI.
"""

import csv
import io
import zipfile
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from conftest import ROOT
from fastapi.testclient import TestClient

from studio import main
from studio.config import settings
from studio.matching_rounds import key_match
from studio.reading import ROW_REF, RawSheet, ReadError, build_table, read_xlsx
from studio.recon_verification import verify
from studio.reconciliation import (
    ReconConfig,
    Row,
    Side,
    description_name,
    extract_keys,
    key_form,
    learn_code_pattern,
    reconcile,
    summarize,
)
from studio.value_parsers import is_cancelled_status, is_summary_label

client = TestClient(main.app)
REALISTIC = ROOT / "tests" / "fixtures" / "thuc-te"
FILES = ["don-hang.xlsx", "giao-dich-vi.csv", "doi-soat-san.xlsx", "sao-ke.xlsx"]
PAIRED_KINDS = ("MATCHED", "MANY_TO_ONE", "ONE_TO_MANY", "AMOUNT_MISMATCH")
# Ánh xạ người dùng xác nhận (đúng như Gemini gợi ý trên app thật ngày 03/12/2026). Chỉ có quy
# tắc (không AI) thì vài cột còn sai, ví dụ "Số chứng từ" thành mã tham chiếu ngân hàng; bài này
# kiểm engine nên đặt ánh xạ như người dùng bấm xác nhận.
MAPPING: dict[str, dict[str, str | None]] = {
    "don-hang.xlsx": {
        "STT": None, "Số chứng từ": "order_id", "Thời điểm đặt": "order_date",
        "Khách hàng": "customer_name", "Điện thoại": "customer_phone", "Kênh bán": None,
        "Hình thức TT": "payment_method", "Tổng thanh toán": "amount", "Trạng thái": "status",
    },
    "giao-dich-vi.csv": {
        "Mã giao dịch": "payment_id", "Mã đơn hàng": "order_id",
        "Thời gian thanh toán": "transaction_date", "Số tiền": "amount", "Phí giao dịch": "fee",
        "Tiền thực nhận": "net_amount", "Mã quyết toán": "payment_batch", "Loại GD": "status",
    },
    "doi-soat-san.xlsx#Chi tiết đơn": {
        "Mã đơn hàng": "order_id", "Ngày hoàn thành": "order_date",
        "Doanh thu sản phẩm": "amount", "Phí cố định": "fee", "Phí dịch vụ": None,
        "Phí thanh toán": None, "Tổng tiền được thanh toán": "net_amount",
        "Mã phiên thanh toán": "payment_batch",
    },
    "sao-ke.xlsx": {
        "Ngày GD": "transaction_date", "Số bút toán": "bank_ref", "Diễn giải": "description",
        "Phát sinh Nợ": "debit", "Phát sinh Có": "credit", "Số dư": "balance",
    },
}


# ---------------------------------------------------------------- từng lỗi


def test_key_form_ignores_case_and_separators() -> None:
    assert key_form("w2612-0045") == key_form("W26120045") == "W26120045"
    assert key_form(" HD.000123 ") == "HD000123"


def test_code_pattern_covers_an_orders_table_with_two_channels() -> None:
    """70% mã website, 30% mã sàn ngẫu nhiên: không hình dạng nào đủ 90% nhưng hai hình dạng
    cùng phủ đủ, nên vẫn học được mẫu (trước đây trả None, cặp đơn ↔ sao kê không chạy)."""
    web = [f"W2612-{n:04d}" for n in range(1, 71)]
    shop = [f"2612{chr(65 + n % 26)}{n % 10}X{chr(70 + n % 9)}{n % 7}Q{n % 3}H" for n in range(30)]
    pattern = learn_code_pattern(web + shop)
    assert pattern is not None
    extract = {"source": "description", "kind": "code", "pattern": pattern}
    assert [key_form(k) for k in extract_keys("MBVCB.123.ck w26120045 ng van a", extract)] == [
        "W26120045"
    ]
    assert [key_form(k) for k in extract_keys(f"CK {shop[3]} TT", extract)] == [key_form(shop[3])]
    # Số tài khoản, số tiền và từ thường không bị tách nhầm thành mã.
    assert extract_keys("CHUYEN TIEN 0123456789012 500000 THANH TOAN", extract) == []


def test_single_shape_pattern_is_unchanged() -> None:
    pattern = learn_code_pattern([f"HD{n:06d}" for n in range(1, 50)])
    assert pattern == r"(?<![A-Z0-9])HD\d{6}(?![A-Z0-9])"


def test_partial_refund_status_is_not_a_cancelled_order() -> None:
    assert is_cancelled_status("Đã hủy")
    assert is_cancelled_status("Hoàn tiền")
    assert not is_cancelled_status("Hoàn tiền một phần")
    assert not is_cancelled_status("Partially refunded")


def test_given_name_that_looks_like_a_noise_word_is_kept() -> None:
    # Tên gọi Chi, Anh trùng danh xưng "chị", "anh" sau khi bỏ dấu: chỉ bỏ danh xưng ở đầu.
    assert description_name("DANG THI CHI chuyen khoan", []) == "dang thi chi"
    assert description_name("DANG NGOC ANH chuyen khoan", []) == "dang ngoc anh"
    assert description_name("CK TIEN HANG CHI LAN", []) == "lan"
    assert description_name("ANH CHUYEN KHOAN", []) is None
    # Chữ của cụm nghiệp vụ ("tiền hàng", "thanh toán") cũng là tên Hằng, Thanh: chỉ bỏ trọn cụm.
    assert description_name("PHAM THI HANG chuyen khoan", []) == "pham thi hang"
    assert description_name("TRAN VAN THANH THANH TOAN TIEN HANG", []) == "tran van thanh"
    assert description_name("THANH TOAN TIEN DON HANG", []) is None


def test_summary_labels_match_whole_cells_only() -> None:
    for label in ("Tổng cộng", "TỔNG CỘNG:", "Số dư đầu kỳ", "Cộng phát sinh", "Grand total"):
        assert is_summary_label(label), label
    for text in ("Thanh toán tổng đơn", "CK tong tien hang", None, ""):
        assert not is_summary_label(text), text


def test_summary_labels_keep_vietnamese_tone_marks() -> None:
    """Bỏ dấu thì họ "Tống", tên "Công" trùng "tổng", "cộng" và cả dòng giao dịch bị bỏ nhầm.
    Tệp không dấu vẫn nhận được qua nhãn nhiều từ."""
    for name in ("Tống", "Công", "CÔNG", "Tong", "cong"):
        assert not is_summary_label(name), name
    for label in ("TONG CONG", "So du cuoi ky", "Tổng", "Cộng"):
        assert is_summary_label(label), label


def test_two_level_header_is_merged_into_column_names() -> None:
    """Ô "Phát sinh" gộp trên hai ô "Nợ", "Có": tên cột ghép, dữ liệu bắt đầu sau tầng hai,
    số dòng gốc vẫn đúng."""
    frame = pl.DataFrame(
        [
            ["Ngày", "Nội dung", "Phát sinh", None, "Số dư"],
            [None, None, "Nợ", "Có", None],
            ["01/12/2026", "CK W2612-0001", None, "500.000", "1.500.000"],
        ],
        schema=[f"c{i}" for i in range(5)],
        orient="row",
    )
    table = build_table(RawSheet(name="Sao kê", frame=frame, first_row=5), 0)
    assert table.column_names == ["Ngày", "Nội dung", "Phát sinh Nợ", "Phát sinh Có", "Số dư"]
    assert table.header_row == 5
    assert table.frame["__row_ref"].to_list() == [7]


def test_full_data_row_below_header_is_not_a_second_header() -> None:
    frame = pl.DataFrame(
        [["Mã đơn", "Khách hàng", "Kênh"], ["W2612-0001", "Nguyễn Văn A", "Website"]],
        schema=["a", "b", "c"],
        orient="row",
    )
    table = build_table(RawSheet(name=None, frame=frame), 0)
    assert table.column_names == ["Mã đơn", "Khách hàng", "Kênh"]
    assert table.frame.height == 1


def test_sparse_first_data_row_under_an_unnamed_column_is_kept() -> None:
    """Dòng dữ liệu đầu chỉ điền vài ô chữ, có ô nằm dưới cột không tên: vẫn là dữ liệu (cột
    dưới nó là chữ, không phải số), không bị nuốt thành tầng tiêu đề thứ hai."""
    frame = pl.DataFrame(
        [
            ["Mã đơn", "Khách hàng", None, "Ghi chú"],
            [None, "Nguyễn An", "giao gấp", None],
            ["HD1", "Lê Bình", "gọi trước", "x"],
        ],
        schema=list("abcd"),
        orient="row",
    )
    table = build_table(RawSheet(name=None, frame=frame), 0)
    assert table.column_names == ["Mã đơn", "Khách hàng", "Cột 3", "Ghi chú"]
    assert table.frame["__row_ref"].to_list() == [2, 3]


def test_excel_that_unpacks_far_beyond_the_upload_limit_is_refused() -> None:
    """Tệp nén "bom": vài trăm KB mà giải nén ra hơn 500 MB bị từ chối trước khi đọc."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        with archive.open("xl/worksheets/sheet1.xml", "w", force_zip64=True) as sheet:
            block = b"0" * (1024 * 1024)
            for _ in range(10 * settings.max_upload_bytes // len(block) + 1):
                sheet.write(block)
    content = buffer.getvalue()
    assert len(content) < settings.max_upload_bytes
    with pytest.raises(ReadError, match="quá lớn khi giải nén"):
        read_xlsx(content)
    # Tệp Excel thật của bộ dữ liệu vẫn đọc được.
    assert read_xlsx((REALISTIC / "sao-ke.xlsx").read_bytes())


def _row(ref: int, key: str, amount: int) -> Row:
    return Row(
        ref=ref, keys=[key], amount=Decimal(amount), day=date(2026, 12, 1), name=None,
        cancelled=False, category={},
    )


def test_refund_row_is_grouped_with_its_order_and_waits_for_review() -> None:
    """Owner chọn "ghép kèm, chờ xác nhận": dòng hoàn tiền âm cùng mã không còn là "Trùng"."""
    config = ReconConfig(key_left="order_id", key_right="order_id", amount_left="amount",
                         amount_right="amount")
    outcome = key_match.run(
        [_row(10, "W2612-0007", 500_000)],
        [_row(3, "w26120007", 500_000), _row(9, "W2612-0007", -150_000)],
        config,
    )
    assert len(outcome.results) == 1
    result = outcome.results[0]
    assert (result.left_refs, result.right_refs) == ([10], [3, 9])
    assert result.kind == "AMOUNT_MISMATCH" and result.needs_review
    assert result.reasons[0]["code"] == "REFUND"
    assert "150.000" in result.reasons[0]["text"] and "350.000" in result.reasons[0]["text"]


def test_same_sign_extra_row_is_still_a_duplicate() -> None:
    config = ReconConfig(key_left="order_id", key_right="order_id", amount_left="amount",
                         amount_right="amount")
    outcome = key_match.run(
        [_row(10, "HD1", 500_000)], [_row(3, "HD1", 500_000), _row(4, "HD1", 500_000)], config
    )
    assert sorted(result.kind for result in outcome.results) == ["DUPLICATE", "MATCHED"]


def test_underpayment_and_top_up_with_the_same_code_are_grouped() -> None:
    """Khách chuyển thiếu rồi "CK BO SUNG" cùng mã: hai lần chuyển cộng lại bằng đúng tiền đơn
    thì ghép nhóm, không còn "lệch tiền" cộng một dòng "Trùng"."""
    config = ReconConfig(key_left="order_id", key_right="order_id", amount_left="amount",
                         amount_right="amount")
    outcome = key_match.run(
        [_row(5, "W2612-0001", 487_000)],
        [_row(20, "W2612-0001", 467_000), _row(27, "W2612-0001 ", 20_000)],
        config,
    )
    assert [(r.kind, r.left_refs, r.right_refs) for r in outcome.results] == [
        ("ONE_TO_MANY", [5], [20, 27])
    ]
    assert not outcome.results[0].needs_review
    # Cộng lại vẫn không đủ thì giữ như cũ: lệch tiền và dòng trùng mã để người dùng xem.
    outcome = key_match.run(
        [_row(5, "W2612-0001", 487_000)],
        [_row(20, "W2612-0001", 467_000), _row(27, "W2612-0001", 10_000)],
        config,
    )
    assert sorted(r.kind for r in outcome.results) == ["AMOUNT_MISMATCH", "DUPLICATE"]


def _bank_refund_case(signed: bool) -> tuple[pl.DataFrame, pl.DataFrame, ReconConfig]:
    """Hai đơn (một đã hủy) trả bằng chuyển khoản; sao kê có tiền vào của cả hai, một dòng Nợ
    hoàn tiền cho đơn đã hủy, một dòng Nợ chi lương và một dòng Nợ ghi mã không có đơn."""
    money = pl.Decimal(20, 2)
    orders = pl.DataFrame(
        {
            ROW_REF: [2, 3],
            "order_id": ["W2612-0242", "W2612-0243"],
            "amount": [Decimal(877_000), Decimal(500_000)],
            "is_cancelled": [True, False],
        },
        schema={ROW_REF: pl.Int64, "order_id": pl.String, "amount": money,
                "is_cancelled": pl.Boolean},
    )
    bank = pl.DataFrame(
        {
            ROW_REF: [8, 9, 10, 11, 12],
            "description": ["w26120242 chuyen khoan", "W2612-0243 CK", "HOAN TIEN DON W2612-0242",
                            "TRA LUONG THANG 11", "HOAN TIEN DON W2612-0999"],
            "credit": [Decimal(877_000), Decimal(500_000), None, None, None],
            "debit": [None, None, Decimal(877_000), Decimal(48_500_000), Decimal(120_000)],
        },
        schema={ROW_REF: pl.Int64, "description": pl.String, "credit": money, "debit": money},
    )
    config = ReconConfig(
        key_left="order_id", key_right=None, amount_left="amount", amount_right="credit",
        extract={"source": "description", "kind": "code", "pattern": r"W\d{4}[^A-Z0-9]?\d{4}"},
        outflow_right="debit", signed_outflow=signed,
    )
    return orders, bank, config


def _run_and_verify(signed: bool) -> tuple[list[Any], dict[str, Any]]:
    orders, bank, config = _bank_refund_case(signed)
    results = reconcile(Side(orders), Side(bank), config)
    stored = [
        {"kind": r.kind, "left_refs": r.left_refs, "right_refs": r.right_refs,
         "amount_left": r.amount_left, "amount_right": r.amount_right}
        for r in results
    ]
    report = verify(orders, bank, stored, config.to_json(), summarize(results))
    return results, report


def test_bank_refund_of_a_cancelled_order_is_grouped_with_it() -> None:
    """Owner chọn ghép dòng Nợ hoàn tiền (03/12/2026): dòng tiền ra ghi mã của một đơn đã ghép
    vào cùng kết quả với đơn đó, chờ xác nhận; tiền ra không có chủ vẫn ngoài phạm vi."""
    results, report = _run_and_verify(signed=True)
    assert report["passed"], report
    by_refs = {(tuple(r.left_refs), tuple(r.right_refs)): r for r in results}
    refund = by_refs[((2,), (8, 10))]
    assert refund.kind == "AMOUNT_MISMATCH" and refund.needs_review
    assert refund.amount_right == 0  # 877.000 vào, 877.000 hoàn lại
    codes = [reason["code"] for reason in refund.reasons]
    assert codes[0] == "REFUND" and "CANCELLED_REFUNDED" in codes
    assert "thực nhận 0đ" in refund.reasons[0]["text"]
    assert by_refs[((3,), (9,))].kind == "MATCHED"
    # Chi lương và hoàn tiền cho mã không có đơn: vẫn ngoài phạm vi, tiền ghi số âm.
    for ref, amount in ((11, -48_500_000), (12, -120_000)):
        item = by_refs[((), (ref,))]
        assert item.kind == "OUT_OF_SCOPE" and item.amount_right == amount


def test_old_runs_without_the_flag_keep_debit_lines_out_of_scope() -> None:
    """Lần chạy cũ (cấu hình không có signed_outflow) giữ cách cũ và vẫn qua kiểm chứng."""
    results, report = _run_and_verify(signed=False)
    assert report["passed"], report
    out = {r.right_refs[0] for r in results if r.kind == "OUT_OF_SCOPE" and r.right_refs}
    assert out == {10, 11, 12}


def test_refund_code_shared_by_two_results_is_not_guessed() -> None:
    orders, bank, config = _bank_refund_case(True)
    orders = pl.concat([orders, orders.with_columns(pl.Series(ROW_REF, [4, 5]))])
    bank = pl.concat([bank, bank.filter(pl.col(ROW_REF) <= 9).with_columns(
        pl.Series(ROW_REF, [13, 14]))])
    results = reconcile(Side(orders), Side(bank), config)
    refund = next(r for r in results if 10 in r.right_refs)
    assert refund.kind == "OUT_OF_SCOPE"


# ---------------------------------------------------------------- cả chuỗi so với đáp án


def _all_results(run_id: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    items: dict[str, dict[str, Any]] = {}
    for group in ("todo", "explained", "resolved", "matched", "pending", "out_of_scope"):
        offset = 0
        while True:
            page = client.get(
                f"/api/recon/runs/{run_id}/results",
                params={"group": group, "offset": offset, "limit": 200},
                headers=headers,
            ).json()
            items |= {item["id"]: item for item in page["items"]}
            offset += 200
            if offset >= page["total"]:
                break
    return list(items.values())


def _answer_key(folder: Path) -> dict[tuple[str, str], set[tuple[int, int]]]:
    truth: dict[tuple[str, str], set[tuple[int, int]]] = defaultdict(set)
    with (folder / "dap-an.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            truth[(row["left_file"], row["right_file"])].add(
                (int(row["left_row"]), int(row["right_row"]))
            )
    return truth


def test_realistic_chain_matches_the_answer_key() -> None:
    workspace = client.post("/api/workspaces", json={"name": "Bộ thực tế"}).json()
    headers = {"X-Workspace-Id": workspace["id"]}
    file_of: dict[str, str] = {}  # nhãn bảng → khóa tệp trong đáp án
    try:
        for name in FILES:
            reply = client.post(
                "/api/datasets", files={"file": (name, (REALISTIC / name).read_bytes())},
                headers=headers,
            )
            assert reply.status_code in (200, 201, 202), reply.text
            dataset = client.get(
                f"/api/datasets/{reply.json()['dataset']['id']}", headers=headers
            ).json()
            for table in dataset["tables"]:
                if table["status"] == "READY":
                    key = name + (f"#{table['sheet_name']}" if name == "doi-soat-san.xlsx" else "")
                    file_of[table["id"]] = key
        for table_id, key in file_of.items():
            wanted = MAPPING.get(key)
            if wanted is None:
                continue  # sheet "Tổng quan" của sàn: không phải bảng giao dịch
            mapping = client.get(f"/api/tables/{table_id}/mapping", headers=headers).json()
            assert {c["column_name"] for c in mapping["columns"]} == set(wanted), key
            for column in mapping["columns"]:
                field = wanted[column["column_name"]]
                if column.get("field_key") != field or column.get("status") != "CONFIRMED":
                    reply = client.put(
                        f"/api/tables/{table_id}/mapping/columns/{column['position']}",
                        json={"field_key": field}, headers=headers,
                    )
                    assert reply.status_code == 200, reply.text

        # Dòng tổng, số dư tự bỏ; không còn câu hỏi "thiếu trường" cho chúng.
        for table_id, key in file_of.items():
            cleaning = client.get(f"/api/tables/{table_id}/cleaning", headers=headers).json()
            if key in ("don-hang.xlsx", "sao-ke.xlsx"):
                assert cleaning["summary"]["summary_rows"], key

        period = client.get("/api/recon/periods", headers=headers).json()[0]
        reply = client.post(
            "/api/recon/chains", json={"table_ids": [t["id"] for t in period["tables"]]},
            headers=headers,
        )
        assert reply.status_code == 202, reply.text
        chain = client.get(f"/api/recon/chains/{reply.json()['id']}", headers=headers).json()
        assert chain["status"] == "READY", chain

        truth = _answer_key(REALISTIC)
        seen: set[tuple[str, str]] = set()
        for run in chain["runs"]:
            detail = client.get(f"/api/recon/runs/{run['id']}", headers=headers).json()
            pair = (file_of[detail["left"]["id"]], file_of[detail["right"]["id"]])
            seen.add(pair)
            assert detail["verification"]["passed"], (pair, detail["verification"])
            linked: set[tuple[int, int]] = set()
            for item in _all_results(run["id"], headers):
                if item["kind"] in PAIRED_KINDS:
                    linked |= {
                        (a["row_ref"], b["row_ref"])
                        for a in item["left"] if not a.get("carried")
                        for b in item["right"]
                    }
            real = truth.get(pair, set())
            correct = linked & real
            precision = len(correct) / max(len(linked), 1)
            recall = len(correct) / max(len(real), 1)
            print(f"\n{pair[0]} ↔ {pair[1]}: precision {precision:.2%}, recall {recall:.2%}")
            assert precision >= 0.99, (pair, sorted(linked - real)[:10])
            assert recall >= 0.95, (pair, sorted(real - linked)[:10])
        # Cặp đơn ↔ sao kê (khách chuyển khoản thẳng) phải được chạy.
        assert set(truth) <= seen, sorted(set(truth) - seen)
    finally:
        client.delete(f"/api/workspaces/{workspace['id']}")
