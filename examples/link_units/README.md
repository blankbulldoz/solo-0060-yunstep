# 链接单元示例：采集方 × 可达性方

这里是「蕴阶」多单元链接的可执行合约样例。两个维护方各自提交一份
`yunstep-unit:v1` 单元，再由一份 `yunstep-link:v1` 清单把它们链接起来。

## 文件

| 文件 | 维护方 | 作用 |
|---|---|---|
| `collector.json` | 采集维护方 (`collect_team`) | 私有 `node`/`raw_link`/`reported_link` 事实与采集规则；声明**公开**有序签名 `link(src:text, dst:text)`，并在 `contributors` 中明确许可 `reachability` 贡献规则 |
| `reachability.json` | 可达性维护方 (`reach_team`) | 以 `imports` 按同一顺序导入 `link`；贡献跨单元正递归闭包 `extend_path`，另有私有 `reachable`/`stale`/`blocked` 与负条件判定 |
| `reachability_cycle.json` | 同上（换规则变体） | 只把 `extend_path` 换成含负体的 `extend_blocked`，与既有 `blocked_index` 合成 `link −(not)→ blocked → link` 负环 |
| `reachability_bad_order.json` | 同上（字段次序变体） | 单元自身合约仍自洽，但导入 `link` 时列序写成 `dst,src`，链接核对在 `imports[0].columns[0]` 定位 |
| `link_good.json` | 链接清单 | 链接 `collector.json` + `reachability.json`，跨单元正递归收敛出 10 条 `link` |
| `link_cycle.json` | 链接清单 | 链接采集单元与换规则变体，编译拒绝组合负环并定位到被更换的规则 |
| `link_bad_order.json` | 链接清单 | 链接采集单元与字段次序变体，单独报告签名次序不合 |
| `link_good_flat.single.json` | 平铺单文档产物 | 由 `link_good.json` 经 `yunstep.linkcli flatten` 导出的等价普通文档（9 关系 7 规则），可直接用原入口 `python3 -m yunstep` 导入或 `POST /api/yunstep/execute`，结果指纹与链接运行一致 |

## 合约约定

- 单元顶层为 `format: "yunstep-unit:v1"`、`unit`（单元标识）、
  `maintainer: {id, name}`、`relations`、`rules`、可选 `facts` 与 `imports`。
- 单元内关系名是**私有名空间**：两份单元都可以声明名为 `node` 的关系
  （本例字段分别是 `device` 与 `label`），合并后内部名为
  `collector__node` 与 `reachability__node`，互不碰撞。
- 公开关系在声明处写 `"visibility": "public"`（可加 `public_name`），
  其 `columns` 就是公开的**有序字段签名**；导入方的 `imports[].columns`
  必须逐位一致（名称与类型、次序都相同）。
- 声明方用 `"contributors": ["reachability"]` 明确许可其他单元向该公开
  关系提交头规则；未许可的单元贡献会得到 `contribution_denied`。
- 同一公开关系的多方规则合并进一个程序，由既有分层与逐轮不动点全局
  收敛。本例 `link` 的直连行来自采集方两条规则，传递闭包来自可达方的
  `extend_path`，最终 5 个节点的链收敛出全部 10 个有序对。

## 运行

```bash
# 分别检查两边合约（各自独立通过）
python3 -m yunstep.linkcli contract examples/link_units/collector.json
python3 -m yunstep.linkcli contract examples/link_units/reachability.json

# 链接计划（含跨单元来源）与执行
python3 -m yunstep.linkcli plan examples/link_units/link_good.json
python3 -m yunstep.linkcli run  examples/link_units/link_good.json

# 三类工作台情形的完整断言演示
python3 -m examples.link_walk all

# 导出等价平铺单文档，再用原入口核对真值
python3 -m yunstep.linkcli flatten examples/link_units/link_good.json -o /tmp/flat.json
python3 -m yunstep           # 浏览器导入 /tmp/flat.json，或 POST /api/yunstep/execute
```

`examples.link_walk` 还会通过真实 HTTP 服务调用 `link-check`、
`link-plan`、`link-execute`，并用原 `execute` 入口执行平铺文档，
核对结果指纹与逐行集合完全一致。
