# ADR-0001：候选连接访问策略——固定顺序全扫描 vs 已绑定字段索引 vs 随轮次调整

- 状态：**已完成实测与选型建议，待实施**（本记录不改动 `yunstep/join.py` 的现行计算路径）
- 日期：2026-12-04
- 分支：`task/r010-run-9e0v37tj`
- 证据脚本：`examples/access_lab.py`（策略矩阵 + 语义对照 + HTTP 见证快照）
- 数据产物：`docs/decisions/assets/access-metrics.json`（width=24 全量指标）、
  `docs/decisions/assets/witness-snapshot-baseline.json`（经真实 HTTP 入口抓取的见证基线）
- 相关代码：`yunstep/join.py`、`yunstep/fixpoint.py`、`yunstep/budget.py`、
  `yunstep/binding.py`、`yunstep/witness.py`、`yunstep/explain.py`、`examples/labs.py`

## 1. 问题

`examples.labs` 的 `chain` 与 `fan` 在 `--width 24` 下都恰好生成 **24 条 `path` 边**，
但 `execute` 返回的逐轮 `work` 差异极大：

| 输入（width=24，24 条 path 边） | 站点数 | 日志轮次 | 总 work（现行引擎） |
|---|---:|---:|---:|
| `chain`（hub→n000→…→n023 单链） | 25 | 29 | **19,953** |
| `fan`（hub→tip + dormant→fan000..022） | 26 | 7 | **681** |

`chain` 每轮 work 从 51 一路涨到 1,326（约每轮 +51），`fan` 最多一轮 157。
需要回答四件事：

1. 差异具体来自候选检查管线的哪个位置；
2. 在哪类输入下结论会反转；
3. 三种候选访问策略在**索引维护成本、现有预算计费含义、可复现首次见证**上的取舍；
4. 推荐下一步，并给出能推翻该建议的观测与不改变可观察语义的核验方法。

## 2. 可重跑命令

所有命令均在仓库根目录 `/workspace` 执行，只依赖 Python 3.10+ 标准库：

```bash
# 0. 基线自检（10 个公开 HTTP 工作流，含负环拒绝、预算耗尽、凭证复算）
python3 -m compileall -q yunstep examples
python3 -m examples.desk_walk all

# 1. 复现题目中的两个 24 边布局（输出完整输入文档，可直接在界面导入）
python3 -m examples.labs chain --width 24 > /tmp/yunstep-chain.json
python3 -m examples.labs fan   --width 24 > /tmp/yunstep-fan.json

# 2. 连接选择率反转输入集（本记录新增，见第 5 节）
python3 -m examples.labs star    --width 24 > /tmp/yunstep-star.json     # 可达密扇
python3 -m examples.labs bush    --width 24 > /tmp/yunstep-bush.json     # 两层宽树
python3 -m examples.labs diamond --width 24 > /tmp/yunstep-diamond.json  # 汇流菱形+长尾

# 3. 三策略矩阵：打印 Markdown 表并刷新 docs/decisions/assets/access-metrics.json
python3 -m examples.access_lab report

# 4. 语义闸门：原型 lookup 必须与现行引擎的结果指纹、逐行首次见证完全一致
python3 -m examples.access_lab parity

# 5. 经真实 HTTP 入口（execute/probe/proof/compare/receipt/replay）
#    抓取/核对见证基线；实施选定改法后用 --check 回归可观察语义
python3 -m examples.access_lab snapshot
python3 -m examples.access_lab snapshot --check docs/decisions/assets/witness-snapshot-baseline.json

# 6. 宽度扫描（缩放证据，JSON 写到 /tmp 以免覆盖入库的 width=24 指标）
python3 -m examples.access_lab report --widths 8,24,48,80 \
  --layouts chain,fan,star,diamond --json-out /tmp/access-metrics-sweep.json
```

第 3 步的 stdout 即本记录第 4、6 节表格的生成源；JSON 中保留每个布局每轮的
`work`、`added`、分类计数、逐规则计数、adaptive 每轮选择的排列与全部见证对照样例。
第 5 步启动临时回环 HTTP 服务（与 `examples/desk_walk.py` 同一 `yunstep.httpd.server`
路径），并在第二个全新服务上 `replay` 每份凭证核对结果指纹。

## 3. 差异定位：候选检查发生在连接管线的什么位置

### 3.1 现行候选枚举的三个计费位置

`yunstep/join.py:5-27` 的 `candidates` 对规则正体按**文档声明顺序**做深度优先
嵌套循环，每个文字都遍历 `ordered[atom.relation]`（`fixpoint.py:23,47` 维护的
字典序全量元组列表）：

