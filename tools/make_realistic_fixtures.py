"""Sinh bộ kiểm thử "như người dùng thật" có đáp án: tests/fixtures/thuc-te/.

Bộ này thiết kế độc lập với bộ mẫu (`tests/fixtures/sales/`) và bộ kiểm mù cũ
(`tests/fixtures/blind/`): tên cột, dạng mã, dạng ngày và tiền đều khác, và gồm những thứ
tệp xuất từ hệ thống thật hay có mà các bộ cũ chưa có:

- **Chuỗi ba bên mới:** đơn hàng (website + sàn) ↔ ví điện tử / bảng đối soát của sàn ↔
  sao kê ngân hàng.
- **Trả gộp trừ phí:** ví quyết toán mỗi ngày một khoản bằng tổng tiền thực nhận (đã trừ phí)
  của mọi giao dịch trong ngày; sàn chuyển mỗi phiên một khoản bằng tổng tiền thanh toán của
  các đơn đã hoàn thành, kể cả dòng điều chỉnh âm khi hoàn tiền.
- **Tệp bẩn kiểu thật:** Excel có dòng tên báo cáo phía trên (ô gộp), dòng "Tổng cộng" cuối
  bảng, sheet tổng quan không phải bảng dữ liệu, sao kê có tiêu đề hai tầng ("Phát sinh" gộp
  trên "Nợ"/"Có") và dòng số dư đầu/cuối kỳ; CSV của ví lưu Windows-1258, dấu `;`, tiền âm
  trong ngoặc; ngày đơn hàng kiểu Mỹ M/D/YYYY h:mm AM/PM.
- **Hoàn tiền, đơn sửa:** hoàn một phần qua ví/sàn, khách chuyển thiếu rồi chuyển bù, chuyển
  thừa, một lần chuyển cho hai đơn, chỉ ghi tên không ghi mã, mã viết thường/không gạch nối,
  đơn hủy sau khi đã nhận tiền rồi hoàn lại cho khách.

`dap-an.csv` ghi mọi liên kết thật giữa hai dòng của hai bảng (số dòng là số dòng trong tệp
gốc, như `row_ref` của hệ thống). Không chỉnh quy tắc engine theo bộ này: nó dùng để đo và tìm
lỗi. Dữ liệu tổng hợp, không phải dữ liệu thật, không mang tên doanh nghiệp thật. Chạy lại luôn
ra cùng kết quả (hạt giống cố định):

    uv run --locked python tools/make_realistic_fixtures.py
"""

import argparse
import csv
import random
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import xlsxwriter

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "thuc-te"
SEED = 20261203
FIRST_DAY = date(2026, 12, 1)
ORDER_DAYS = 16  # đơn đặt từ 01/12 đến 16/12
BANK_LAST_DAY = date(2026, 12, 21)  # sao kê tới hết 21/12: mọi khoản quyết toán đã về
ORDER_COUNT = 560

ORDERS_FILE = "don-hang.xlsx"
WALLET_FILE = "giao-dich-vi.csv"
MARKET_FILE = "doi-soat-san.xlsx"
MARKET_SHEET = "Chi tiết đơn"
BANK_FILE = "sao-ke.xlsx"

FAMILY = [
    "Nguyễn",
    "Trần",
    "Lê",
    "Phạm",
    "Hoàng",
    "Phan",
    "Vũ",
    "Đặng",
    "Bùi",
    "Đỗ",
    "Ngô",
    "Dương",
]
MIDDLE = ["Văn", "Thị", "Minh", "Ngọc", "Gia", "Quốc", "Hữu", "Thu", "Đức", "Khánh", "Bảo"]
GIVEN = [
    "Anh",
    "Bảo",
    "Chi",
    "Duy",
    "Hằng",
    "Hiền",
    "Hưng",
    "Khôi",
    "Lâm",
    "Ly",
    "My",
    "Ngân",
    "Nhi",
    "Phong",
    "Quỳnh",
    "Sang",
    "Thắng",
    "Thư",
    "Tín",
    "Trâm",
    "Uyên",
    "Việt",
    "Xuân",
]


@dataclass
class Order:
    code: str
    created: datetime
    buyer: str
    phone: str
    channel: str  # "Website", "Sàn"
    method: str  # "Ví điện tử", "Chuyển khoản", "Tiền mặt", "Sàn thu hộ"
    amount: int
    status: str = "Hoàn thành"  # "Hoàn thành", "Đã hủy", "Hoàn tiền một phần"
    row: int = 0


