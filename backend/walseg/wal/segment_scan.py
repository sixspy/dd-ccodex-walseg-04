"""段文件顺序扫页。

切口 04（同序双页脚）定序面：单页解码只负责单页合法性（魔数、CRC、TLV），
同序冲突必须在段级裁定——两枚页脚各自 CRC 合法、但声明同一 LSN 序号时，
仅首脚保留为合规页，第二脚判 DUAL_FOOTER 拒收且不产生草稿。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from walseg.wal.constants import ERR_DUAL_FOOTER, PAGE_SIZE
from walseg.wal.page_codec import PageCodecError, WalPage, decode_page, summarize_records


@dataclass(slots=True)
class PageScanRow:
    index: int
    offset: int
    ok: bool
    code: str | None
    page: WalPage | None
    duplicate: bool = False


def scan_segment_bytes(data: bytes, strict_crc: bool = True) -> list[PageScanRow]:
    rows: list[PageScanRow] = []
    if not data:
        return rows
    if len(data) % PAGE_SIZE != 0:
        extra = len(data) % PAGE_SIZE
        data = data[: len(data) - extra]
    seen_lsn: set[int] = set()
    for index, offset in enumerate(range(0, len(data), PAGE_SIZE)):
        chunk = data[offset : offset + PAGE_SIZE]
        try:
            page = decode_page(chunk, strict_crc=strict_crc)
        except PageCodecError as exc:
            rows.append(
                PageScanRow(index=index, offset=offset, ok=False, code=exc.code, page=None)
            )
            continue
        # 甲路径：同序双页脚只采纳首脚，第二脚当场硬拒、不留草稿。
        # 仅对解码成功的页按 LSN 定序，坏页不占用序号，避免畸形页干扰裁定。
        if page.header.lsn in seen_lsn:
            rows.append(
                PageScanRow(
                    index=index,
                    offset=offset,
                    ok=False,
                    code=ERR_DUAL_FOOTER,
                    page=None,
                    duplicate=True,
                )
            )
            continue
        seen_lsn.add(page.header.lsn)
        rows.append(PageScanRow(index=index, offset=offset, ok=True, code=None, page=page))
    return rows


def scan_segment_file(path: Path, strict_crc: bool = True) -> list[PageScanRow]:
    return scan_segment_bytes(path.read_bytes(), strict_crc=strict_crc)


def scan_to_api(rows: list[PageScanRow]) -> list[dict]:
    payload: list[dict] = []
    for row in rows:
        if row.ok and row.page is not None:
            header = row.page.header
            payload.append(
                {
                    "index": row.index,
                    "offset": row.offset,
                    "ok": True,
                    "page_type": header.page_type,
                    "epoch": header.epoch,
                    "lsn": header.lsn,
                    "flags": header.flags,
                    "crc_ok": row.page.crc_ok,
                    "duplicate": False,
                    "records": summarize_records(row.page.records),
                }
            )
        else:
            payload.append(
                {
                    "index": row.index,
                    "offset": row.offset,
                    "ok": False,
                    "error_code": row.code,
                    "duplicate": bool(row.duplicate),
                }
            )
    return payload
