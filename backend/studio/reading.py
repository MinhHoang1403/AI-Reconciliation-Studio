"""Đọc tệp CSV/XLSX thành các bảng dữ liệu dạng chữ.

Nguyên tắc:
- Mọi ô được đọc ở dạng chữ để không làm mất số 0 đầu mã (`00123`) hay số điện thoại.
  Việc hiểu một ô là tiền hay ngày thuộc bước chuẩn hóa sau này.
- Mỗi dòng dữ liệu mang `row_ref`: số dòng trong tệp gốc (tính từ 1), để mọi kết quả
  về sau truy ngược được về đúng dòng gốc.
"""

import codecs
import csv
import io
import unicodedata
import zipfile
from dataclasses import dataclass

import fastexcel
import polars as pl

from studio.config import settings

# Tên cột kỹ thuật chứa số dòng gốc trong tệp Parquet.
ROW_REF = "__row_ref"
# Số dòng đầu tiên dùng để tìm dòng tiêu đề.
HEADER_SCAN_ROWS = 50


class ReadError(Exception):
    """Lỗi đọc tệp, kèm thông điệp tiếng Việt để hiện cho người dùng."""


@dataclass
class RawSheet:
    """Toàn bộ ô của một sheet (hoặc của tệp CSV) trước khi tách dòng tiêu đề.

    Cột `frame` đặt tên tạm; dòng thứ i của frame là dòng `first_row + i` trong tệp gốc.
    """

    name: str | None
    frame: pl.DataFrame
    first_row: int = 1


@dataclass
class ReadTable:
    """Bảng đã tách tiêu đề: tên cột thật và các dòng dữ liệu kèm số dòng gốc."""

    header_row: int | None
    column_names: list[str]
    frame: pl.DataFrame  # cột ROW_REF + các cột dữ liệu (đều là chữ)


# ---------------------------------------------------------------- đọc tệp


# Bảng mã được nhận cho CSV, thử theo thứ tự. Excel trên Windows tiếng Việt lưu "CSV (Comma
# delimited)" theo bảng mã ANSI của hệ thống, tức Windows-1258 (code page 1258), không phải
# UTF-8; lưu "Unicode Text" thì ra UTF-16 có BOM. Windows-1258 ghi dấu tiếng Việt bằng ký tự
# tổ hợp rời (chữ + dấu), nên phải gộp về dạng dựng sẵn NFC để "Bình" đọc từ tệp này giống hệt
# "Bình" gõ bình thường (so khớp tên, mã, tên cột).
# Ký tự điều khiển được phép trong CSV: tab, xuống dòng.
ALLOWED_CONTROLS = frozenset(("\t", "\r", "\n"))


def decode_text(content: bytes) -> tuple[str, str]:
    """Giải mã nội dung CSV, trả về (chữ, nhãn bảng mã). Không đọc được thì báo lỗi rõ ràng.

    Thứ tự: BOM UTF-16 → UTF-8 (có hoặc không BOM) → Windows-1258. Windows-1258 nhận gần như
    mọi byte nên đứng cuối; tệp có byte không thuộc bảng mã này (0x81, 0x8A…) hoặc giải ra ký
    tự điều khiển lạ (dấu hiệu tệp nhị phân) thì bị từ chối thay vì đọc ra chữ rác."""
    if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return content.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    try:
        return content.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        pass
    try:
        text = unicodedata.normalize("NFC", content.decode("cp1258"))
    except UnicodeDecodeError:
        text = ""
    if text and not any(ord(char) < 32 and char not in ALLOWED_CONTROLS for char in text):
        return text, "cp1258"
    raise ReadError(
        "Không đọc được bảng mã của tệp CSV (hệ thống nhận UTF-8, UTF-16 và Windows-1258). "
        "Hãy mở tệp bằng Excel, chọn Lưu thành 'CSV UTF-8' rồi tải lên lại."
    )


def detect_delimiter(text: str) -> str:
    """Đoán dấu phân cách cột từ phần đầu tệp; không chắc chắn thì dùng dấu phẩy."""
    sample = text[: 64 * 1024]
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def read_csv(content: bytes) -> RawSheet:
    text, _ = decode_text(content)
    if not text.strip():
        raise ReadError("Tệp CSV trống.")
    frame = pl.read_csv(
        io.BytesIO(text.encode("utf-8")),
        has_header=False,
        separator=detect_delimiter(text),
        infer_schema=False,  # mọi cột giữ dạng chữ
        truncate_ragged_lines=True,
        raise_if_empty=False,
    )
    return RawSheet(name=None, frame=frame)


# Tệp .xlsx là tệp ZIP: tổng dung lượng sau khi giải nén tối đa bằng ngần này lần giới hạn tải
# lên. Đo: tệp Excel thật 100.000 dòng, 12 cột nặng 6,6 MB, giải nén 52 MB (gấp khoảng 8 lần),
# nên tệp thật 50 MB vẫn dưới mức này; tệp nén "bom" (gấp hàng trăm lần) bị từ chối trước khi
# đọc vào bộ nhớ (OWASP File Upload Cheat Sheet: giới hạn dung lượng sau giải nén).
MAX_XLSX_EXPANSION = 10