```python
# join.py:12-16  每个正文字的每一行都先扣费，再做绑定检查
for row in ordered[atom.relation]:
    meter.spend(rule.name)                       # ← 位置 A/B/C：扫过一行计一次
    extension = extend(atom.terms, row, bindings)
    if extension is not None:
        yield from join(index + 1, extension, ...)
...
# join.py:19-24  负体在叶节点：project 后一次扣费 + 集合成员判断（已是查找）
for atom in negatives:
    row = project(atom.terms, bindings)
    meter.spend(rule.name)                       # ← 位置 D：每个被检查负项计一次
    if row in rows[atom.relation]:
        return
```

关键事实：**扣费发生在 `extend` 过滤之前**（`join.py:13` 先于 `:14`），所以
内表全扫描中所有被绑定条件拒绝的行也各计一次候选检查；负体反而是
`set` 成员查找，每个负项只计 1 次（与 README「每个被检查的负项计一次」一致）。

轮次语义在 `yunstep/fixpoint.py:30-52`：每轮开始时 `rows/ordered` 是轮初快照，
本轮新行只进 `delta`，所有规则跑完后才合并并重建受影响关系的有序列表；
因此递归规则每轮都对**累积快照做完整重算**（朴素求值，不是半朴素增量），
并多跑一轮空 delta 来确认收敛。

### 3.2 对关键递归规则 `pass_signal` 的逐位置分解

`propagation.json` 中：

```json
{"id":"pass_signal","head":{"relation":"emits","terms":["?to","?c"]},
 "body":[{"relation":"emits","terms":["?from","?c"]},          // 位置 A：外层驱动
         {"relation":"path","terms":["?from","?to"]},          // 位置 B：全扫 path(24)
         {"relation":"awake","terms":["?to"]}]}                 // 位置 C：全扫 awake(S)
```

设某轮轮初 `emits` 有 E 行、其中 `?from` 在 `path` 上命中 M 条边、
`awake` 有 S 行，则该规则一轮的候选检查数严格为：

```
W_pass = E                         # 位置 A：每个 emits 驱动行 1 次
       + E · 24                   # 位置 B：每个 emits 行都全扫 24 行 path
       + M · S                    # 位置 C：每条命中的 path 前缀都全扫 S 行 awake
```

用带规则级计数的 `Meter` 子类跑现行引擎（脚本化探针，不改仓库代码），
width=24 的逐规则总扣费为：

| 规则（层 1，除 silent 外） | chain | fan | star | diamond | propagation |
|---|---:|---:|---:|---:|---:|
| `awake_station`（station 驱动 + offline 负查） | 1,400 | 260 | 250 | 1,248 | 80 |
| `seed_signal`（source ⋈ awake） | 703 | 109 | 105 | 626 | 99 |
| **`pass_signal`（递归连接）** | **17,450** | **203** | **3,075** | **16,306** | **376** |
| `hear_any`（emits 单文字） | 350 | 5 | 51 | 322 | 18 |
| `silent_station`（层 2，station + audible 负查） | 50 | 104 | 50 | 48 | 32 |
| **合计 = `execute.work`** | **19,953** | **681** | **3,531** | **18,550** | **605** |

`chain` 中 `pass_signal` 占 **87.5%**；把它按三个位置拆开，与公式完全对账：

| `pass_signal` 计费位置 | chain（E 合计 350，M 合计 348，S=25） | fan（E 合计 5，M 合计 3，S=26） |
|---|---:|---:|
| A 外层 `emits` 驱动扫描（`join.py:12` body[0]） | 350 | 5 |
| B `path` 全表扫描（每 emits 行扫 24 行；`join.py:12-13` body[1]） | 350×24 = **8,400** | 5×24 = **120** |
| C `awake` 全表扫描（每条 path 命中扫 25/26 行；body[2]） | 348×25 = **8,700** | 3×26 = **78** |
| 合计 | **17,450** | **203** |

### 3.3 chain 与 fan 的差异到底是什么

- **chain 是「深可达 + 每轮全量重扫」的叠加。** 24 条边构成从种子
  `hub` 出发的单链，递归每轮只推进一个节点：`n000` 在第 3 轮出现、
  `n023` 在第 26 轮出现，第 27、28 轮无新增收尾。轮初 `emits` 从 1 行
  累积到 25 行（E 的轮次和为 350），而每一轮都把 24 行 `path` 对每个
  已积累前缀重扫一遍、把 25 行 `awake` 对每条命中边重扫一遍——
  位置 B/C 的代价随链长**二次以上累积**（宽度扫描命令见第 2 节
  命令 6，汇总见 6.4 表；现行固定顺序在 w=80 时总 work 达
  574,941；实测 w=88 为
  757,393、w=90 为 808,356——已越过默认预算 800,000，即默认
  `limit` 下 chain 在宽度约 89–90 时就会 `work_limit`；`labs`
  CLI 的 `--width` 上限 80 恰好把生成器留在预算内，但 API 接受
  任意合规文档）。
  逐轮 work 序列 `[51,76,127,…,1300,1326,1326,50]` 与公式
  `W(k)=76+51·(k-2)`（k=3..26）逐点吻合。
