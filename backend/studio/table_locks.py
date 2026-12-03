"""Khóa theo bảng dữ liệu cho các tác vụ nền.

Các tác vụ nền (gợi ý ánh xạ, dựng bộ sạch) chạy trong luồng của backend. Nếu hai tác vụ
trên cùng một bảng chạy chồng nhau, tác vụ đọc dữ liệu cũ có thể ghi sau và thắng. Khóa này
bắt các tác vụ cùng bảng chạy lần lượt. Đủ cho demo vì backend chạy một tiến trình
(docs/DECISIONS.md: tác vụ nền chạy trong backend, chưa tách Worker); khi tách nhiều tiến
trình thì thay bằng khóa của PostgreSQL.
"""

import threading
import uuid
from collections import defaultdict

_registry_guard = threading.Lock()
_locks: defaultdict[uuid.UUID, threading.Lock] = defaultdict(threading.Lock)


def table_lock(table_id: uuid.UUID) -> threading.Lock:
    with _registry_guard:
        return _locks[table_id]


# Trạng thái "đang dựng lại" của bộ sạch được ghi bởi hai bên: API (người dùng vừa thao tác,
# yêu cầu dựng lại) và tác vụ dựng đang chạy (dựng xong thì báo READY). Nếu một yêu cầu mới đến
# trong lúc tác vụ cũ đang dựng, tác vụ cũ không được báo READY: giao diện sẽ thôi chờ trong khi
# phiên bản có thao tác mới chưa được dựng. Bộ đếm dưới đây cho tác vụ biết có yêu cầu mới không;
# khóa _status_guard bắt "ghi trạng thái + đếm" của hai bên không xen vào nhau.
_status_guard = threading.Lock()
_rebuild_requests: defaultdict[uuid.UUID, int] = defaultdict(int)


def status_guard() -> threading.Lock:
    """Khóa ngắn bao quanh mọi lần ghi trạng thái bộ sạch có xét yêu cầu dựng lại."""
    return _status_guard


def count_rebuild_request(table_id: uuid.UUID) -> None:
    """Ghi nhận một yêu cầu dựng lại (người gọi đang giữ status_guard)."""
    _rebuild_requests[table_id] += 1


def rebuild_requests(table_id: uuid.UUID) -> int:
    """Số yêu cầu dựng lại đã ghi nhận cho bảng (chỉ để so trước/sau một lần dựng)."""
    return _rebuild_requests[table_id]
