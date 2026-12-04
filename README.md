# 蕴阶 · 关系推导工作台

蕴阶把有限关系、原始事实和推导规则编译成分层计划，逐轮计算最小不动点。浏览器可查结果行、追查一条成立见证、应用事实变更、对照两个运行和交接复算输入。应用独立于外部规则引擎，计算全部在 Python 标准库实现。项目分类为基础设施 / 计算引擎。

## 启动

需要 Python 3.10 或更高版本，无第三方依赖。进入项目目录运行：

```bash
python3 -m yunstep
```

在浏览器打开 `http://127.0.0.1:8360`。可以用 `--port` 指定另一端口。首页自动载入合成遥测样例。中间的 `emits` 关系显示能力传播结果，选择 `ridge` 的 `sync` 行可查看递归见证，切换到 `silent` 可看到负条件的影响。在左栏应用默认的 `offline(relay)` 变更后，选择原运行作基准，再对照当前关系。导出当前凭证并将其交给另一台本机实例，可独立核对输入和结果。

## 输入与验证

`yunstep/web/propagation.json` 是完整输入，可直接通过界面导入。输入有 `relations`、`facts` 和 `rules`；规则体形如 `{"relation":"offline","terms":["?s"],"not":true}`。变量全局统一类型的范围是单条规则。负体可写在正体之前，执行仍先完成正匹配再检查缺席。`text`、`int` 和 `bool` 严格区分，正递归可收敛，包含负依赖的环会在编译阶段拒绝。详见 [PROJECT_SPEC.md](PROJECT_SPEC.md)。

```bash
python3 -m compileall -q yunstep examples
python3 -m examples.desk_walk all
python3 -m examples.labs chain --width 24 > /tmp/yunstep-chain.json
python3 -m examples.labs fan --width 24 > /tmp/yunstep-fan.json
```

`desk_walk` 在临时环回端口使用实际 HTTP 服务，分别执行 12 个公开流程，包含负依赖周期、工作量耗尽、不兼容字段和不匹配凭证等失败路径。`labs` 输出可在界面导入的完整清单，`chain` 与 `fan` 在相同宽度具有相同边数但可达性和轮次分布不同。独立测试套件延后。

## 支持对照

`support_compare` 在保留集合对照（新增、撤去、共有计数）的同时，对共有行逐项比较两个运行的**支持**。支持定义为足以完成一条有根有限推导的、按包含关系最小的原始事实集合：集合里每个事实都是输入关系的真实行，推导中每个负体投影行都在对应运行的低层封闭结果里缺席，且集合的任何真子集都不再足以推出该行。响应里 `gained` 是右运行相对左运行新增的支持，`lost` 是消失的支持，两侧集合相同则记为 `equal`。仅首轮见证或等价推导顺序不同、但最小事实集合一致时不会被误报为改变；无根正循环遇到祖先分支即舍弃，本身不产生支持。

`maximum` 限定本次逐项核对的共有行数（1–300），`support_limit` 限定每行每侧保留的最小支持数（1–200）。任一额度导致未查全时该行标记 `incomplete`，与已证实 `equal`/`changed` 的行完全分开，已证实的方向和可复核实例仍原样保留，额度外的行数由 `unexamined_count` 报告。`supports` 可单独列出某一行在一个运行中的最小支持，缺席行返回空支持而不是错误。

```bash
python3 -m examples.labs support > /tmp/yunstep-support.json
python3 -m examples.desk_walk supports
python3 -m examples.desk_walk support_compare
```

`support` 文档覆盖三类核对：`picked(x)` 在补丁前后首条见证不变却少了一种支持；`chain(q)` 两侧推导轮次与命中规则不同但最小支持集合相同；`loop` 关系含正环，无根的 `["m","z"]` 没有任何支持，而有根行仍正常给出支持。

## HTTP 入口

以下动作使用 `POST /api/yunstep/<动作>` 和 `Content-Type: application/json`，`document` 是完整输入文档。错误以 `error`、`message`、`location` 返回。

| 动作 | 请求字段 | 返回 |
|---|---|---|
| `plan` | `document` | 关系定义、正负依赖、层成员与规则 |
| `execute` | `document`，可选 `limit` | 运行句柄、计划、内容指纹、轮次与资源计数 |
| `relation` | `run`, `relation`，可选 `offset`, `size` | 有序结果页与下一页位置 |
| `probe` | `run`, `relation`, `row` | 已封闭模型中的成立状态及派生轮次 |
| `proof` | `run`, `relation`, `row`，可选 `nodes` | 一条首次见证所形成的图和省略计数 |
| `patch` | `run`, `changes`，可选 `limit` | 从旧运行的原始事实形成的新运行 |
| `compare` | `left`, `right`, `relation`，可选 `maximum` | 对照关系的新增、撤去、共有及截断信息 |
| `supports` | `run`, `relation`, `row`，可选 `support_limit` | 一行的全部按包含关系最小原始事实支持及查全标志 |
| `support_compare` | `left`, `right`, `relation`，可选 `maximum`, `support_limit` | 共有行在两个方向上的支持增减，未查全行单列 |
| `receipt` | `run` | 含输入与指纹的 `yunstep-receipt:v1` 凭证 |
| `replay` | `receipt`，可选 `limit` | 独立复算成功后登记的新运行 |

单次最多接受 4 MiB JSON。可发布运行的规范化输入限 3 MiB、原始事实 12,000 行、全模型 50,000 行、每层 600 轮。候选检查默认 800,000 次，可设置上限为 2,000,000。每个参与匹配的正候选和每个被检查的负项计一次，未收敛时不给结果指纹。浏览器表格和 API 使用同一模型。服务保留最近 8 条写入成功的运行，持久交接使用凭证。
