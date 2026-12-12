"""投喂作业：扫页、记账、隔离。

切口 04（同序双页脚）甲路径落地：
- 段内同序：segment_scan 已在定序面把第二脚判 DUAL_FOOTER，流水线只隔离不推进；
- 跨作业/并发争用：formal_footer_ledger 唯一约束 + 卷级锁保证同序零增第二笔；
- 日志轨：合规前进只写一条 ingest，冲突脚只写 dual_footer_reject 审计动作。
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
from dataclasses import dataclass

from walseg.store.repos import (
    FormalFooterConflict,
    FormalFooterRepo,
    IngestRepo,
    JournalRepo,
    QuarantineRepo,
    SegmentRepo,
    VolumeRepo,
)
from walseg.store.sqlite_store import SqliteStore
from walseg.wal.constants import ERR_DUAL_FOOTER, JOURNAL_DUAL_FOOTER_REJECT
from walseg.wal.page_codec import summarize_records
from walseg.wal.segment_scan import scan_segment_bytes


@dataclass(slots=True)
class IngestOutcome:
    job_key: str
    good_pages: int
    bad_pages: int
    state: str
    dual_footer_rejects: int = 0


class IngestPipeline:
    # 卷级互斥：同一卷的投喂串行裁定，避免争用窗口内两路并发各自看到“首脚空缺”。
    _volume_locks: dict[str, threading.Lock] = {}
    _locks_guard = threading.Lock()

    def __init__(self, store: SqliteStore) -> None:
        self.store = store
        self.jobs = IngestRepo(store)
        self.volumes = VolumeRepo(store)
        self.segments = SegmentRepo(store)
        self.journal = JournalRepo(store)
        self.quarantine = QuarantineRepo(store)
        self.formal_footers = FormalFooterRepo(store)

    @classmethod
    def _lock_for(cls, vol_key: str) -> threading.Lock:
        with cls._locks_guard:
            lock = cls._volume_locks.get(vol_key)
            if lock is None:
                lock = threading.Lock()
                cls._volume_locks[vol_key] = lock
            return lock

    def run(
        self,
        operator_id: int,
        vol_key: str,
        source_name: str,
        raw: bytes,
        strict_crc: bool = True,
    ) -> IngestOutcome:
        volume = self.volumes.by_key(vol_key)
        if volume is None:
            raise ValueError("段卷不存在")
        volume_id = int(volume["id"])
        with self._lock_for(vol_key):
            return self._run_locked(operator_id, volume_id, source_name, raw, strict_crc)

    def _run_locked(
        self,
        operator_id: int,
        volume_id: int,
        source_name: str,
        raw: bytes,
        strict_crc: bool,
    ) -> IngestOutcome:
        job_key = f"ing-{secrets.token_hex(6)}"
        rows = scan_segment_bytes(raw, strict_crc=strict_crc)
        # 定序面拒收的第二脚拿不到 WalPage，但其 LSN/epoch 在解码阶段已确定，
        # 先按页槽索引留存，供隔离与审计日志准确落账。
        footer_hints = self._footer_hints(raw, strict_crc)
        good = 0
        bad = 0
        dual_rejects = 0
        max_epoch = 0
        max_lsn = 0
        with self.store.transaction() as conn:
            job_id = self.jobs.create_job_conn(conn, job_key, operator_id, volume_id, source_name)
            for row in rows:
                if row.ok and row.page is not None:
                    header = row.page.header
                    seg_no = header.epoch or 1
                    # 计数面兜底：段内/跨作业/并发同序页脚，第二笔在此被唯一约束硬拒。
                    try:
                        self.formal_footers.register(
                            conn, volume_id, seg_no, header.lsn, job_key, row.index
                        )
                    except FormalFooterConflict:
                        self._reject_dual_footer(
                            conn,
                            volume_id,
                            job_id,
                            row,
                            raw,
                            header.lsn,
                            seg_no,
                            source_name,
                            suffix="ledger",
                        )
                        bad += 1
                        dual_rejects += 1
                        continue
                    good += 1
                    max_epoch = max(max_epoch, header.epoch)
                    max_lsn = max(max_lsn, header.lsn)
                    preview = summarize_records(row.page.records)
                    self.jobs.add_page_row_conn(
                        conn, job_id, row.index, header.lsn, "accept", None, preview
                    )
                else:
                    bad += 1
                    code = row.code or "UNKNOWN"
                    hint_lsn, hint_seg = footer_hints.get(row.index, (None, 1))
                    self.jobs.add_page_row_conn(
                        conn, job_id, row.index, hint_lsn, "reject", code, []
                    )
                    chunk = (
                        raw[row.offset : row.offset + 512]
                        if row.offset + 512 <= len(raw)
                        else b""
                    )
                    self.quarantine.add_conn(conn, volume_id, row.index, code, chunk.hex())
                    if code == ERR_DUAL_FOOTER:
                        dual_rejects += 1
                        # 定序面已判同序：落审计日志，但绝不产生合规前进。
                        self.journal.append_conn(
                            conn,
                            volume_id,
                            hint_seg,
                            hint_lsn or 0,
                            JOURNAL_DUAL_FOOTER_REJECT,
                            f"{source_name}:page={row.index}:scan",
                        )
            state = "done" if bad == 0 else "done_with_rejects"
            self.jobs.finish_job_conn(conn, job_id, state, good, bad)
            page_count = good + bad
            if good > 0:
                # 正式段卷只按采纳的首脚页数增计，被拒第二脚不占正式配额。
                self.volumes.bump_used_pages_conn(conn, volume_id, good)
                formal_seg_no = max_epoch or 1
                self.segments.upsert_segment_conn(
                    conn,
                    volume_id,
                    seg_no=formal_seg_no,
                    epoch=max_epoch or 1,
                    path_label=source_name,
                    byte_size=len(raw),
                    page_count=good,
                    formal_status="formal" if bad == 0 else "mixed",
                )
                # 合规前进全作业仅一条，且其 LSN 只可能来自被采纳的首脚。
                self.journal.append_conn(
                    conn,
                    volume_id,
                    formal_seg_no,
                    max_lsn,
                    "ingest",
                    f"{source_name}:{good}/{page_count}",
                )
            # good == 0（整段均为同序次脚/坏页）：正式段卷零增、不写段行、不写合规前进，
            # 冲突证据只留在作业页行、隔离廊与 dual_footer_reject 审计日志。
        return IngestOutcome(
            job_key=job_key,
            good_pages=good,
            bad_pages=bad,
            state=state,
            dual_footer_rejects=dual_rejects,
        )

    @staticmethod
    def _footer_hints(raw: bytes, strict_crc: bool) -> dict[int, tuple[int, int]]:
        """逐页槽独立解码，回补被定序面拒收页脚的 (lsn, seg_no)。"""
        from walseg.wal.constants import PAGE_SIZE
        from walseg.wal.page_codec import PageCodecError, decode_page

        hints: dict[int, tuple[int, int]] = {}
        for index, offset in enumerate(range(0, len(raw), PAGE_SIZE)):
            chunk = raw[offset : offset + PAGE_SIZE]
            try:
                page = decode_page(chunk, strict_crc=strict_crc)
            except PageCodecError:
                continue
            hints[index] = (page.header.lsn, page.header.epoch or 1)
        return hints

    def _reject_dual_footer(
        self,
        conn: sqlite3.Connection,
        volume_id: int,
        job_id: int,
        row,
        raw: bytes,
        lsn: int,
        seg_no: int,
        source_name: str,
        suffix: str,
    ) -> None:
        """跨作业/并发争用命中台账唯一约束时的硬拒路径（不留草稿）。"""
        self.jobs.add_page_row_conn(conn, job_id, row.index, lsn, "reject", ERR_DUAL_FOOTER, [])
        chunk = (
            raw[row.offset : row.offset + 512] if row.offset + 512 <= len(raw) else b""
        )
        self.quarantine.add_conn(conn, volume_id, row.index, ERR_DUAL_FOOTER, chunk.hex())
        self.journal.append_conn(
            conn,
            volume_id,
            seg_no,
            lsn,
            JOURNAL_DUAL_FOOTER_REJECT,
            f"{source_name}:page={row.index}:{suffix}",
        )
