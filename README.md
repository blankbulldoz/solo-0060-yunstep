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
python3 -m examples.link_walk all
python3 -m unittest tests.test_linking -v
python3 -m examples.labs chain --width 24 > /tmp/yunstep-chain.json
python3 -m examples.labs fan --width 24 > /tmp/yunstep-fan.json
```

`desk_walk` 在临时环回端口使用实际 HTTP 服务，分别执行 10 个公开流程，包含负依赖周期、工作量耗尽、不兼容字段和不匹配凭证等失败路径。`link_walk` 用同一套方式演示多维护方规则单元的链接：分别核验两边合约、跨单元正递归通过、换一条规则后组合负环、字段次序不合导入的单独定位，以及链接结果与等价平铺单文档的指纹核对。`tests.test_linking` 是链接子系统的 12 项标准库 unittest。`labs` 输出可在界面导入的完整清单，`chain` 与 `fan` 在相同宽度具有相同边数但可达性和轮次分布不同。独立测试套件（历史工作流）延后。

## 多单元链接（规则单元）

采集与可达性规则可以由两个维护方各自提交**规则单元**，再由一份链接清单合并执行。单元格式为 `yunstep-unit:v1`：顶层有 `unit`、`maintainer`、`relations`、`rules`、可选 `facts` 与 `imports`，规则与字段的写法和单文档完全一致。链接清单为 `yunstep-link:v1`，`units` 列出单元文件路径或内联单元文档。样例在 [`examples/link_units/`](examples/link_units/)，完整演示见 `python3 -m examples.link_walk all`。

合并约定：

- **私有名空间**：单元内关系名只在本单元有效，两个单元可以使用相同的私有关系名（样例中双方都声明 `node`，字段分别是 `device` 与 `label`）；合并后内部名为 `<unit>__<关系>`，计划与见证通过来源追踪回显原始名。
- **公开有序字段签名**：公开关系在声明处写 `"visibility": "public"`（可选 `public_name`），其 `columns` 按位置构成公开签名；导入方的 `imports[].columns` 必须与声明方逐位一致（字段名、类型、次序）。次序不合返回 `signature_order_mismatch`，`location` 定位到导入列（磁盘文件带行列，如 `reachability_bad_order.json:15:18`），`details` 同时给出期望签名与声明方字段位置。
- **明确许可贡献**：声明方用公开关系上的 `"contributors": ["other-unit"]` 授权其他单元提交头规则；未许可的跨单元贡献返回 `contribution_denied` 并指向该规则。
- **多方合并、全局收敛**：同一公开关系的所有规则合并进同一个程序，由既有带符号分层和逐轮不动点一起计算。样例中采集方的 `collect_direct`、`collect_reported` 与可达方的 `extend_path`（跨单元正递归）共同把公开 `link(src,dst)` 收敛为 10 条闭包行；把 `extend_path` 换成含负体的 `extend_blocked` 后，合并图出现 `link −(not)→ reachability/blocked → link` 负环，`negative_cycle` 的定位落到被更换规则 `reachability_cycle.json:73:5`，`details.cycle` 给出每条边对应的维护方规则。
- **来源可找回**：链接报告（`link.units`、`public_relations`、`mappings`、`rule_origins`）、链接计划每个层规则的 `origin`、以及 `proof`/`probe` 节点的 `origin` 与 `relation_origin`，都带单元、维护方、原始规则 ID、文件与行列路径、头字段在签名中的位置。
- **平铺等价核对**：`yunstep.linkcli flatten` 或 `Workbench`/`linking.flatten_document` 产出仅含 `relations/rules/facts` 的等价普通单文档；它走原 `plan`/`execute` 入口，与链接运行的输入指纹、结果指纹和逐关系行集合完全一致（`link_walk good` 自动核对）。原单文档入口 `python3 -m yunstep` 与既有全部动作保持不变。

命令行：

```bash
python3 -m yunstep.linkcli contract examples/link_units/collector.json   # 单边合约检查
python3 -m yunstep.linkcli check    examples/link_units/link_good.json  # 链接合并核对
python3 -m yunstep.linkcli plan     examples/link_units/link_good.json  # 带来源的分层计划
python3 -m yunstep.linkcli run      examples/link_units/link_good.json   # 链接求值
python3 -m yunstep.linkcli flatten  examples/link_units/link_good.json -o /tmp/flat.json
```

启动 `python3 -m yunstep` 后，浏览器打开 `http://127.0.0.1:8360/link` 是链接工作台页面：四个按钮分别触发「分别检查两边合约」「链接执行跨单元正递归」「换规则负环变体」「字段次序错位导入」；三个场景按钮走 `link-scenario` 直接加载仓库样例，因此报告、计划层规则标签和见证卡片都显示维护方、原始规则 ID 与 `文件:行:列` 位置。页面也支持导入或编辑任意链接清单后经 `link-execute` 执行（内联文档回显 JSON Pointer 路径）。原首页 `/` 与原有单文档流程保持不变。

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
| `receipt` | `run` | 含输入与指纹的 `yunstep-receipt:v1` 凭证 |
| `replay` | `receipt`，可选 `limit` | 独立复算成功后登记的新运行 |
| `unit-check` | `unit`（`yunstep-unit:v1` 文档） | 单个维护方单元的合约报告（声明、导入签名、规则位置、事实计数） |
| `link-check` | `manifest`（`yunstep-link:v1`） | 链接报告：单元、公开签名与许可、命名映射、规则来源；签名次序/许可错误带 `details` 定位 |
| `link-plan` | `manifest` | 链接报告 + 带每条规则来源的分层计划；组合负环返回 `negative_cycle` 与环边来源 |
| `link-execute` | `manifest`，可选 `limit` | 运行句柄、链接报告、带来源计划、指纹、层与轮次统计 |
| `link-scenario` | `scenario`（`good`/`cycle`/`order`），可选 `limit` | 直接加载 `examples/link_units/` 内置场景（文件级行列来源完整）后链接执行或返回带定位的拒绝 |

单次最多接受 4 MiB JSON。可发布运行的规范化输入限 3 MiB、原始事实 12,000 行、全模型 50,000 行、每层 600 轮。候选检查默认 800,000 次，可设置上限为 2,000,000。每个参与匹配的正候选和每个被检查的负项计一次，未收敛时不给结果指纹。浏览器表格和 API 使用同一模型。服务保留最近 8 条写入成功的运行，持久交接使用凭证。