- **fan 的 24 条边里只有 2 条在种子可达分量内。** 种子事实只有
  `source=[["hub","timing"]]`；`hub` 的出边只有 `hub→tip`，所以递归
  第 3 轮就到达 `tip` 并收敛（`emits` 最终只有 `hub,timing` 与
  `tip,timing` 两行）。其余 23 条 `dormant→fan000..022` 是一个
  **根 `dormant` 没有 source 种子、也没有任何入边的不可达分量**：
  连接中绑定的 `?from` 永远是 `hub/tip`，位置 B 每次扫到那 23 条
  dormant 边都在 `extend` 处被拒绝（但扣费已发生）。这个密扇分量
  不进入 `pass_signal` 的位置 C，而是在层 2 经 `silent(?s) :-
  station(?s), not audible(?s)` 变成 24 行 `silent`——那里只有
  位置 D 式的负项查找，两轮共 104 次扣费。
- 因此「边数相同」只固定了 `len(path)=24` 这一个扫描表大小；
  决定 work 的是**可达深度（轮数与 ΣE）、可达键的出边分布（ΣM）、
  以及每个等值键在全扫描中被重复检查的次数**。题目观察到的逐轮
  差异，86 倍的 `pass_signal` 差距主要落在 `join.py:12-13` 的
  两处无索引全扫描（位置 B、C），而不是轮次屏障或预算本身。

## 4. 实测矩阵：相同边数、不同可达布局

`python3 -m examples.access_lab report`（width=24，数字与入库 JSON 一致）：

| 布局 | 边 | 站点 | fixed work | fixed 轮次 | lookup work（探针+行计费） | lookup（仅候选行计费） | adaptive work |
|---|---:|---:|---:|---:|---:|---:|---:|
| propagation（出厂样例，9 边） | 9 | 8 | 605 | 7 | 288 | 227 | 268 |
| **chain** | 24 | 25 | **19,953** | 29 | **3,627**（0.182×） | 2,901（0.145×） | 3,621 |
| **fan** | 24 | 26 | **681** | 7 | **402**（0.590×） | 389（0.571×） | 400 |
| star（新，可达密扇） | 24 | 25 | 3,531 | 6 | 683（0.193×） | 555（0.157×） | 677 |
| bush（新，两层宽树） | 24 | 25 | 4,041 | 7 | 787（0.195×） | 641（0.159×） | 781 |
| diamond（新，汇流菱形+长尾） | 24 | 24 | 18,550 | 27 | 3,371（0.182×） | 2,679（0.144×） | 3,369 |

所有策略的**结果指纹与现行引擎完全相同**（`result_hash` 逐布局一致，
见 `access-metrics.json` 的 `parity.*.result_hash_same=true`）。
`lookup`（方案 B 的原型：规则顺序不变 + 已绑定列排序哈希索引 +
索引返回按字典序）在全部 6 个布局上做到**逐行首次见证完全一致**
（`witness_exact=true`，包括 `positive` Reference 的顺序与
`absent` 证据）。

预算边界也做了实测：现行计费下最小可收敛 `limit` 恰好等于总 work
（`limit=W-1` 必在最后收尾轮的 `silent_station` 负检查处抛
`work_limit`，`limit=W` 成功并给出相同指纹）：

| 输入 | W−1 结果 | W 结果 |
|---|---|---|
| chain | 19,952 → `work_limit`（已尝试 19,952） | 19,953 成功，`16c26148…` |
| fan | 680 → `work_limit` | 681 成功，`b5fa73b0…` |
| star | 3,530 → `work_limit` | 3,531 成功，`1aedaab7…` |
| propagation | 604 → `work_limit` | 605 成功，`15820166…` |

## 5. 连接选择率反转输入集

在 `examples/labs.py` 中新增三个与 chain/fan 同规格（`path` 边数
严格等于 `--width`，默认 24，范围 4..80）的布局，全部复用出厂
5 条规则与同一套声明/类型，只替换事实布局，从而把差异隔离在
候选访问位置：

