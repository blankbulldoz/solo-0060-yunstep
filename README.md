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

`desk_walk` 在临时环回端口使用实际 HTTP 服务，分别执行 10 个公开流程，包含负依赖周期、工作量耗尽、不兼容字段和不匹配凭证等失败路径。`labs` 输出可在界面导入的完整清单，`chain` 与 `fan` 在相同宽度具有相同边数但可达性和轮次分布不同，`revision` 输出含高代价独立分量的局部修订示例。独立测试套件延后。

## 局部修订与复用

修改已保存运行的原始事实时，工作台先做影响分析：沿依赖边反向求出可能被改动的派生关系闭包及其所在层，只重算这些层，其余层整层复用旧运行的元组与首次见证，且复用层不产生候选检查、不计费。受影响层仍走与从头执行完全相同的轮次屏障循环，因此修订成功时，关系结果、每轮统计和首次见证都能与高额度从头执行逐项核对，结果指纹一致。预算在发布前耗尽会直接拒绝，不发布部分模型，旧运行保持可查看。

```bash
python3 -m examples.revision_walk
python3 -m examples.labs revision --width 1200 > /tmp/yunstep-revision.json
```

`revision_walk` 通过实际 HTTP 走查三批变化：撤去仍有替代根支撑的根、撤去让正循环启动的最后一个根、撤去低层否定事实使否定结果翻转。输入另含一片只读 `bulk_*` 关系、代价高昂且不受三批变化影响的分量：在 1,200,000 次候选检查额度下，每批修订以约 136–584 次计费完成（昂贵层 1,202 行与见证整层复用），而同一额度从头执行必然耗尽预算；高额度（2,000,000）从头执行的关系结果、首轮与首次见证会与成功修订逐项核对。`patch` 返回 `billed_work`、`baseline_work` 和 `reused`（模式、受影响层、复用层、复用行数与见证数），界面顶部据此显示实际计费与复用情况。

## HTTP 入口

以下动作使用 `POST /api/yunstep/<动作>` 和 `Content-Type: application/json`，`document` 是完整输入文档。错误以 `error`、`message`、`location` 返回。

| 动作 | 请求字段 | 返回 |
|---|---|---|
| `plan` | `document` | 关系定义、正负依赖、层成员与规则 |
| `execute` | `document`，可选 `limit` | 运行句柄、计划、内容指纹、轮次与资源计数 |
| `relation` | `run`, `relation`，可选 `offset`, `size` | 有序结果页与下一页位置 |
| `probe` | `run`, `relation`, `row` | 已封闭模型中的成立状态及派生轮次 |
| `proof` | `run`, `relation`, `row`，可选 `nodes` | 一条首次见证所形成的图和省略计数 |
| `patch` | `run`, `changes`，可选 `limit` | 从旧运行的原始事实形成的新运行；局部修订时附 `billed_work`、`baseline_work` 与 `reused` 复用报告 |
| `compare` | `left`, `right`, `relation`，可选 `maximum` | 对照关系的新增、撤去、共有及截断信息 |
| `receipt` | `run` | 含输入与指纹的 `yunstep-receipt:v1` 凭证 |
| `replay` | `receipt`，可选 `limit` | 独立复算成功后登记的新运行 |

单次最多接受 4 MiB JSON。可发布运行的规范化输入限 3 MiB、原始事实 12,000 行、全模型 50,000 行、每层 600 轮。候选检查默认 800,000 次，可设置上限为 2,000,000。每个参与匹配的正候选和每个被检查的负项计一次，未收敛时不给结果指纹。浏览器表格和 API 使用同一模型。服务保留最近 8 条写入成功的运行，持久交接使用凭证。
