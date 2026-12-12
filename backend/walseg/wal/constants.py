"""页布局常量。"""

PAGE_SIZE = 512
MAGIC = b'WSEG'
HEADER_SIZE = 18
FOOTER_CRC_SIZE = 4
FOOTER_CRC_OFFSET = PAGE_SIZE - FOOTER_CRC_SIZE
MAX_TLV_PAYLOAD = FOOTER_CRC_OFFSET - HEADER_SIZE - 3

RECORD_TYPE_NAMES = {
    0x10: "insert_row",
    0x11: "update_row",
    0x12: "delete_row",
    0x20: "checkpoint",
    0x30: "segment_switch",
    0x40: "truncate_hint",
}

PAGE_TYPE_DATA = 0x01
PAGE_TYPE_META = 0x02
PAGE_TYPE_CHECKPOINT = 0x03
PAGE_TYPE_QUARANTINE = 0x7F

FLAG_COMPRESSED = 0x01
FLAG_PARTIAL_FLUSH = 0x02
FLAG_DUAL_FOOTER = 0x04

# 同序双页脚冲突错误码（切口 04 / 页型 0xa4）。
# 甲路径裁定：同序仅首脚推进正式段卷，第二脚硬拒、不留草稿。
ERR_DUAL_FOOTER = "DUAL_FOOTER"
# 正式段卷对同序页脚零增第二笔的日志审计动作（区别于合规前进 ingest）。
JOURNAL_DUAL_FOOTER_REJECT = "dual_footer_reject"