1. **`star` —— 可达密扇（对 `fan` 的选择率反转）。**
   `links = [["hub", f"tip{i:03}"] for i in range(width)]`：
   24 条边全部以**种子根 `hub`** 为 origin。对照 `fan` 中同样的
   23 条密扇边挂在不可达的 `dormant` 上——把密扇根换成种子后，
   位置 B 的键 `?from=hub` 选择率从 `1/24`（chain 式单出边）
   反转为 **`24/24 = 1`（全命中、完全不选择）**。实测第 3 轮
   爆发轮 work=702（其中位置 C：24 条命中边 × 全扫 25 行
   awake = 600），`emits` 一轮新增 24 行；第 4、5 轮 E=25 的
   全量收尾重算每轮 1,326（位置 B/C 各 600）。总 work 3,531，
   是 `fan`（681）的 5.2 倍。这说明「扇形/高重复度拓扑便宜」
   或「边数相同成本相同」的判断都会被可达性反转。
2. **`bush` —— 两层宽树。** 8 个枝节点各带 2 个叶（width=24
   时恰为 8+16=24 条边，余数边自动补到 `b000`）。选择率在
   轮次间分布在两层：第 3 轮 `hub` 出度 8，第 4 轮 8 个枝节点
   各出度 2（16 条命中），第 5 轮叶节点全部为汇（无出边）。
   用于观察「深链 vs 宽树」下轮次分布与索引收益的差异
   （fixed 4,041 vs lookup 787）。
3. **`diamond` —— 汇流菱形 + 长尾（见证/顺序反转）。**
   `hub→a0、hub→a1、a0→m、a1→m` 四条边构成两路汇流
   （`emits(["m","timing"])` 在第 4 轮有两条等长推导），
   `m→c000→…→c019` 再接 20 条尾边（width=24 时共 24）。
   现行引擎为 `m` 记录的首次见证固定走字典序靠前的 a0 分支：

   ```
   Witness(pass_signal, round=4,
     positive=(emits(('a0','timing')), path(('a0','m')), awake(('m',))))
   ```

   该布局同时驱动了顺序敏感性实验（第 6.3 节与第 9 节）。

生成的 JSON 与 chain/fan 一样可通过界面的文件导入（`app.js` 的
`inputFile` 入口）直接执行，也可交给 `POST /api/yunstep/execute`。
`snapshot` 基线已覆盖这三个布局的哨兵行（`star` 的 `tip023`、
`bush` 的 `k0071`、`diamond` 的 `m` 与 `c019`）。

## 6. 三种候选访问方案的取舍

三种方案在测量脚本中以同一套轮次屏障、delta 去重、首见证记录
实现对照（`examples/access_lab.py`），差异只在候选枚举。

### 6.1 方案 A：固定连接顺序（现行实现）

规则体声明顺序 + 每个文字全量有序扫描，逐行扣费。

- **索引维护成本**：无。不建任何索引；`ordered` 仅在关系合并后
  对变化关系重新排序（`fixpoint.py:46-47`），成本 `O(Σ|ΔR|log|R|)`。
- **预算计费含义**：`Meter` 按「扫过的每一行 + 每个负项」计数，
  与代码现状和 README 第 44 行一致；`work` 是稳定的资源口径，
  `desk_walk execute` 仅约束 `Σ 轮 work == 总 work` 与
  `limit=1` 必拒。边界严格等于总 work（第 4 节实测）。
- **首次见证**：遍历顺序由「规则顺序 × 体顺序 × 字典序行」唯一
  决定，`delta` 首写获胜（`fixpoint.py:36-40`），见证确定性强；
  出厂样例的 `ridge/sync` 见证（第 4 轮，relay→ridge 分支）
  与 `diamond` 的 `m` 见证都可逐字节复现。
- **代价**：位置 B/C 的全扫描在深链上是三次量级累积
  （宽度证据见第 2 节命令 6 与 6.4 表），width=80 的 chain 已用掉 574,941/800,000
  预算；宽度再增（实测 w=90 即 808,356）或规则再多，会先撞 `work_limit`——
  而预算耗尽时不发布模型，这是真实的可用性风险。

### 6.2 方案 B：按已绑定字段查找（推荐下一步）

保持规则体顺序不变；对每个正文字，当存在已绑定变量列（或常量列）
时用排序哈希索引做等值查找，索引桶内行保持字典序；驱动文字
（无绑定键，如每条规则的第一个正体、`awake_station` 的 `station`）
仍走有序全扫描。原型实测分类计数（width=24）：

| 布局 | scan_row（驱动/无键扫描） | probe（索引探测） | index_row（桶内候选） | neg（负项） | 实际使用的索引列 |
|---|---:|---:|---:|---:|---|
| propagation | 107 | 61 | 64 | 56 | `path.origin`、`awake.station` |
| chain | 1,453 | 726 | 723 | 725 | 同上 |
| fan | 197 | 13 | 10 | 182 | 同上 |
| star | 257 | 128 | 148 | 150 | 同上 |
| bush | 301 | 146 | 165 | 175 | 同上 |
| diamond | 1,318 | 692 | 713 | 648 | 同上 |

