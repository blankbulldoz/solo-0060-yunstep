# 蕴阶 · 关系推导工作台

蕴阶把有限关系、原始事实和推导规则编译成分层计划，逐轮计算最小不动点。浏览器可查结果行、追查一条成立见证、应用事实变更、对照两个运行和交接复算输入。应用独立于外部规则引擎，计算全部在 Python 标准库实现。项目分类为基础设施 / 计算引擎。

## 启动

需要 Python 3.10 或更高版本，无第三方依赖。进入项目目录运行：

```bash
python3 -m yunstep
```

在浏览器打开 `http://127.0.0.1:8360`。可以用 `--port` 指定另一端口。首页自动载入合成遥测样例。中间的 `emits` 关系显示能力传播结果，选择 `ridge` 的 `sync` 行可查看递归见证，切换到 `silent` 可看到负条件的影响。在左栏应用默认的 `offline(relay)` 变更后，选择原运行作基准，再对照当前关系。导出当前凭证并将其交给另一台本机实例，可独立核对输入和结果。

页面底部的“分支修订交接”面板用于一晚上的多人修订交接：载入内置的两条相邻分支演示包（甲侧先撤去 `source(hub,sync)` 这个 sync 递归的种子根、再原样恢复；乙侧新增 `path(hub,cold)` 接通 `cold↔dusk` 休眠循环、随后撤边，经不同事实变化回到同一份终态），可下载 `yunstep-branch-pack:v2` 文件，或导入同事发来的交接包后整批复算。复算通过后，基础运行与每个步骤都按原父子关系渲染成树，点任意步骤即把它的运行载入结果区与见证；内容相同的终点步骤（`base`、`a2`、`b2` 指纹一致）仍各有独立步骤标识和运行句柄。

## 输入与验证

`yunstep/web/propagation.json` 是完整输入，可直接通过界面导入。输入有 `relations`、`facts` 和 `rules`；规则体形如 `{"relation":"offline","terms":["?s"],"not":true}`。变量全局统一类型的范围是单条规则。负体可写在正体之前，执行仍先完成正匹配再检查缺席。`text`、`int` 和 `bool` 严格区分，正递归可收敛，包含负依赖的环会在编译阶段拒绝。详见 [PROJECT_SPEC.md](PROJECT_SPEC.md)。

```bash
python3 -m compileall -q yunstep examples
python3 -m examples.desk_walk all
python3 -m examples.branches all
python3 -m examples.labs chain --width 24 > /tmp/yunstep-chain.json
python3 -m examples.labs fan --width 24 > /tmp/yunstep-fan.json
```

`desk_walk` 在临时环回端口使用实际 HTTP 服务，分别执行 10 个公开流程，包含负依赖周期、工作量耗尽、不兼容字段和不匹配凭证等失败路径。`examples.branches` 同样走真实 HTTP，演示 v2 分支交接的构造下载、跨实例整批复算、同内容步骤分别定位、挂错父运行/批内冲突/总额度耗尽/指纹篡改的失败定位与零发布，以及 v1 凭证的旧流程回归。`labs` 输出可在界面导入的完整清单，`chain` 与 `fan` 在相同宽度具有相同边数但可达性和轮次分布不同。独立测试套件延后。

## 分支修订交接凭证（yunstep-branch-pack:v2）

v1 凭证只描述一份完整输入与一次复算；多人从同一基础运行各自修订时，v2 交接包把“一份基础运行 + 两条（或多条）相邻修订分支”装进同一个可下载文件。包内 `base` 是内嵌的 v1 凭证（完整文档与双指纹，只携带一次）；`steps` 中每个步骤只携带**实际事实变更** `changes`、`id`、`branch`、`parent`（`base` 或另一步骤 id）、`parent_input_hash` 以及生产端算出的 `input_hash`/`result_hash`；顶层 `quota` 是整份交接的总候选检查额度。

接收端 `handover-replay` 的核验顺序与保证：

