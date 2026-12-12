# WAL 段实验室 · walseg

## 所属领域

- **领域**：系统与存储
- **子方向**：畸形字节流对抗编解码
- **场景**：数据库 WAL 段文件（512 字节定长页、TLV 变长记录、页脚 CRC）

## 一键起栈

```bash
docker compose up -d --build
```

浏览器访问 `http://127.0.0.1:15414/`。

环境变量：`WALSEG_DB` 默认 `data/walseg.sqlite`（容器内为 `/data/walseg.sqlite`）。

## 开发自检

```bash
set PYTHONPATH=backend
set WALSEG_DB=data/walseg.sqlite
set WALSEG_FIXTURES=fixtures
uvicorn walseg.app:app --port 15411
pytest -q
python scripts/count_loc.py
```

## 登录

- 账号：`walseg01`
- 密码：`walseg01`

## 主链路

段卷列表 → 字节投喂 → TLV 解码预览 → 回放日志册。页级畸形由编解码层拒收或隔离，正式段与隔离廊分册记账。

## 切口 walseg-04 · 同序双页脚（页型 0xa4）

- **复现样本**：`fixtures/walseg_04/WS-DFT-04.bin`（由 `scripts/build_ws_dft_04.py` 再生）。定长页字节流尾端叠拼两个序号（LSN）完全一致、各自 CRC 合法的页脚字节块。
- **处置裁定（甲路径，选定后不调头）**：同序双页脚仅采纳**首脚**推进正式段卷；第二脚当场**硬拒、不留草稿**，正式段卷对该序零增第二笔。不启用乙路径（不做双脚暂挂与值班二次裁定）。
- **三张面终态核查（须同时达标）**：
  1. 页脚定序面：扫页/解码对同序第二脚判 `DUAL_FOOTER`；
  2. 段卷推进计数面：`formal_footer_ledger` 上 `(volume_id, seg_no, lsn)` 唯一约束 + 卷级锁，同序只一笔，并发争用也只有一路成功；
  3. 日志轨：冲突只写 `dual_footer_reject` 审计动作，绝不产生第二条合规 `ingest` 前进。
- **测试**：`pytest tests/test_double_footer.py`，含三张面、跨作业重复、四路并发争用、单次拒写耗时预算（200ms）与可复现性。