- **索引维护成本（低，且本规则集几乎一次性）。** 当前 5 条规则的
  内层查找只需要两列索引：输入关系 `path.origin`（事实，运行期
  不变，建一次 24 条）和派生关系 `awake.station`（`awake` 在
  层 1 第 1 轮就由 `station − offline` 完整算出，之后不再变化；
  chain/star 等为 25 条）。测量脚本每轮从轮初快照**全量重建
  所有列**的条目合计是保守上界（chain 29 轮共 3,975 条目、
  w=80 chain 为 37,827）；生产实现应按轮次屏障持有快照索引、
  合并 delta 后增量插入（实测全部布局运行期新增行合计仅
  54–75 行），或对输入关系与轮初即封闭的派生关系只建一次。
  对「被索引的递归关系每轮增长且处于内层」的一般规则，
  增量维护成本为 `O(Σ 新增行 × 被维护列数)`，仍远低于被
  消除的重复全扫描，但需要在实施时用同一脚本扩展统计。
- **预算计费含义（需明确改写口径，数字会变）。** 有两种自洽
  计费：(i) **候选行口径（推荐）**——只对实际交给 `extend`
  检查的元组扣费：驱动扫描行 + 索引桶返回行 + 负项，探测本身
  不单独计费，这是现行「每个正候选计一次」在索引访问下的
  直接映射（空桶查找等价于今天扫一个空关系，0 次扣费）；
  该口径下 chain work 19,953→**2,901**（−85.5%）、
  propagation 605→**227**（−62.5%）、fan 681→389（−42.9%）。
  (ii) **探针+行保守口径**——每次索引探测也扣 1（脚本
  `LabMeter` 的实际口径），chain 为 3,627、propagation 288。
  无论选哪种，`work` 与逐轮 `work` 都是资源遥测，**不在
  `result_identity` 指纹内**（`yunstep/fingerprints.py:25-27`
  只哈希列声明与排序行），凭证也不携带 work/limit 之外的
  计费状态；但 README 第 44 行的计费定义、用户手工设置的
  `limit` 标定值会变化（最小收敛 limit 同步下降，例如 chain
  19,953→2,901/3,627），需要在改动 PR 中更新文档并给出
  标定表（本记录第 4 节与 JSON 即可作为迁移依据）。
  `desk_walk execute` 的 `limit=1` 拒绝路径不受影响
  （第一次扣费即越界）。
- **可复现首次见证（完全保持）。** 固定体顺序 + 索引桶排序返回
  使成功扩展行的出现序列与全扫描的过滤子序列**逐项相同**，
  深度优先拼接的 `positive` Reference 元组不变；`delta` 首写
  规则不变。`parity` 闸门实测 6 个布局 `witness_exact=true`；
  HTTP 快照基线 `snapshot --check` 可在实施后复核完整
  `/proof` JSON（含节点 id 与 supports 顺序）逐字节一致。
- **风险点**：索引键必须使用已类型核验的 Python 标量
  （text/int/bool 严格区分，`True` 与 `1` 不得共桶——解析期
  类型校验已保证）；多绑定列/常量键的组合需要在实现时定义
  键选择规则并用 parity 覆盖。

### 6.3 方案 C：随轮次调整访问顺序/策略

每轮按轮初基数与选择率估计，在正文字排列中选计费最小者，
再用方案 B 的索引执行。原型用「精确计费事件干跑」做选择
（生产中应以每键命中直方图/基数估计替代干跑），平局保留
原顺序。实测：

- 收益很小但方向稳定：width=24 各布局 adaptive 比 lookup
  再省 2–20 次扣费（chain 3,627→3,621；propagation
  288→268；fan 402→400）。宽度扫描中比例同样在
  0.99 左右（如 w=80 chain 34,427→34,421）。
- 选择确实会随轮次/输入反转，日志见 JSON `orders`：
  chain/star/bush 在末两轮 E 超过 `path` 行数时把
  `pass_signal` 从 `(emits,path,awake)` 翻成
  `(path,emits,awake)`（省 2 次）；propagation 第 4–5 轮
  把 `pass_signal` 翻成完全逆序 `(awake,path,emits)`
  （省 20 次，是最大的一次翻转）；所有布局第 1 轮
  `seed_signal` 都选择 `(awake,source)`，因为轮初
  `awake` 快照为空、零驱动代价（语义仍等价：该轮 seed
  本来就无产出）。