@dataclass
class Line:
    """Một dòng của bảng ví, bảng sàn hoặc sao kê, kèm sự thật nó liên quan tới dòng nào."""

    values: dict[str, Any]
    day: date
    links: list[tuple["Order | Line", str]] = field(default_factory=list)
    row: int = 0


# Dấu huyền, sắc, ngã, hỏi, nặng: Windows-1258 ghi rời, không có chữ dựng sẵn.
TONE_MARKS = frozenset("\u0300\u0301\u0303\u0309\u0323")


def plain_upper(text: str) -> str:
    """Tên như ngân hàng in: bỏ dấu, viết hoa."""
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(char for char in text if unicodedata.category(char) != "Mn").upper()


def windows_1258(text: str) -> bytes:
    """Mã hóa như Excel "CSV" trên Windows tiếng Việt: chữ có sẵn trong bảng mã (â, ê, ô, ơ, ư,
    ă, đ…) giữ nguyên, năm dấu thanh tách thành ký tự tổ hợp rời đứng sau chữ đó."""
    out = b""
    for char in text:
        try:
            out += char.encode("cp1258")
        except UnicodeEncodeError:
            parts = unicodedata.normalize("NFD", char)
            tones = "".join(mark for mark in parts if mark in TONE_MARKS)
            base = unicodedata.normalize("NFC", "".join(m for m in parts if m not in TONE_MARKS))
            out += (base + tones).encode("cp1258")
    return out


def money_vn(value: int) -> str:
    """Tiền kiểu Việt, số âm trong ngoặc như kế toán: 1.250.000 / (150.000)."""
    text = f"{abs(value):,}".replace(",", ".")
    return f"({text})" if value < 0 else text


def us_time(moment: datetime) -> str:
    """Ngày giờ kiểu Mỹ M/D/YYYY h:mm AM/PM (phần mềm bán hàng đặt ngôn ngữ tiếng Anh)."""
    hour = moment.hour % 12 or 12
    suffix = "AM" if moment.hour < 12 else "PM"
    return f"{moment.month}/{moment.day}/{moment.year} {hour}:{moment.minute:02d} {suffix}"


def next_business_day(day: date) -> date:
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def build_orders(rng: random.Random) -> list[Order]:
    orders: list[Order] = []
    web_number = 0
    for _ in range(ORDER_COUNT):
        created = datetime.combine(
            FIRST_DAY + timedelta(days=rng.randrange(ORDER_DAYS)), datetime.min.time()
        ) + timedelta(minutes=rng.randrange(7 * 60, 23 * 60))
        buyer = f"{rng.choice(FAMILY)} {rng.choice(MIDDLE)} {rng.choice(GIVEN)}"
        phone = "09" + "".join(rng.choice("0123456789") for _ in range(8))
        amount = rng.randrange(59, 2400) * 1000
        if rng.random() < 0.3:
            channel, method = "Sàn", "Sàn thu hộ"
            code = f"2612{created.day:02d}" + "".join(
                rng.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6)
            )
        else:
            channel = "Website"
            method = rng.choices(["Ví điện tử", "Chuyển khoản", "Tiền mặt"], weights=[45, 40, 15])[
                0
            ]
            code = ""  # mã website đánh số theo thời gian đặt, gán sau khi sắp xếp
        orders.append(Order(code, created, buyer, phone, channel, method, amount))
    orders.sort(key=lambda order: order.created)
    for order in orders:
        if order.channel == "Website":
            web_number += 1
            order.code = f"W2612-{web_number:04d}"
    for order in orders:
        if rng.random() < 0.04:
            order.status = "Đã hủy"
    return orders