1. 校验封包格式、标识唯一、指纹形状、步骤数与额度；
2. 复算基础运行并核对双指纹——它是所有分支的共同前缀根，**只编译、复算一次**；共享的中间步骤也按步骤 id 记忆化，不会重复计算；
3. 按父子拓扑逐步骤核对 `parent_input_hash`（发现**挂错父运行**，错误码 `parent_mismatch`），再用父计划执行批内变更（同一元组重复、`add` 已存在、`remove` 未登记等**批内冲突**沿用 `fact_conflict`/`invalid_input` 并定位到步骤内 `changes[i]`），随后复算并核对步骤自身双指纹；
4. 基础运行与所有唯一步骤共用一个候选计量器，累计花费超过 `quota` 即在当前步骤以 `work_limit` 失败；
5. **所有选中步骤全部通过后才一次性登记整批运行**（进入独立的交接批次索引，不挤占最近 8 条单运行保留位）；任一节点失败返回 HTTP 错误体，除 `error/message/location` 外带 `step`（失败步骤 id，基础根为 `base`），且不发布任何运行。

成功响应含每步的运行句柄与摘要（可直接复用 `relation`/`probe`/`proof`/`compare` 按原父子关系查看）、`tree` 父子顺序、`content_groups`（按输入+结果指纹归并的同内容步骤及其各自定位）与 `convergence`（各分支首步与终点的指纹对照，显式标出“中间结果曾经不同、终点内容相同且等于基础运行”）。内置演示的计量为：基础 605 + a1 400 + a2 605 + b1 1089 + b2 605 = 3304 次候选检查。旧 v1 文件的下载按钮与 `replay` 单次复算保持不变；旧 `replay` 入口遇到 `format: yunstep-branch-pack:v2` 的封包会自动分派到整批复算。

## HTTP 入口

以下动作使用 `POST /api/yunstep/<动作>` 和 `Content-Type: application/json`，`document` 是完整输入文档。错误以 `error`、`message`、`location` 返回；交接批次失败另带 `step` 字段给出失败步骤。

| 动作 | 请求字段 | 返回 |
|---|---|---|
| `plan` | `document` | 关系定义、正负依赖、层成员与规则 |
| `execute` | `document`，可选 `limit` | 运行句柄、计划、内容指纹、轮次与资源计数 |
| `relation` | `run`, `relation`，可选 `offset`, `size` | 有序结果页与下一页位置 |
| `probe` | `run`, `relation`, `row` | 已封闭模型中的成立状态及派生轮次 |
| `proof` | `run`, `relation`, `row`，可选 `nodes` | 一条首次见证所形成的图和省略计数 |
| `patch` | `run`, `changes`，可选 `limit` | 从旧运行的原始事实形成的新运行 |
| `compare` | `left`, `right`, `relation`，可选 `maximum` | 对照关系的新增、撤去、共有及截断信息 |
| `receipt` | `run` | 含输入与指纹的 `yunstep-receipt:v1` 凭证（v1 文件下载源） |
| `replay` | `receipt`，可选 `limit` | v1：独立复算成功后登记的新运行；`receipt.format` 为 v2 时等同 `handover-replay` |
| `handover`（别名 `branch-pack`） | `document`, `branches`, 可选 `quota`；或 `{"demo": true}` | 已附逐步骤指纹的 `yunstep-branch-pack:v2` 交接包（可下载） |
| `handover-replay`（别名 `branch-replay`） | `pack`，可选 `quota` | 整批核验通过后的父子树、各步运行句柄、同内容分组与收敛分析；失败返回 `step` 且零发布 |

单次最多接受 4 MiB JSON。可发布运行的规范化输入限 3 MiB、原始事实 12,000 行、全模型 50,000 行、每层 600 轮。单运行候选检查默认 800,000 次，可设置上限为 2,000,000；交接包总额度 `quota` 范围 1–20,000,000，由封包携带、接收端按累计候选检查执行。每个参与匹配的正候选和每个被检查的负项计一次，未收敛时不给结果指纹。浏览器表格和 API 使用同一模型。服务保留最近 8 条写入成功的单运行；通过核验的交接批次整批保留（最近 8 个批次），其步骤运行仍可按句柄查询，持久交接使用凭证文件。