- **见证代价是决定性的负面证据**：propagation 的 adaptive
  在第 4 轮翻转 `pass_signal` 顺序后，出厂旗舰见证
  `emits(["ridge","sync"])` 的根 supports 从

  ```
  (emits('relay','sync'), path('relay','ridge'), awake('ridge'))
  ```

  变成

  ```
  (awake('ridge'), path('relay','ridge'), emits('relay','sync'))
  ```

  支持集合与 `round=4` 不变、结果指纹不变，但 `/proof`
  返回的节点 supports 顺序与 BFS 节点 id 改变（快照对照
  可直接复现；诊断列 `reordered` 整体反转时 propagation
  有 8 行、chain 25 行、diamond 24 行见证元组顺序漂移）。
  前端 `yunstep/web/witness.js:13-19` 按 `supports` 顺序
  渲染依赖链接与锚点，`render.js:27-33` 还按轮 work 画
  条形图——逻辑不错，但「一条确定性首次见证」的序列化
  对同一输入不再跨策略稳定，且选择器若用估计量，同一输入
  在不同统计状态下可能选不同顺序。
- 索引/统计维护成本最高：需要每轮维护基数与选择率统计、
  排列规划（本规则最多 3 个正体、6 种排列；规则体更长时
  需成本模型或动态规划），还要决定见证 Reference 是否按
  规范顺序（如按 `(relation,row)` 排序）记录——而规范化
  本身会改变现有 `/proof` 输出，属于需要单独决策的
  可观察语义变更。

### 6.4 方案对照小结

| 维度 | A 固定顺序全扫描（现状） | B 已绑定字段查找（推荐） | C 随轮次调整 |
|---|---|---|---|
| width=24 chain work | 19,953（基准） | 3,627（探针+行口径）/ 2,901（候选行口径） | 3,621 / 2,898，与 B 差 ≤6 |
| width=24 propagation work | 605 | 288 / 227 | 268 / 217（唯一明显翻转，见证随之变序） |
| 缩放行为 chain w=80 | 574,941，逼近默认预算 800,000 | 34,427 / 27,541（L-a 0.060×；候选行 0.048×） | 34,421 / 27,538 |
| 索引维护 | 无 | 低：本规则集仅 2 列，事实/首轮封闭关系可一次构建 + 增量 | 中高：额外每轮统计与规划 |
| 预算计费含义 | 现行口径，边界=work | 需把扣费点映射为候选行/探针口径并更新文档与 limit 标定 | 同 B，且规划干跑/统计是否计费需定义 |
| 结果指纹/行集合 | — | 完全不变（实测） | 完全不变（实测） |
| 首次见证序列化 | 确定性基准 | **逐字节不变**（6 布局 parity + 快照） | 会变：出厂 ridge/sync 见证顺序已被实测改变 |
| 实施风险 | 规模风险（实测 chain w=90 work=808,356，越过 800k 默认预算；w=80 为 574,941） | 低：访问层替换、接口形状不变、有 parity/快照闸门 | 中：顺序选择 + 见证稳定性 + 统计正确性 |

> 注：6.4 表中 w=80 的 B 数字取自 `--widths 8,24,48,80`
> 扫描产物 `/tmp/access-metrics-sweep.json`（命令见第 2 节；
> 如需入库可把 `--json-out` 指向 `docs/decisions/assets/`）。

## 7. 建议的下一步

**采纳方案 B，分两步落地；本轮只做决策与证据，不改动生产计算路径。**

1. **实施 B（下一个改动）**：在 `yunstep/join.py` 引入访问提供层
   （可新增 `yunstep/access.py`）：
   - `fixpoint.evaluate` 持有 `IndexStore`，按轮初 `rows` 提供
     `(relation, column) -> 排序键桶`；输入关系在编译/首次执行时
     建一次，派生关系在每轮合并 delta 后增量插入（用
     `bisect.insort` 保持桶内字典序，或对小表直接重建排序）。
   - `candidates` 保持生成器形状与深度优先结构：正文字有已绑定
     等值列且索引存在时走索引桶，否则走 `ordered` 全扫描；
     每个实际检查的元组仍经过 `Meter.spend`（建议采用 6.2 的
     候选行口径；探针不单独计费，若评审倾向保守则探针+行，
     两者都由 `access_lab` 给出标定数）。
   - **规则体顺序保持不变**，这是见证零漂移的前提；在 PR 描述中
     附上 `access_lab parity` 与 `snapshot --check` 输出。
   - 同步更新 `README.md` 第 44 行的计费单位说明与
     `PROJECT_SPEC.md` 中「每个参与匹配的正候选…计一次」的
     口径描述（如选择探针计费则写明），并把第 4 节标定表作为
     limit 迁移参考；`work` 数值变化是预期的资源指标变化，
     不需变更指纹算法或凭证格式。