def _check_unpacked_size(content: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            unpacked = sum(entry.file_size for entry in archive.infolist())
    except zipfile.BadZipFile as error:
        raise ReadError("Tệp không phải Excel .xlsx hợp lệ.") from error
    limit = MAX_XLSX_EXPANSION * settings.max_upload_bytes
    if unpacked > limit:

        def megabytes(size: int) -> str:
            return f"{size // (1024 * 1024):,}".replace(",", ".")  # 1.024 MB kiểu Việt Nam

        raise ReadError(
            f"Tệp Excel quá lớn khi giải nén ({megabytes(unpacked)} MB, giới hạn "
            f"{megabytes(limit)} MB). Hãy tách tệp hoặc lưu thành CSV."
        )


def read_xlsx(content: bytes) -> list[RawSheet]:
    """Đọc mọi sheet đang hiển thị; sheet ẩn thường là bảng tra cứu nội bộ nên bỏ qua."""
    if not content.startswith(b"PK"):
        raise ReadError("Tệp không phải Excel .xlsx hợp lệ.")
    _check_unpacked_size(content)
    try:
        reader = fastexcel.read_excel(content)
        sheets: list[RawSheet] = []
        for name in reader.sheet_names:
            # header_row=None, skip_rows=0: lấy đủ mọi dòng từ dòng 1, kể cả dòng trống ở đầu,
            # để số dòng trong frame trùng với số dòng Excel.
            sheet = reader.load_sheet(name, header_row=None, skip_rows=0, dtypes="string")
            if sheet.visible != "visible":
                continue
            sheets.append(RawSheet(name=name, frame=sheet.to_polars()))
    except ReadError:
        raise
    except Exception as error:
        raise ReadError("Không đọc được tệp Excel. Tệp có thể bị hỏng hoặc có mật khẩu.") from error
    return sheets


# ---------------------------------------------------------------- tìm dòng tiêu đề


def _cell_texts(row: tuple[object, ...]) -> list[str]:
    return [str(value).strip() for value in row if value is not None and str(value).strip()]


def _looks_like_label(value: str) -> bool:
    """Ô tiêu đề thường là chữ; ô toàn số, ngày hay tiền thì không phải tên cột."""
    stripped = value.replace(".", "").replace(",", "").replace("/", "").replace("-", "")
    stripped = stripped.replace(":", "").replace(" ", "")
    return not stripped.isdigit()


def detect_header_row(frame: pl.DataFrame) -> int | None:
    """Đoán vị trí (tính từ 0) của dòng tiêu đề trong phần đầu sheet.

    Quy tắc kinh nghiệm: dòng tiêu đề là dòng đầu tiên có ít nhất một nửa số cột
    của bảng có giá trị, gần như toàn bộ là chữ (không phải số), và bên dưới nó có dữ liệu
    (cho phép vài dòng trống xen giữa, như tệp Excel hay để một dòng trống dưới tiêu đề).
    Dòng tiêu đề báo cáo phía trên (chỉ một ô) bị bỏ qua. Người dùng có thể chỉnh lại.
    """
    rows = list(frame.head(HEADER_SCAN_ROWS).iter_rows())
    filled = [_cell_texts(row) for row in rows]
    widest = max((len(cells) for cells in filled), default=0)
    if widest < 2:
        return None
    needed = max(2, -(-widest // 2))  # làm tròn lên một nửa
    for index, cells in enumerate(filled[:-1]):
        if len(cells) < needed:
            continue
        label_share = sum(_looks_like_label(cell) for cell in cells) / len(cells)
        if label_share >= 0.8 and any(filled[index + 1 :]):
            return index
    return None


# ---------------------------------------------------------------- tách bảng


def _unique_names(raw_names: list[str | None]) -> list[str]:
    """Tên cột rỗng thành 'Cột N'; tên trùng thêm hậu tố ' (2)', ' (3)'…"""
    names: list[str] = []
    seen: dict[str, int] = {}
    for position, raw in enumerate(raw_names, start=1):
        base = (raw or "").strip() or f"Cột {position}"
        count = seen.get(base, 0) + 1
        seen[base] = count
        names.append(base if count == 1 else f"{base} ({count})")
    return names


# Số dòng dữ liệu xem thử để biết cột dưới tiêu đề tầng hai chứa số hay chữ.
SUB_HEADER_SAMPLE_ROWS = 20


def _sub_header(
    header_values: list[str | None], frame: pl.DataFrame, header_index: int
) -> list[str | None] | None:
    """Tên cột ghép khi tiêu đề có hai tầng, hoặc None nếu dòng dưới là dữ liệu.

    Sao kê ngân hàng hay gộp ô "Phát sinh" phía trên hai ô "Nợ", "Có" ở dòng dưới. Sau khi đọc,
    ô gộp chỉ còn giá trị ở ô đầu, nên dòng dưới được coi là tầng thứ hai khi: mọi ô có giá trị
    đều là chữ, có ít ô hơn dòng tiêu đề (không phải một dòng dữ liệu đầy đủ), ít nhất một ô
    nằm dưới ô tiêu đề trống (phần còn lại của ô gộp), và cột dưới mỗi ô đó chứa số, ngày hay
    tiền. Điều kiện cuối giữ lại dòng dữ liệu đầu chỉ điền vài ô chữ (tên khách, ghi chú) dưới
    một cột không có tên. Tên cột ghép theo cách pandas đọc tiêu đề nhiều tầng: tầng trên (kéo
    sang phải qua các ô trống) rồi tầng dưới, "Phát sinh Nợ".
    """
    below = frame.row(header_index + 1)
    labels = [None if value is None else str(value).strip() or None for value in below]
    filled = [label for label in labels if label is not None]
    header_count = sum(1 for value in header_values if value not in (None, ""))
    if len(filled) < 2 or len(filled) >= header_count:
        return None
    if not all(_looks_like_label(label) for label in filled):
        return None
    if not any(
        label is not None and header_values[position] in (None, "")
        for position, label in enumerate(labels)
    ):
        return None
    # Cột dưới ô tầng hai: có giá trị thì phần lớn phải là số, ngày, tiền (cột "Nợ" có thể trống
    # ở mọi dòng xem thử); ít nhất một cột như vậy phải có giá trị.
    sample = frame.slice(header_index + 2, SUB_HEADER_SAMPLE_ROWS)
    numeric_columns = 0
    for position, label in enumerate(labels):
        if label is None:
            continue
        values = [
            text for value in sample[sample.columns[position]].to_list()
            if value is not None and (text := str(value).strip())
        ]
        if sum(_looks_like_label(text) for text in values) > len(values) * 0.2:
            return None
        numeric_columns += bool(values)
    if numeric_columns == 0:
        return None
    names: list[str | None] = []
    parent: str | None = None
    for value, label in zip(header_values, labels, strict=True):
        if value not in (None, ""):
            parent = str(value).strip()
        if label is None:
            names.append(value)
        else:
            names.append(f"{parent} {label}" if parent else label)
    return names


def build_table(raw: RawSheet, header_index: int | None) -> ReadTable:
    """Tách dòng tiêu đề và trả về các dòng dữ liệu kèm số dòng gốc.

    `header_index` tính từ 0 trong frame; None nghĩa là sheet không có dòng tiêu đề.
    """
    frame = raw.frame
    if frame.height == 0 or frame.width == 0:
        return ReadTable(header_row=None, column_names=[], frame=pl.DataFrame({ROW_REF: []}))

    data_start = 0 if header_index is None else header_index + 1
    header_values: list[str | None] = (
        [None] * frame.width
        if header_index is None
        else [None if value is None else str(value) for value in frame.row(header_index)]
    )
    if header_index is not None and header_index + 1 < frame.height:
        merged = _sub_header(header_values, frame, header_index)
        if merged is not None:
            header_values = merged
            data_start += 1
    data = frame.slice(data_start)

    # Bỏ cột không có tên và hoàn toàn trống (thường là cột thừa ở mép bảng).
    keep = [
        position
        for position, column in enumerate(data.columns)
        if header_values[position] not in (None, "") or data[column].drop_nulls().len() > 0
    ]
    names = _unique_names([header_values[position] for position in keep])
    data = data.select(
        [pl.col(data.columns[p]).alias(name) for p, name in zip(keep, names, strict=True)]
    )

    # Gắn số dòng gốc, rồi bỏ các dòng trống ở cuối bảng (không bỏ dòng trống ở giữa).
    data = data.with_row_index(ROW_REF, offset=raw.first_row + data_start)
    data = data.with_columns(pl.col(ROW_REF).cast(pl.Int64))
    non_empty = data.select(
        pl.any_horizontal([pl.col(name).str.strip_chars().str.len_chars() > 0 for name in names])
        if names
        else pl.lit(False)
    ).to_series()
    last = max((index for index, flag in enumerate(non_empty) if flag), default=-1)
    data = data.head(last + 1)

    header_row = None if header_index is None else raw.first_row + header_index
    return ReadTable(header_row=header_row, column_names=names, frame=data)


def header_index_from_row(raw: RawSheet, header_row: int) -> int:
    """Đổi số dòng tiêu đề người dùng chọn (tính từ 1) thành vị trí trong frame."""
    index = header_row - raw.first_row
    if not 0 <= index < raw.frame.height:
        raise ReadError(f"Dòng tiêu đề {header_row} nằm ngoài phạm vi của bảng.")
    return index
