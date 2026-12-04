# 蕴阶 · 关系推导工作台

蕴阶把有限关系、原始事实和推导规则编译成分层计划，逐轮计算最小不动点。浏览器可查结果行、追查一条成立见证、应用事实变更、对照两个运行和交接复算输入。应用独立于外部规则引擎，计算全部在 Python 标准库实现。项目分类为基础设施 / 计算引擎。

## 启动

需要 Python 3.10 或更高版本，无第三方依赖。进入项目目录运行：

```bash
python3 -m yunstep
```

在浏览器打开 `http://127.0.0.1:8360`。可以用 `--port` 指定另一端口。首页自动载入合成遥测样例。中间的 `emits` 关系显示能力传播结果，选择 `ridge` 的 `sync` 行可查看递归见证，切换到 `silent` 可看到负条件的影响。在左栏应用默认的 `offline(relay)` 变更后，选择原运行作基准，再对照当前关系。点击「冗余计数示例」载入 `yunstep/web/redundancy.json`：`source_count` 按站点和能力统计独立源数，同一源经两条路径到达只计一次，无贡献的站点×能力组保留零值，`redundant` 由 `guards` 门槛推出；对该关系的任一结果行查看见证，可核对计了哪些源，节点额度截断后计数与源清单仍准确。导出当前凭证并将其交给另一台本机实例，可独立核对输入和结果。

## 输入与验证

`yunstep/web/propagation.json` 是完整输入，可直接通过界面导入。输入有 `relations`、`facts` 和 `rules`；规则体形如 `{"relation":"offline","terms":["?s"],"not":true}`。变量全局统一类型的范围是单条规则。负体可写在正体之前，执行仍先完成正匹配再检查缺席。`text`、`int` 和 `bool` 严格区分，正递归可收敛，包含负依赖的环会在编译阶段拒绝。可选 `measures` 段声明去重计数派生（字段 `source`、`scope`、`distinct`、`group`、`count_label`），计数边为严格边，反向喂养贡献关系的环以 `count_cycle` 拒绝并定位参与规则；规则可用 `guards`（算子 `eq`、`ne`、`lt`、`le`、`gt`、`ge`）表达门槛。详见 [PROJECT_SPEC.md](PROJECT_SPEC.md)。

```bash
python3 -m compileall -q yunstep examples
python3 -m examples.desk_walk all
python3 -m examples.labs chain --width 24 > /tmp/yunstep-chain.json
python3 -m examples.labs fan --width 24 > /tmp/yunstep-fan.json
python3 -m examples.labs redundancy > /tmp/yunstep-redundancy.json
python3 -m examples.labs sparse > /tmp/yunstep-sparse.json
```

`desk_walk` 在临时环回端口使用实际 HTTP 服务，分别执行 14 个公开流程，包含负依赖周期、计数依赖周期（直接与间接）、工作量耗尽、不兼容字段和不匹配凭证等失败路径。`labs` 输出可在界面导入的完整清单，`chain` 与 `fan` 在相同宽度具有相同边数但可达性和轮次分布不同，`sparse` 构造大量空组与少量重复路径贡献以验证单遍聚合。独立测试套件延后。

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

单次最多接受 4 MiB JSON。可发布运行的规范化输入限 3 MiB、原始事实 12,000 行、全模型 50,000 行、每层 600 轮。候选检查默认 800,000 次，可设置上限为 2,000,000。每个参与匹配的正候选和每个被检查的负项计一次，未收敛时不给结果指纹。浏览器表格和 API 使用同一模型。服务保留最近 8 条写入成功的运行，持久交接使用凭证。