2. **C 暂缓**：只有当后续真实规则集（≥4 个正体、多列绑定、
   每轮基数剧烈摆动）经 `access_lab report` 显示重排收益
   显著超过 B 的 1–7% 时再立项；若届时采用 C，必须先把
   `Witness.positive` 的记录顺序与遍历顺序解耦（规范化排序或
   固定按规则体原序记录支持引用），并重新生成见证基线、
   走一次本记录第 9 节的全部核验。
3. **次级优化备选**（B 之后按画像决定）：`awake_station` 这类
   「输入关系减输入负关系、首轮即可封闭」的规则每轮重复全扫
   （chain 28 轮 × 50 = 1,400 次），可考虑层内一次求值或
   增量集合差；fan 类布局中负体/station 扫描占比更高
   （fan 681 中 364 次来自 awake/silent 的驱动+负查），
   但它们不属于「已绑定字段索引」能解决的位置。

## 8. 能够推翻本建议的观测

以下任一观测成立，就应暂停或回退 B、重新选型（每条都给出
可执行的检查入口与判据）：

1. **语义闸门失败**：实施 B 后运行
   `python3 -m examples.access_lab snapshot --check docs/decisions/assets/witness-snapshot-baseline.json`
   出现任何 `proofs`/`probes`/`result_hash`/`compare_self`/
   `receipt_replay_hash` 差异，或 `python3 -m examples.desk_walk all`
   任一工作流失败。当前基线在未改生产代码时 `--check` 为
   `SNAPSHOT CHECK OK`；若 B 的实现不能保持 lookup 原型已证明的
   「固定顺序 + 排序桶 ⇒ 见证逐字节一致」，说明键选择/返回顺序/
   类型分桶在某个组合下不等价。
2. **收益在目标负载上消失或逆转**：用真实用户凭证或更宽的
   规则/数据分布跑 `access_lab report`（可扩展 `--layouts` 或
   把凭证文档接入 `run_layout`），若多数布局
   `lookup work / fixed work ≥ 1`，或实测增量索引维护扣费/耗时
   超过被消除的扫描量（在新索引层加维护计数，对照
   JSON 的 `index_build_entries_total` 口径），则 B 的性价比
   不成立。现有证据是 width=24 候选行口径比值 0.144–0.571
   （探针+行口径 0.182–0.590），且 chain/star/diamond 的比值随
   宽度下降（w=80 chain 探针+行口径 0.060、候选行口径 0.048）；
   小宽度（w=4 量级）与「关系极小但轮次极多」的输入是最可能
   的反例区域，需补测。
3. **预算边界行为恶化**：对目标输入二分/线性搜索最小收敛
   `limit`（第 4 节方法：`Workbench.execute(doc, limit=W-1/W)`
   或 HTTP `execute` 带 `limit`）。若选定计费口径使某类输入
   的最小收敛 limit **高于**现行 605/681/19,953 等标定值
   （例如把空桶探针全部计费且存在大量空查找轮），会改变
   现有 `limit` 使用者的拒绝/成功边界；当前原型两种口径下
   最小 limit 都显著下降，但这一条必须在最终计费实现上实测。
4. **索引维护成为新的瓶颈或正确性负担**：若被索引的内层关系
   是每轮增长的递归关系且行数接近 50,000 模型上限，增量维护
   （或每轮重建）的 CPU/内存超过全扫描；或出现索引与轮初
   快照屏障不一致（同一轮内读到合并后的行）导致结果指纹
   变化——`parity` 与凭证 `replay` 跨实例核对是主要探测手段。
5. **产品方向要求见证反映优化后计划**：若工作台决定让
   `/proof` 展示优化器实际选择的连接顺序（或采用 C 追求
   延迟），则 B 的「见证零漂移」优势不再是目标；此时必须先
   做见证规范化的独立决策并重建基线，不能把顺序漂移当作
   无害的内部变化（`witness.js` 与下游凭证/交接消费者可能
   依赖节点图顺序）。
6. **前端/下游契约断言了资源数字**：若浏览器自动化、截图或
   外部交接流程对 `work`/逐轮 `work` 有精确断言（仓库内
   `yunstep/web/render.js:24-33` 仅展示无硬编码；需检查
   仓库外的工作台使用者），计费口径变更会破坏这类断言；
   上线前应检索调用方并在变更说明中列出新标定表。

## 9. 怎样用现有对照与见证入口核验改动的可观察语义

选定改法（建议的 B）落地后，按以下三层核验；这些入口全部是
仓库已有的公开路径，不需要为核验新增产品接口：

