# ENTRY / SHIFT运行手册

更换班次或复算派单时使用。先确认 `/health` 返回 `ok`，再检查以下入口和凭证中的 `run_id`。

| 文档或路由 | 用途 |
|---|---|
| `sample_data/entry_rotations_sample.json` | 同时提供拟合、校准、回放和当班的样例 |
| `GET /api/venuegate/overview` | 默认额度和样例处置 |
| `POST /api/venuegate/run` | 用 `capacity` 和 `strategy` 调整派单，也可同时提供 `records` 与 `as_of` |
| `GET /api/venuegate/incidents` | 查询最近复算的错报、隔离、停派和恢复原因，可传 `run_id` |
| `POST /api/venuegate/recovery` | `/run` 的错报处置别名，请求体可含 `bulletins`、`corrections` |
| `GET /api/venuegate/stages/<环节>` | 样例的分环节核对，可传相同额度、策略 |

导入 JSON 对象时 `records` 为 1–2500 条单据，`as_of` 为整数工日；默认第 96 日。额度接受 1–60，策略接受 `balanced` 或 `focus`。入站异常保留于第一环节。整批缺少成熟窗口时响应 422 并给出原因。

错报复算可在同一请求中加入：

```json
{
  "bulletins": [{"id": "RAIN-1", "keys": ["VG-1253"], "scope": "live"}],
  "corrections": [{"id": "FIX-1", "key": "VG-1253", "rain_mm": 12, "confirmed": true}]
}
```

`scope` 为 `auto/live/train/calibration/history/all`；`auto` 按单号所在的拟合、校准、回放或当班分窗判断。未带 `confirmed/verified` 或核实人的更正会隔离，不改变重算结果。

```sh
docker compose exec -T app python -m venuegate.entry evaluate --input sample_data/entry_rotations_sample.json --capacity 9
```

在网页筛选单号、作业区或原因，点击结果中的单号查看完整字段与处置证据。下载 JSON 可检视结果、对照原始资料摘要和模型特征版本。