def build_wallet(rng: random.Random, orders: list[Order]) -> list[Line]:
    """Giao dịch ví: mỗi đơn ví một giao dịch, vài đơn hoàn một phần thêm một dòng âm."""
    lines: list[Line] = []
    for order in orders:
        if order.method != "Ví điện tử" or order.status == "Đã hủy":
            continue
        paid = order.created + timedelta(minutes=rng.randrange(1, 15))
        roll = rng.random()
        if roll < 0.08:
            reference = order.code.lower()
        elif roll < 0.15:
            reference = order.code.replace("-", "")
        elif roll < 0.19:
            reference = ""  # khách trả qua mã QR chung, ví không biết đơn nào
        else:
            reference = order.code
        fee = round(order.amount * 0.011)
        lines.append(
            Line(
                {
                    "reference": reference,
                    "time": paid,
                    "amount": order.amount,
                    "fee": fee,
                    "kind": "Thanh toán",
                },
                paid.date(),
                [(order, "PAYMENT")],
            )
        )
        if order.created.day <= 13 and rng.random() < 0.06:
            order.status = "Hoàn tiền một phần"
            refund = -(rng.randrange(1, 4) * order.amount // 10 // 1000 * 1000)
            when = paid + timedelta(days=rng.randrange(1, 4), hours=rng.randrange(1, 6))
            lines.append(
                Line(
                    {
                        "reference": order.code,
                        "time": when,
                        "amount": refund,
                        "fee": 0,
                        "kind": "Hoàn tiền",
                    },
                    when.date(),
                    [(order, "REFUND")],
                )
            )
    lines.sort(key=lambda line: line.values["time"])
    for number, line in enumerate(lines, start=1):
        line.values["id"] = f"VP{26120000 + number * 37:010d}"
        line.values["net"] = int(line.values["amount"]) - int(line.values["fee"])
        line.values["batch"] = f"QT{line.day:%Y%m%d}"
    return lines


def build_market(rng: random.Random, orders: list[Order]) -> list[Line]:
    """Bảng đối soát của sàn: đơn hoàn thành 2–4 ngày sau khi đặt, sàn trừ ba loại phí, chuyển
    theo phiên thứ Hai và thứ Năm cho các đơn hoàn thành trước ngày phiên."""
    lines: list[Line] = []
    for order in orders:
        if order.channel != "Sàn" or order.status == "Đã hủy":
            continue
        done = order.created + timedelta(days=rng.randrange(2, 5), hours=rng.randrange(0, 9))
        if done.date() > date(2026, 12, 17):
            continue  # chưa tới phiên chuyển tiền trong kỳ: đơn còn chờ tiền về
        fixed, service, payment = (round(order.amount * rate) for rate in (0.04, 0.03, 0.02))
        lines.append(
            Line(
                {
                    "code": order.code,
                    "done": done,
                    "revenue": order.amount,
                    "fixed": fixed,
                    "service": service,
                    "payment": payment,
                },
                done.date(),
                [(order, "PAYMENT")],
            )
        )
        if rng.random() < 0.05:
            order.status = "Hoàn tiền một phần"
            refund = -(rng.randrange(1, 4) * order.amount // 10 // 1000 * 1000)
            lines.append(
                Line(
                    {
                        "code": order.code,
                        "done": done + timedelta(hours=6),
                        "revenue": refund,
                        "fixed": 0,
                        "service": 0,
                        "payment": 0,
                    },
                    done.date(),
                    [(order, "REFUND")],
                )
            )
    for line in lines:
        session = line.day + timedelta(days=1)
        while session.weekday() not in (0, 3):  # phiên chuyển tiền thứ Hai, thứ Năm
            session += timedelta(days=1)
        line.values["session"] = f"PS{session:%y%m%d}"
        values = line.values
        values["payout"] = (
            values["revenue"] - values["fixed"] - values["service"] - values["payment"]
        )
    lines.sort(key=lambda line: line.values["done"])
    return lines


def bank_line(day: date, text: str, credit: int = 0, debit: int = 0) -> Line:
    return Line({"text": text, "credit": credit, "debit": debit}, day)


def build_bank(
    rng: random.Random, orders: list[Order], wallet: list[Line], market: list[Line]
) -> list[Line]:
    lines: list[Line] = []
    # Ví quyết toán mỗi ngày giao dịch, tiền về ngày làm việc kế tiếp.
    batches: dict[str, list[Line]] = {}
    for line in wallet:
        batches.setdefault(str(line.values["batch"]), []).append(line)
    for batch, members in sorted(batches.items()):
        total = sum(int(line.values["net"]) for line in members)
        arrive = next_business_day(members[0].day)
        settled = bank_line(arrive, f"VIPAY QUYET TOAN {batch} SL {len(members)}", credit=total)
        settled.links = [(line, "SETTLEMENT") for line in members]
        lines.append(settled)
    # Sàn chuyển mỗi phiên một khoản, về ngày làm việc kế tiếp sau phiên.
    sessions: dict[str, list[Line]] = {}
    for line in market:
        sessions.setdefault(str(line.values["session"]), []).append(line)
    for session, members in sorted(sessions.items()):
        total = sum(int(line.values["payout"]) for line in members)
        when = datetime.strptime(session[2:], "%y%m%d").date()
        payout = bank_line(next_business_day(when), f"TMDT CHUYEN TIEN PHIEN {session}", total)
        payout.links = [(line, "SETTLEMENT") for line in members]
        lines.append(payout)
    # Khách chuyển khoản trực tiếp cho đơn website.
    transfers = [o for o in orders if o.method == "Chuyển khoản" and o.status != "Đã hủy"]
    skip: set[str] = set()
    for index, order in enumerate(transfers):
        if order.code in skip:
            continue
        name = plain_upper(order.buyer)
        day = order.created.date() + timedelta(days=rng.choice([0, 0, 0, 1]))
        code = order.code
        roll = rng.random()
        if roll < 0.40:
            line = bank_line(day, f"CK {code} {name}", order.amount)
            line.links = [(order, "PAYMENT")]
            lines.append(line)
        elif roll < 0.55:
            digits = "".join(rng.choice("0123456789") for _ in range(9))
            glued = code.replace("-", "").lower()  # mã viết thường, dính liền
            text = f"MBVCB.{digits}.{name} chuyen tien.CT tu 0{digits} {glued}"
            line = bank_line(day, text, order.amount)
            line.links = [(order, "PAYMENT")]
            lines.append(line)
        elif roll < 0.70:
            line = bank_line(day, f"{name} chuyen khoan", order.amount)
            line.links = [(order, "PAYMENT")]
            lines.append(line)
        elif roll < 0.78:
            short = rng.randrange(1, 6) * 10_000
            first = bank_line(day, f"{code} {name} TT", order.amount - short)
            second = bank_line(day + timedelta(days=1), f"{code} CK BO SUNG", short)
            first.links = [(order, "PAYMENT")]
            second.links = [(order, "PAYMENT")]
            lines += [first, second]
        elif roll < 0.84:
            line = bank_line(day, f"CK {code} {name}", order.amount + 20_000)
            line.links = [(order, "PAYMENT")]
            lines.append(line)
        elif roll < 0.90 and index + 1 < len(transfers):
            # Một khách đặt hai đơn liền nhau rồi chuyển một lần cho cả hai.
            partner = transfers[index + 1]
            partner.buyer, partner.phone = order.buyer, order.phone
            skip.add(partner.code)
            line = bank_line(
                partner.created.date(),
                f"{code} {partner.code} {name}",
                order.amount + partner.amount,
            )
            line.links = [(order, "PAYMENT"), (partner, "PAYMENT")]
            lines.append(line)
        elif roll < 0.95 and order.created.day <= 10:
            continue  # khách chưa chuyển tiền dù đơn đã giao: thiếu tiền thật
        else:
            line = bank_line(day, f"CK {code} {name}", order.amount)
            line.links = [(order, "PAYMENT")]
            lines.append(line)
    # Ba đơn bị hủy sau khi khách đã chuyển tiền: có tiền vào rồi hoàn lại.
    cancelled = [o for o in orders if o.method == "Chuyển khoản" and o.status == "Đã hủy"][:3]
    for order in cancelled:
        paid = bank_line(
            order.created.date(), f"CK {order.code} {plain_upper(order.buyer)}", order.amount
        )
        back = bank_line(
            order.created.date() + timedelta(days=2),
            f"HOAN TIEN DON {order.code}",
            debit=order.amount,
        )
        paid.links = [(order, "PAYMENT")]
        back.links = [(order, "REFUND")]
        lines += [paid, back]
    # Dòng không liên quan bán hàng.
    lines += [
        bank_line(date(2026, 12, 5), "TRA LUONG THANG 11/2026", debit=48_500_000),
        bank_line(date(2026, 12, 19), "TRA LUONG BO SUNG T11", debit=6_200_000),
        bank_line(date(2026, 12, 1), "PHI QUAN LY TAI KHOAN T11/2026", debit=11_000),
        bank_line(date(2026, 12, 10), "PHI SMS BANKING", debit=8_800),
        bank_line(date(2026, 12, 21), "TRA LAI TIEN GUI KHONG KY HAN", credit=12_340),
        bank_line(date(2026, 12, 8), "NGUYEN THI HOA chuyen tien", credit=350_000),
        bank_line(date(2026, 12, 15), "CTY TNHH VAN TAI NHANH HOAN COC", credit=2_000_000),
        bank_line(date(2026, 12, 12), "CHUYEN TIEN VE TAI KHOAN CA NHAN", debit=15_000_000),
    ]
    lines = [line for line in lines if line.day <= BANK_LAST_DAY]
    lines.sort(key=lambda line: (line.day, str(line.values["text"])))
    return lines


# ---------------------------------------------------------------- ghi tệp


def workbook(name: str) -> xlsxwriter.Workbook:
    """Sổ Excel ghi ngày tạo cố định để sinh lại ra tệp giống hệt từng byte."""
    book = xlsxwriter.Workbook(OUT / name)
    book.set_properties({"created": datetime(2026, 12, 3)})
    return book


def write_orders(orders: list[Order]) -> None:
    book = workbook(ORDERS_FILE)
    sheet = book.add_worksheet("Đơn hàng")
    bold = book.add_format({"bold": True})
    money = book.add_format({"num_format": "#,##0"})
    headers = [
        "STT",
        "Số chứng từ",
        "Thời điểm đặt",
        "Khách hàng",
        "Điện thoại",
        "Kênh bán",
        "Hình thức TT",
        "Tổng thanh toán",
        "Trạng thái",
    ]
    sheet.merge_range(0, 0, 0, len(headers) - 1, "BÁO CÁO ĐƠN HÀNG", bold)
    sheet.write(1, 0, "Từ 01/12/2026 đến 16/12/2026 - Xuất lúc 17/12/2026 08:15")
    sheet.write_row(3, 0, headers, bold)  # dòng 4; dòng 3 để trống
    for number, order in enumerate(orders, start=1):
        excel_row = 3 + number  # vị trí tính từ 0
        order.row = excel_row + 1
        sheet.write_number(excel_row, 0, number)
        sheet.write_row(excel_row, 1, [order.code, us_time(order.created), order.buyer])
        sheet.write_string(excel_row, 4, order.phone)
        sheet.write_row(excel_row, 5, [order.channel, order.method])
        sheet.write_number(excel_row, 7, order.amount, money)
        sheet.write(excel_row, 8, order.status)
    total_row = 4 + len(orders)
    sheet.write(total_row, 6, "Tổng cộng", bold)
    sheet.write_number(total_row, 7, sum(order.amount for order in orders), money)
    book.close()


def write_wallet(lines: list[Line]) -> None:
    rows = [
        [
            "Mã giao dịch",
            "Mã đơn hàng",
            "Thời gian thanh toán",
            "Số tiền",
            "Phí giao dịch",
            "Tiền thực nhận",
            "Mã quyết toán",
            "Loại GD",
        ]
    ]
    for number, line in enumerate(lines, start=2):
        line.row = number
        values = line.values
        rows.append(
            [
                str(values["id"]),
                str(values["reference"]),
                f"{values['time']:%d/%m/%Y %H:%M:%S}",
                money_vn(int(values["amount"])),
                money_vn(int(values["fee"])),
                money_vn(int(values["net"])),
                str(values["batch"]),
                str(values["kind"]),
            ]
        )
    text = "\r\n".join(";".join(row) for row in rows) + "\r\n"
    (OUT / WALLET_FILE).write_bytes(windows_1258(text))


def write_market(lines: list[Line]) -> None:
    book = workbook(MARKET_FILE)
    bold = book.add_format({"bold": True})
    summary = book.add_worksheet("Tổng quan")
    summary.write_row(0, 0, ["Chỉ tiêu", "Giá trị"], bold)
    payouts = [int(line.values["payout"]) for line in lines]
    for row, item in enumerate(
        [("Số đơn", len(lines)), ("Tổng tiền thanh toán", sum(payouts)), ("Kỳ", "12/2026")], start=1
    ):
        summary.write_row(row, 0, item)
    sheet = book.add_worksheet(MARKET_SHEET)
    sheet.write(0, 0, "Báo cáo thanh toán cho người bán", bold)
    sheet.write(1, 0, "Kỳ: 01/12/2026 - 17/12/2026")
    headers = [
        "Mã đơn hàng",
        "Ngày hoàn thành",
        "Doanh thu sản phẩm",
        "Phí cố định",
        "Phí dịch vụ",
        "Phí thanh toán",
        "Tổng tiền được thanh toán",
        "Mã phiên thanh toán",
    ]
    sheet.write_row(2, 0, headers, bold)
    for number, line in enumerate(lines, start=3):
        line.row = number + 1
        values = line.values
        sheet.write_row(number, 0, [str(values["code"]), f"{values['done']:%Y-%m-%d %H:%M:%S}"])
        sheet.write_row(
            number,
            2,
            [int(values[name]) for name in ("revenue", "fixed", "service", "payment", "payout")],
        )
        sheet.write(number, 7, str(values["session"]))
    book.close()


def write_bank(lines: list[Line]) -> None:
    book = workbook(BANK_FILE)
    sheet = book.add_worksheet("Sao kê")
    bold = book.add_format({"bold": True})
    sheet.write(0, 0, "NGÂN HÀNG TMCP MẪU - SAO KÊ TÀI KHOẢN", bold)
    sheet.write(1, 0, "Số tài khoản: 0123456789 - Chủ tài khoản: HỘ KINH DOANH MẪU")
    sheet.write(2, 0, "Từ ngày 01/12/2026 đến ngày 21/12/2026")
    # Tiêu đề hai tầng như sao kê thật: "Phát sinh" gộp trên hai cột "Nợ", "Có".
    for column, title in enumerate(["Ngày GD", "Số bút toán", "Diễn giải"]):
        sheet.merge_range(4, column, 5, column, title, bold)
    sheet.merge_range(4, 3, 4, 4, "Phát sinh", bold)
    sheet.write_row(5, 3, ["Nợ", "Có"], bold)
    sheet.merge_range(4, 5, 5, 5, "Số dư", bold)
    balance = 182_450_000
    sheet.write_row(6, 2, ["Số dư đầu kỳ", "", "", f"{balance:,}"])
    for number, line in enumerate(lines, start=7):
        line.row = number + 1
        credit, debit = int(line.values["credit"]), int(line.values["debit"])
        balance += credit - debit
        sheet.write_row(
            number,
            0,
            [
                f"{line.day:%d/%m/%Y}",
                f"FT26{number:07d}",
                str(line.values["text"]),
                f"{debit:,}" if debit else "",
                f"{credit:,}" if credit else "",
                f"{balance:,}",
            ],
        )
    end = 7 + len(lines)
    debits = sum(int(line.values["debit"]) for line in lines)
    credits = sum(int(line.values["credit"]) for line in lines)
    sheet.write_row(end, 2, ["Cộng phát sinh", f"{debits:,}", f"{credits:,}"])
    sheet.write_row(end + 1, 2, ["Số dư cuối kỳ", "", "", f"{balance:,}"])
    book.close()


def file_of(item: "Order | Line", market: list[Line], wallet: list[Line]) -> str:
    if isinstance(item, Order):
        return ORDERS_FILE
    if any(item is line for line in wallet):
        return WALLET_FILE
    if any(item is line for line in market):
        return f"{MARKET_FILE}#{MARKET_SHEET}"
    return BANK_FILE


def write_answers(wallet: list[Line], market: list[Line], bank: list[Line]) -> int:
    rows: list[tuple[str, int, str, int, str]] = []
    for line in [*wallet, *market, *bank]:
        mine = file_of(line, market, wallet)
        for other, relation in line.links:
            rows.append((file_of(other, market, wallet), other.row, mine, line.row, relation))
    rows.sort()
    with (OUT / "dap-an.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["left_file", "left_row", "right_file", "right_row", "relation"])
        writer.writerows(rows)
    return len(rows)


def main() -> None:
    # --seed, --out: sinh biến thể chưa thấy để đo độ phủ (mặc định ra đúng bộ đã commit).
    global OUT
    parser = argparse.ArgumentParser(description="Sinh bộ kiểm thử thực tế có đáp án")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--out", type=Path, default=OUT)
    options = parser.parse_args()
    OUT = options.out
    OUT.mkdir(parents=True, exist_ok=True)
    rng = random.Random(options.seed)
    orders = build_orders(rng)
    wallet = build_wallet(rng, orders)
    market = build_market(rng, orders)
    bank = build_bank(rng, orders, wallet, market)
    write_orders(orders)  # ghi đơn trước để có số dòng cho đáp án
    write_wallet(wallet)
    write_market(market)
    write_bank(bank)
    links = write_answers(wallet, market, bank)
    print(
        f"{len(orders)} đơn, {len(wallet)} giao dịch ví, {len(market)} dòng sàn, "
        f"{len(bank)} dòng sao kê, {links} liên kết → {OUT}"
    )


if __name__ == "__main__":
    main()