1. **公开工作流回归（HTTP 全链路）**：
   `python3 -m examples.desk_walk all`
   —— 10 个流程覆盖 plan 分层、execute 指纹与预算拒绝、
   relation 分页顺序、proof 递归见证与省略、probe 轮次、
   patch 翻转、compare 计数与截断、receipt、跨实例 replay
   指纹一致。特别关注 `execute` 工作流的
   `sum(row['work']) == run['work']` 断言（计费重构后仍须
   成立）与 `limit=1` 的 `work_limit`。
2. **见证/指纹快照对照（本记录提供的自动化 oracle）**：
   `python3 -m examples.access_lab snapshot --check docs/decisions/assets/witness-snapshot-baseline.json`
   该命令对 6 个布局经真实 HTTP 调用 `execute` →
   `probe`/`proof`（哨兵行包括出厂 `ridge/sync`、chain
   远端 `n023`（第 26 轮）、fan 的 `tip` 与不可达
   `fan000` 缺席探针、star `tip023`、bush `k0071`、
   diamond 双路径 `m` 与尾端 `c019`）→ `compare` 自对照
   （同 run 新增/撤去必须为 0、共有=行数）→ `receipt`
   并在第二个全新服务 `replay`。核对字段限定为语义面：
   `input_hash`、`result_hash`、探针 `present/round/stratum`、
   完整 proof 节点图（含 supports 顺序与 absent）、
   compare 计数、replay 结果哈希；`work` 等资源数字按设计
   不参与核对（它们正是允许变化的部分）。
3. **手工 HTTP/浏览器抽查**：
   ```bash
   python3 -m yunstep --port 8360
   # 浏览器打开 http://127.0.0.1:8360 ，导入 /tmp/yunstep-diamond.json，
   # 执行后查看 emits 的 ["m","timing"] 见证：应仍显示
   # pass_signal 第 4 轮、a0 分支三支持节点，顺序为
   # emits(a0,timing) → path(a0,m) → awake(m)。
   ```
   命令行等价抽查（bash）：
   ```bash
   python3 -m examples.labs diamond --width 24 > /tmp/diamond.json
   RUN=$(curl -s -X POST http://127.0.0.1:8360/api/yunstep/execute \
     -H 'Content-Type: application/json' \
     --data-binary "$(python3 -c 'import json;print(json.dumps({"document":json.load(open("/tmp/diamond.json"))}))')" \
     | python3 -c 'import json,sys;print(json.load(sys.stdin)["run"])')
   curl -s -X POST http://127.0.0.1:8360/api/yunstep/proof \
     -H 'Content-Type: application/json' \
     -d "{\"run\":\"$RUN\",\"relation\":\"emits\",\"row\":[\"m\",\"timing\"]}" \
     | python3 -m json.tool | head -40
   ```
   跨进程复算用界面「导出凭证 → 另一实例 replay」或直接跑
   `python3 -m examples.desk_walk replay`；B 不改变结果指纹，
   旧凭证（本基线快照中 6 份 receipt 的 `result_hash`）在新
   引擎上 replay 必须仍成功且哈希不变。

**预期不变的可观察语义**：所有关系的排序结果行与行数、
`result_hash`/`input_hash`、`probe` 的 present 与派生轮次、
`compare` 的新增/撤去/共有计数、`proof` 的规则/轮次/支持集合
与（B 方案下）节点图顺序、凭证 replay 结论。
**预期变化的资源指标**：`execute` 汇总与 `rounds[].work`
的数值（计费单位与访问路径改变）、可能的逐轮 work 分布；
若实现 B 时连顺序一起调整，则第 2 步快照会立即报 proof
差异——这正是本核验要拦截的情形。

## 10. 产物与复现索引

- `examples/labs.py`：新增 `star`/`bush`/`diamond` 三种
  选择率反转布局（`workload(kind, width)` 统一构造，边数恒等
  width），CLI choices 同步更新；`chain`/`fan`/`propagation`
  行为不变。
- `examples/access_lab.py`：三策略原型、`parity` 语义闸门、
  `report` 矩阵生成、`snapshot`/`snapshot --check` HTTP 见证
  基线工具；纯标准库。
- `docs/decisions/assets/access-metrics.json`：width=24 六布局
  × 四模式（含现行 production）的完整指标、逐轮序列、分类/逐规则
  计数、adaptive 顺序选择日志、见证差异样例。
- `docs/decisions/assets/witness-snapshot-baseline.json`：现行
  引擎经 HTTP 入口的 6 布局指纹、探针、完整见证图、自对照与
  跨服务 replay 哈希基线。
- 本记录所有数字均由第 2 节命令在 2026-12-04 的仓库快照上
  实测得到；重跑 `report` 与 `snapshot --check` 应得到一致结论
  （指标 JSON 中不含时间戳，便于 diff）。
