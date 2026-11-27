# 展馆核验口调度台数据与算法

导入自备批次或复核估计时阅读。先核对下面的字段和时间窗。查看隔离行原因，再核对估计和派发结果。

## 单据

| 字段 | 用途 | 单位 | 有效区间 |
|---|---|---|---|
| `reservations` | 预约票量 | 张 | 30–440 |
| `school_groups` | 已申报团队 | 团 | 0–21 |
| `rain_mm` | 短时雨量 | mm | 0–38 |
| `turnstiles` | 现有核验口 | 个 | 2–14 |
| `transfer_min` | 两展换场间隔 | min | 5–61 |
| `bus_eta` | 团客平均到达 | min | 4–45 |

`key` 是单号，`cohort` 是作业区，文本先做 NFKC 归一化。`day` 为测量工日，`received` 为到站工日，`revision` 为正整数版次。同版记录出现多个不同测量结果时隔离该单全部版次。缺测可空置，但每条单至少包含四项观测。

`outcome` 与 `result_day` 成对填写。实绩单位为人。 `observed` 省略时为 `true`，只在留架右截尾场景允许 `false`。

### 原始行业单据

允许使用 `form` 对象代替平铺量测。保留单号、版次、工日和标签等顶层字段。表中的换算为 `(单据值 − 原点偏移) / 倍率`。每行内部校验完成后，与平铺数据使用同一分窗、建模和派单过程。

| 单据组 | 原始字段 | 用途 | 倍率 | 原点偏移 |
|---|---|---|---:|---:|
| 核验票数 | `reservation_tickets` | 预约票数 | 1 | 0 |
| 核验票数 | `reported_school_runs` | 已申报校团数 | 1 | 0 |
| 场馆口排班 | `rain_deci_mm` | 降水量十分毫米 | 10 | 0 |
| 场馆口排班 | `open_gates` | 当前开口数 | 1 | 0 |
| 团客到站 | `show_break_seconds` | 换场秒数 | 60 | 0 |
| 团客到站 | `bus_due_seconds` | 团巴预计到场秒数 | 60 | 0 |

示例见 `sample_data/entry_rotations_form.json`。混合使用两种量测表示，或单据内读数互相矛盾时，保留隔离原因。

## 时序与训练

拟合 `[1,40)`、校准 `[42,61)`、回放 `[65,84)`、当班从 `88` 日起。前三个窗口的入站和结果都须早于窗口终点。到站日晚于截止日的单据在入站隔离。拟合期冻结补值中位数、均值、尺度及训练包络。

| 特征 | 语义 | 公式 |
|---|---|---|
| `preload` | 单口预约 | `reservations/(turnstiles+1)` |
| `school_wave` | 校团集中度 | `school_groups * (1 + 20/bus_eta)` |
| `handoff_pressure` | 换场接驳压力 | `reservations/max(8,transfer_min)` |
| `rain_window` | 早到雨压 | `rain_mm*max(0,30-bus_eta)/30` |
| `booth_ratio` | 团队与核验口比 | `school_groups/turnstiles` |

### Poisson 入场人数回归

在 log 链接下用正则化牛顿步求人数期望，回溯保证目标可下降。人数作为非负整数量测。

本工作台的独立样本校准方式为人数方差稳定误差。风险校准无法确认正负样本时转人工判读。连续估计使用独立校准残差计算双侧区间，误差尺度随作业条件变化。分布监测对训练和当班量测比较Hellinger 距离。未知作业区、两项缺测或两项明显超训练包络的单据需要人工判读。

## 调配备用核验口

| 优先级 | 原因码 | 条件 | 处置依据 |
|---:|---|---|---|
| 1 | `BOOTH_BREAK` | `turnstiles <= 3 and reservations >= 245` | 备用核验口须先验电 |
| 2 | `RAIN_QUEUE` | `rain_mm >= 19 and bus_eta <= 14` | 改为内侧排队 |
| 3 | `SCHOOL_GROUPS` | `school_groups >= 15 and transfer_min < 24` | 团队分批入馆 |

第一条为暂停规则。其余命中与模型阈值 `155` 共同决定是否列入候选。单据所需工位数按 `1 + int(reservations > 245)` 计算。均衡策略对分区限额，集中复核策略允许把额度集中投入高风险区。未分派原因在导出的处置记录中保留。签发前核对每张当班单和工位余额。

### 雨量错报、更正与恢复

错报通报先按污染范围分流，不能只凭“雨已经改了”恢复派岗：

| 污染位置 | 当班处置 | 恢复条件 | 主要原因码 |
|---|---|---|---|
| 仅当班特征 | 通报名单中的批次置为 `停派`，不占用工位；其余批次照常重排并补位 | 核实更正、重算且该批特征/模型/区间版本一致 | `FALSE_RAIN_BATCH` |
| 训练窗 | 所有由旧特征/模型产出的预测置为 `停用` | 更正经确认并更新特征；新特征、绑定该特征的模型、绑定二者的区间三者匹配 | `TRAINING_CONTAMINATED`、`STALE_FEATURE`、`STALE_MODEL`、`STALE_INTERVAL` |
| 校准窗 | 使用旧区间的预测全部置为 `停用` | 确认更正并重算区间；特征和模型可不变，但区间版本必须更新且互相对应 | `CALIBRATION_CONTAMINATED`、`STALE_INTERVAL` |

迟到更正只有在 `confirmed/verified` 为真、带有核实人或显式调用 `confirm_correction()` 后才进入重算。未确认更正状态为 `QUARANTINED`/`隔离`，保留在 `quarantined_corrections` 与审计事件中，`effective_records()` 不采用其值。

每次重算登记三元组 `feature_stamp`、`model_stamp`、`interval_stamp`。模型凭证内含其训练时锁定的特征版本，区间指纹绑定校准参数、校准样本以及特征/模型版本；任一不一致都不能恢复。恢复只表示污染闸门放行，若单据仍满足 `turnstiles <= 3 and reservations >= 245`，处置仍为 `暂停/BOOTH_BREAK`，备用核验口未验电前不得签发。

`POST /api/venuegate/run` 可附带 `bulletins` 与 `corrections`；响应的 `rows[*].incident`、`incidents.decisions` 和 `incidents.events` 提供停派、停用、隔离与恢复原因。`GET /api/venuegate/incidents?run_id=...` 可查询最近凭证。

### 换场尾队安排

以 5 分钟为一段模拟进馆。团队占用引导位，雨天采用较低通行速率并须确认内侧排线。每次换场到达数与通过及尾队人数相加一致。 在派发环节展开现场安排，或从关联单据回查实际读数。
