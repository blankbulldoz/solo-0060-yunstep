# 蕴阶 · 关系推导工作台

蕴阶把有限关系、原始事实和推导规则编译成分层计划，逐轮计算最小不动点。浏览器可查结果行、追查一条成立见证、应用事实变更、对照两个运行和交接复算输入。应用独立于外部规则引擎，计算全部在 Python 标准库实现。项目分类为基础设施 / 计算引擎。

## 启动

需要 Python 3.10 或更高版本，无第三方依赖。进入项目目录运行：

```bash
python3 -m yunstep
```

在浏览器打开 `http://127.0.0.1:8360`。可以用 `--port` 指定另一端口。首页自动载入合成遥测样例。中间的 `emits` 关系显示能力传播结果，选择 `ridge` 的 `sync` 行可查看递归见证，切换到 `silent` 可看到负条件的影响。在左栏应用默认的 `offline(relay)` 变更后，选择原运行作基准，再对照当前关系。页面下方的“定向绑定批次”面板可对任意字段给绑定值批量查询：预填了遥测样例的站点/能力双向目标，点“载入长链扇出核验场景”会装入 `batch_scene` 的低额度请求，可直接看到完整、确证缺席与未完成三态。导出当前凭证并将其交给另一台本机实例，可独立核对输入和结果。

## 输入与验证

`yunstep/web/propagation.json` 是完整输入，可直接通过界面导入。输入有 `relations`、`facts` 和 `rules`；规则体形如 `{"relation":"offline","terms":["?s"],"not":true}`。变量全局统一类型的范围是单条规则。负体可写在正体之前，执行仍先完成正匹配再检查缺席。`text`、`int` 和 `bool` 严格区分，正递归可收敛，包含负依赖的环会在编译阶段拒绝。详见 [PROJECT_SPEC.md](PROJECT_SPEC.md)。

```bash
python3 -m compileall -q yunstep examples
python3 -m examples.desk_walk all
python3 -m examples.labs chain --width 24 > /tmp/yunstep-chain.json
python3 -m examples.labs fan --width 24 > /tmp/yunstep-fan.json
python3 -m examples.batch_demo
python3 -m examples.batch_scene --fan 2000 > /tmp/batch-scene.json
```

`desk_walk` 在临时环回端口使用实际 HTTP 服务，分别执行 10 个公开流程，包含负依赖周期、工作量耗尽、不兼容字段和不匹配凭证等失败路径。`labs` 输出可在界面导入的完整清单，`chain` 与 `fan` 在相同宽度具有相同边数但可达性和轮次分布不同。`batch_demo` 用实际 HTTP 服务核验定向绑定批次：自动选取一个完整执行必失败的额度，验证低额度下 `complete`/`absent`/`incomplete` 三类结论、整批共享计费、共享中间工作，以及高额度批次每个目标与完整运行分页切片和证明图的逐行/逐节点一致（81 项断言）。独立测试套件延后。

## HTTP 入口

以下动作使用 `POST /api/yunstep/<动作>` 和 `Content-Type: application/json`，`document` 是完整输入文档。错误以 `error`、`message`、`location` 返回。

| 动作 | 请求字段 | 返回 |
|---|---|---|
| `plan` | `document` | 关系定义、正负依赖、层成员与规则 |
| `execute` | `document`，可选 `limit` | 运行句柄、计划、内容指纹、轮次与资源计数 |
| `batch` | `document`、`targets`，可选 `limit`、`proof_nodes`、`proof_match_cap` | 整批计费与截止信息、作用域/共享报告、每目标三态结论、全部匹配与逐行见证/证明图；全收敛时另发运行句柄 |
| `relation` | `run`, `relation`，可选 `offset`, `size` | 有序结果页与下一页位置 |
| `probe` | `run`, `relation`, `row` | 已封闭模型中的成立状态及派生轮次 |
| `proof` | `run`, `relation`, `row`，可选 `nodes` | 一条首次见证所形成的图和省略计数 |
| `patch` | `run`, `changes`，可选 `limit` | 从旧运行的原始事实形成的新运行 |
| `compare` | `left`, `right`, `relation`，可选 `maximum` | 对照关系的新增、撤去、共有及截断信息 |
| `receipt` | `run` | 含输入与指纹的 `yunstep-receipt:v1` 凭证 |
| `replay` | `receipt`，可选 `limit` | 独立复算成功后登记的新运行 |

