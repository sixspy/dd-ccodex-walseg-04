"""切口 04 · 页型 0xa4 · 同序双页脚。

处置裁定（一经选定不得调头）：甲路径——单段末尾并发或叠拼出现同序双页脚
字节块时，仅采纳首脚推进正式段卷；第二页脚当场硬拒、不留草稿，正式段卷对
该序零增第二笔。冲突只写 dual_footer_reject 审计日志，绝不产生第二条合规前进。
"""

from __future__ import annotations

from walseg.wal.constants import ERR_DUAL_FOOTER, FLAG_DUAL_FOOTER, PAGE_SIZE
from walseg.wal.page_codec import encode_page

CUT_ID = 4
PAGE_TYPE = 0xa4
SLUG = 'double_footer'
TITLE = '双页脚同序'
SYMPTOM = '同序两枚页脚并存仍算完整页'
H3_AXIS = "拒页 vs 隔离页卷"

# 实验台方案锚点：甲（首脚采纳、次脚硬拒），禁止甲乙并用。
POLICY = "first_footer_wins"
ERROR_CODE = ERR_DUAL_FOOTER


def build_double_footer_segment(
    epoch: int = 100,
    lsn: int = 700,
    lead_pages: int = 1,
) -> bytes:
    """构造段样本 WS-DFT-04：定长页字节流尾端叠拼两个序号完全一致的页脚字节块。

    两块各自是 CRC 合法的完整 512 字节页（页脚校验块随页落盘），仅 LSN 序号相同。
    前置 lead_pages 个不同序号的正常页，模拟“段尾叠拼”而非孤立双页。
    """
    chunks: list[bytes] = []
    for offset in range(lead_pages):
        chunks.append(
            encode_page(
                0x01,
                epoch,
                lsn - lead_pages + offset,
                [(0x10, f"tbl_walseg\x00lead={offset}".encode("utf-8"))],
            )
        )
    first_footer = encode_page(
        PAGE_TYPE,
        epoch,
        lsn,
        [(0x30, b"seg_tail\x00first_footer")],
        flags=FLAG_DUAL_FOOTER,
    )
    # 第二脚：同 epoch、同 LSN，载荷可不同但序号完全一致（CRC 仍各自合法）。
    second_footer = encode_page(
        PAGE_TYPE,
        epoch,
        lsn,
        [(0x30, b"seg_tail\x00duplicate_footer")],
        flags=FLAG_DUAL_FOOTER,
    )
    blob = b"".join(chunks) + first_footer + second_footer
    assert len(blob) % PAGE_SIZE == 0
    return blob


def wired() -> bool:
    return True