单次最多接受 4 MiB JSON。可发布运行的规范化输入限 3 MiB、原始事实 12,000 行、全模型 50,000 行、每层 600 轮。候选检查默认 800,000 次，可设置上限为 2,000,000。每个参与匹配的正候选和每个被检查的负项计一次，未收敛时不给结果指纹。浏览器表格和 API 使用同一模型。服务保留最近 8 条写入成功的运行，持久交接使用凭证。

## 定向绑定批次

只想回答“一批指定站点可能收到哪些能力”和“一批指定能力覆盖哪些站点”这类问题时，不必为整份文档（包括与查询无关的大扇出链路）跑完整不动点。`POST /api/yunstep/batch` 接受一份完整 `document` 和 1–64 个目标：

```json
{
  "document": { "relations": [], "facts": {}, "rules": [] },
  "limit": 172076,
  "proof_nodes": 300,
  "proof_match_cap": 200,
  "targets": [
    {"id": "site-mid-c10", "relation": "ccan", "bindings": {"site": "k10"}},
    {"id": "cap-sync", "relation": "ccan", "bindings": {"capability": "sync"}},
    {"id": "cycle-lx", "relation": "loop", "bindings": {"site": "lx"}}
  ]
}
```

`bindings` 可对目标关系的**任意字段**给绑定值（可只绑一个方向，也可绑全部字段做精确探针），值按关系声明的 `text`/`int`/`bool` 严格定型，字段名或类型错误返回 `invalid_input` 并带 `targets[i].bindings.<字段>` 定位。文档仍先经完整编译：规则类型、变量安全和负依赖环校验与 `execute` 完全一致。

求值按每个目标的符号依赖反向求闭包，整批只计算闭包内的关系和规则；所有目标共用一个候选计量表和同一份行/见证状态——两个目标依赖同一中间关系时该关系只求值一次（响应 `sharing` 给出每个关系的 `served_targets`）。循环正递归与跨层负体（缺席）都走与完整执行同构的分层轮次屏障，见证仍是每条派生行的确定性首次见证。

每个目标返回三态之一，绝不把未知写成缺席：

- `complete`：目标所在层已收敛，`matches` 是满足全部绑定的**全部**类型化行（有序），`witnesses` 逐行给出首次见证的正命中行与低层核实过的缺席元组，`proofs` 内嵌可沿节点追查事实的证明图（受 `proof_nodes` 1–300 与 `proof_match_cap` 0–500 约束，超出图上限的匹配仍有完整紧凑见证）；
- `absent`：所在层已封闭且绑定过滤后为空，`absence.confirmed=true` 并附该层收敛轮次记录；无根且无种子的正环在第一轮即空转收敛，可据此确证缺席；
- `incomplete`：整批共享额度在该目标所在层收敛前耗尽（或触及轮次上限），响应 `cutoff` 给出原因、层、轮、已耗计数与中断轮的部分计数；目标只携带已合并轮次的部分匹配并明确标注未完成。整批计费始终有效：`billing.work + …` 可与 `rounds` 各轮计数和 `cutoff.round_work` 对账，`work ≤ limit`。

额度完全收敛时批次会像 `execute` 一样发布一个作用域运行句柄（`run`、`scope_input_hash`、`scope_result_hash`），可用既有 `relation`/`proof` 动作继续核对；作用域覆盖整份文档时其结果指纹与完整运行相同。

仓内场景 `examples/batch_scene.py` 把四种要素放进同一份输入：28 跳根可达长链（链中 `k18` 离线，负体使传播在断点前收敛）、2000 叶与 2 能力的无关大扇出（经两级负依赖闸门抬到第 3 层，是完整执行的主要消耗）、共享整条链中间工作的 `site-mid-c10` 与 `cap-sync` 两个目标、以及 `lx↔ly` 无根环。`python3 -m examples.batch_demo` 会实测高额度完整运行的分层工作量，自动选一个介于“前两层收敛所需”和“完整收敛所需”之间的额度（默认参数下为 172076，完整 `execute` 在该额度必报 `work_limit`），随后断言低额度整批得到 4 个 `complete`、3 个 `absent`、2 个 `incomplete`，同额度只查 7 个主目标的批次（作用域完全排除扇出，约 2.7 万次候选检查）全部收敛，并把高额度批次的 9 个目标与完整运行的关系分页切片、41 张证明图逐一核对。`--emit-requests DIR` 可落盘低/高额度请求，直接用 CLI 复算：

```bash
python3 -m examples.batch_scene > /tmp/batch-scene.json
python3 -m examples.batch_demo --emit-requests examples
python3 -m yunstep.batch examples/batch_request_low.json > /tmp/batch-low.json
python3 -m yunstep.batch examples/batch_request_high.json > /tmp/batch-high.json
```
