"""候选访问策略的可重跑测量与语义对照工具（技术决策记录的证据脚本）。

三种候选访问方案在同一套轮次屏障、delta、首次见证逻辑下对照：

- fixed    ：仓库现行实现的等价物——规则体声明顺序 + 对有序全关系做嵌套
             扫描，每扫过一行正候选或检查一个负项计一次 Meter。报告直接
             调用 yunstep.fixpoint.evaluate，数字就是 execute 接口返回的
             work / rounds。
- lookup   ：方案 B「按已绑定字段查找」。保持规则体顺序不变，对每个正文字
             中已绑定（或常量）的相等列使用排序哈希索引，索引返回的行仍按
             字典序，保证遍历子序列与全扫描一致。计费采用探针 1 次 +
             每条返回候选 1 次（负项仍 1 次），见 ADR 对计费含义的讨论。
- adaptive ：方案 C「随轮次调整」。每轮、每条规则用精确的计费事件干跑估计
             所有正文字排列的代价，选最小者（平局保留原声明顺序），再用
             lookup 的索引执行；选择日志写入 JSON 的 adaptive_orders。
- reordered：诊断列，把每条规则的正文字顺序整体反转后固定执行，用于证明
             「只要改变遍历顺序，/proof 的首次见证序列化就可能变化」，
             不是推荐方案。

子命令：
  report    跑全部布局 × 策略，打印 Markdown 表并写 JSON 指标。
  parity    断言 lookup 与现行引擎的结果指纹、逐行首次见证完全一致；
            adaptive/reordered 只报告差异（用于评估顺序风险）。
  snapshot  经真实 HTTP 入口（execute/probe/proof/compare/receipt/replay）
            抓取见证基线；--check 用已保存基线核对当前代码的可观察语义。

示例：
  python3 -m examples.access_lab report
  python3 -m examples.access_lab parity
  python3 -m examples.access_lab snapshot
  python3 -m examples.access_lab snapshot --check docs/decisions/assets/witness-snapshot-baseline.json
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
import threading
import urllib.request
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(REPO_ROOT))

from examples.labs import workload  # noqa: E402
from yunstep.budget import DEFAULT_LIMIT, MAX_STAGE_ROUNDS, Meter  # noqa: E402
from yunstep.binding import extend, project  # noqa: E402
from yunstep.contracts import Variable  # noqa: E402
from yunstep.document import parse  # noqa: E402
from yunstep.errors import Problem  # noqa: E402
from yunstep.fingerprints import result_identity  # noqa: E402
from yunstep.fixpoint import evaluate as production_evaluate  # noqa: E402
from yunstep.httpd import server  # noqa: E402
from yunstep.planning import compile_program  # noqa: E402
from yunstep.witness import Reference, Witness  # noqa: E402

DEFAULT_LAYOUTS = ("propagation", "chain", "fan", "star", "bush", "diamond")
ASSETS_DIR = REPO_ROOT / "docs" / "decisions" / "assets"
METRICS_PATH = ASSETS_DIR / "access-metrics.json"
SNAPSHOT_PATH = ASSETS_DIR / "witness-snapshot-baseline.json"

# 每个布局在 HTTP 见证快照中要追踪的哨兵行（均为类型正确的行）。
SENTINELS = {
    "propagation": {
        "proof": [["emits", ["ridge", "sync"]]],
        "probe": [["emits", ["ridge", "sync"]], ["emits", ["cold", "sync"]]],
    },
    "chain": {
        "proof": [["emits", ["n023", "timing"]]],
        "probe": [["emits", ["n000", "timing"]], ["emits", ["n023", "timing"]],
                  ["emits", ["n999", "timing"]]],
    },
    "fan": {
        "proof": [["emits", ["tip", "timing"]]],
        "probe": [["emits", ["hub", "timing"]], ["emits", ["tip", "timing"]],
                  ["emits", ["fan000", "timing"]]],
    },
    "star": {
        "proof": [["emits", ["tip023", "timing"]]],
        "probe": [["emits", ["tip000", "timing"]], ["emits", ["tip023", "timing"]]],
    },
    "bush": {
        "proof": [["emits", ["k0071", "timing"]]],
        "probe": [["emits", ["b000", "timing"]], ["emits", ["k0071", "timing"]],
                  ["emits", ["zzz", "timing"]]],
    },
    "diamond": {
        "proof": [["emits", ["m", "timing"]], ["emits", ["c019", "timing"]]],
        "probe": [["emits", ["a0", "timing"]], ["emits", ["m", "timing"]],
                  ["emits", ["c019", "timing"]]],
    },
}


# ---------------------------------------------------------------------------
# 策略引擎
# ---------------------------------------------------------------------------

class LabMeter(Meter):
    """Meter + 分类计数；扣费点与 yunstep.join 的 Meter.spend 完全一致。"""

    def __init__(self, limit):
        super().__init__(limit)
        self.counts = {"scan_row": 0, "probe": 0, "index_row": 0, "neg": 0}
        self.rule_counts: dict[str, dict[str, int]] = {}
        self.used_indexes: set[tuple[str, int]] = set()

    def charge(self, where, kind):
        self.counts[kind] += 1
        bucket = self.rule_counts.setdefault(where, {})
        bucket[kind] = bucket.get(kind, 0) + 1
        self.spend(where)


def build_indexes(program, rows):
    """为每个关系的每一列建排序哈希索引，返回 (indexes, 插入条目总数)。"""
    indexes = {}
    entries = 0
    for rel, relation in program.relations.items():
        for col, (_, _kind) in enumerate(relation.columns):
            bucket: dict = {}
            for row in rows.get(rel, ()):  # rows 是 set，顺序无关
                bucket.setdefault(row[col], []).append(row)
                entries += 1
            for values in bucket.values():
                values.sort()
            indexes[(rel, col)] = bucket
    return indexes, entries


def bound_key(atom, bindings):
    """第一个已绑定变量列或常量列 -> (列号, 键值)；无可用键返回 None。"""
    for col, term in enumerate(atom.terms):
        if isinstance(term, Variable):
            if term.name in bindings:
                return col, bindings[term.name]
        else:
            return col, term
    return None


def access_rows(atom, bindings, rows, indexes, meter, rule_name):
    """按当前绑定访问一个正文字，产出 (扩展绑定, 行, Reference)，并计费。"""
    key = bound_key(atom, bindings)
    if key is not None and (atom.relation, key[0]) in indexes:
        col, value = key
        meter.used_indexes.add((atom.relation, col))
        meter.charge(rule_name, "probe")
        for row in indexes[(atom.relation, col)].get(value, ()):
            meter.charge(rule_name, "index_row")
            extension = extend(atom.terms, row, bindings)
            if extension is not None:
                yield extension, row, Reference(atom.relation, row)
        return
    # 驱动文字或没有可用索引：与现行实现相同的有序全扫描。
    for row in sorted(rows[atom.relation]):
        meter.charge(rule_name, "scan_row")
        extension = extend(atom.terms, row, bindings)
        if extension is not None:
            yield extension, row, Reference(atom.relation, row)


def join_with_order(rule, order, rows, indexes, meter):
    """按给定正文字排列做深度优先嵌套连接；负体在叶节点按原逻辑核实。"""
    positives = tuple(atom for atom in rule.body if not atom.negative)
    negatives = tuple(atom for atom in rule.body if atom.negative)
    atoms = [positives[i] for i in order]

    def rec(level, bindings, positive_refs):
        if level < len(atoms):
            atom = atoms[level]
            for extension, _row, ref in access_rows(atom, bindings, rows, indexes,
                                                    meter, rule.name):
                yield from rec(level + 1, extension, (*positive_refs, ref))
            return
        absent = []
        for atom in negatives:
            projected = project(atom.terms, bindings)
            meter.charge(rule.name, "neg")
            if projected in rows[atom.relation]:
                return
            absent.append(Reference(atom.relation, projected))
        yield project(rule.head.terms, bindings), positive_refs, tuple(absent)

    yield from rec(0, {}, ())


def plan_cost(rule, order, rows, indexes):
    """干跑一个排列的计费事件数（与 join_with_order 的计费口径一致）。"""
    positives = tuple(atom for atom in rule.body if not atom.negative)
    negatives = tuple(atom for atom in rule.body if atom.negative)
    atoms = [positives[i] for i in order]
    total = 0

    def access_extensions(atom, bindings):
        nonlocal total
        key = bound_key(atom, bindings)
        if key is not None and (atom.relation, key[0]) in indexes:
            col, value = key
            total += 1  # probe
            for row in indexes[(atom.relation, col)].get(value, ()):
                total += 1  # index_row
                extension = extend(atom.terms, row, bindings)
                if extension is not None:
                    yield extension
        else:
            for row in sorted(rows[atom.relation]):
                total += 1  # scan_row
                extension = extend(atom.terms, row, bindings)
                if extension is not None:
                    yield extension

    def rec(level, bindings):
        if level == len(atoms):
            for atom in negatives:
                project(atom.terms, bindings)
                total += 1
            return
        for extension in access_extensions(atoms[level], bindings):
            rec(level + 1, extension)

    rec(0, {})
    return total


def choose_order(rule, rows, indexes):
    """代价最小的排列；严格小于才替换，故平局保留原声明顺序。"""
    positives = tuple(atom for atom in rule.body if not atom.negative)
    if len(positives) <= 1:
        return tuple(range(len(positives)))
    best_order = tuple(range(len(positives)))
    best_cost = plan_cost(rule, best_order, rows, indexes)
    for perm in itertools.permutations(range(len(positives))):
        cost = plan_cost(rule, perm, rows, indexes)
        if cost < best_cost:
            best_cost, best_order = cost, perm
    return best_order


def evaluate_strategy(plan, mode, limit=DEFAULT_LIMIT):
    """复刻 yunstep.fixpoint.evaluate 的轮次屏障/delta/首见证，仅替换候选策略。"""
    if mode not in ("lookup", "adaptive", "reordered"):
        raise ValueError(mode)
    meter = LabMeter(limit)
    rows = {name: set(plan.program.facts.get(name, ())) for name in plan.program.relations}
    witnesses = {name: {} for name in rows}
    journal = []
    orders_log = []
    build_entries_total = 0
    build_calls = 0
    insertions_total = 0

    for stage in plan.stages:
        if not stage.rules:
            continue
        for round_index in range(1, MAX_STAGE_ROUNDS + 1):
            before = meter.work
            delta = {}
            indexes, entries = build_indexes(plan.program, rows)
            build_entries_total += entries
            build_calls += 1
            for rule in stage.rules:
                positives = tuple(atom for atom in rule.body if not atom.negative)
                if mode == "lookup":
                    order = tuple(range(len(positives)))
                elif mode == "adaptive":
                    order = choose_order(rule, rows, indexes)
                    if len(positives) > 1:
                        orders_log.append({"stratum": stage.index, "round": round_index,
                                            "rule": rule.name, "order": list(order)})
                else:  # reordered：诊断性整体反转
                    order = tuple(reversed(range(len(positives))))
                head = rule.head.relation
                for row, positive, absent in join_with_order(
                        rule, order, rows, indexes, meter):
                    if row in rows[head] or (head, row) in delta:
                        continue
                    delta[head, row] = Witness(rule.name, stage.index, round_index,
                                              positive, absent)
            additions = {}
            for (name, row), witness in delta.items():
                rows[name].add(row)
                witnesses[name][row] = witness
                additions[name] = additions.get(name, 0) + 1
                insertions_total += 1
            journal.append({"stratum": stage.index, "round": round_index,
                             "added": additions, "work": meter.work - before})
            if not delta:
                break
        else:
            raise Problem("round_limit", "达到单层轮次上限，计算未收敛", str(stage.index))

    model_rows = {name: frozenset(values) for name, values in rows.items()}
    fake_model = SimpleNamespace(plan=plan, rows=model_rows)
    return {
        "mode": mode,
        "work": meter.work,
        "counts": dict(meter.counts),
        "rule_counts": meter.rule_counts,
        "used_indexes": sorted(f"{rel}.{plan.program.relations[rel].columns[col][0]}"
                                for rel, col in meter.used_indexes),
        "index_build_entries_total": build_entries_total,
        "index_build_calls": build_calls,
        "row_insertions_total": insertions_total,
        "journal": journal,
        "orders": orders_log,
        "witnesses": witnesses,
        "rows": model_rows,
        "result_hash": result_identity(fake_model),
    }


# ---------------------------------------------------------------------------
# 对照
# ---------------------------------------------------------------------------

def witness_diffs(production_model, candidate):
    """逐行比较首次见证；返回统计与样例。"""
    exact = True
    struct_drift = 0      # 规则/轮次/缺席证据变化
    order_drift = 0       # 仅 positive Reference 顺序变化
    support_drift = 0     # 支持的 Reference 集合变化
    examples = []
    prod_w = production_model.witnesses
    cand_w = candidate["witnesses"]
    for relation, prod_map in prod_w.items():
        cand_map = cand_w[relation]
        if set(prod_map) != set(cand_map):
            struct_drift += 1
            exact = False
            continue
        for row, pw in prod_map.items():
            cw = cand_map[row]
            if (pw.rule, pw.round, pw.absent) != (cw.rule, cw.round, cw.absent):
                struct_drift += 1
                exact = False
            if pw.positive != cw.positive:
                order_drift += 1
                exact = False  # 见证元组的遍历顺序也是 /proof 的可观察序列化
                if set(pw.positive) != set(cw.positive):
                    support_drift += 1
                if len(examples) < 4:
                    examples.append({
                        "relation": relation, "row": list(row),
                        "base_positive": [list(r) for r in
                                          ((x.relation, x.row) for x in pw.positive)],
                        "candidate_positive": [list(r) for r in
                                               ((x.relation, x.row) for x in cw.positive)],
                        "base_round": pw.round, "candidate_round": cw.round,
                    })
    return {"witness_exact": exact, "struct_drift_relations": struct_drift,
            "order_drift_rows": order_drift, "support_drift_rows": support_drift,
            "examples": examples}


def run_layout(name, width):
    document = workload(name, width) if name != "propagation" else workload("propagation")
    program = parse(document)
    plan = compile_program(program)
    production = production_evaluate(plan)
    candidates = {mode: evaluate_strategy(plan, mode)
                  for mode in ("lookup", "adaptive", "reordered")}
    parity = {mode: {
        "result_hash_same": candidates[mode]["result_hash"] == result_identity(production),
        **witness_diffs(production, candidates[mode]),
    } for mode in candidates}
    edges = len(document["facts"]["path"]) if "path" in document["facts"] else None
    stations = len(document["facts"]["station"]) if "station" in document["facts"] else None
    return {
        "layout": name,
        "width_arg": width,
        "path_edges": edges,
        "station_rows": stations,
        "production": {
            "work": production.work,
            "rounds": len(production.rounds),
            "result_hash": result_identity(production),
            "per_round": [{"stratum": j["stratum"], "round": j["round"],
                           "work": j["work"], "added": j["added"]}
                          for j in production.rounds],
            "relation_counts": {n: len(production.rows[n]) for n in production.rows},
        },
        "strategies": {mode: {
            "work": c["work"],
            "work_rows_only_billing": (c["counts"]["scan_row"] + c["counts"]["index_row"]
                                       + c["counts"]["neg"]),
            "counts": c["counts"], "rule_counts": c["rule_counts"],
            "used_indexes": c["used_indexes"],
            "index_build_entries_total": c["index_build_entries_total"],
            "index_build_calls": c["index_build_calls"],
            "row_insertions_total": c["row_insertions_total"],
            "rounds": len(c["journal"]),
            "per_round": [{"stratum": j["stratum"], "round": j["round"],
                           "work": j["work"], "added": j["added"]}
                          for j in c["journal"]],
            "orders": c["orders"],
            "result_hash": c["result_hash"],
        } for mode, c in candidates.items()},
        "parity": parity,
        "_document": document,  # 供 snapshot/复用；写 JSON 前剔除
    }


# ---------------------------------------------------------------------------
# report / parity
# ---------------------------------------------------------------------------

def markdown_report(records):
    lines = ["# 候选访问策略实测（由 `python3 -m examples.access_lab report` 生成）", ""]
    lines.append("计费口径：fixed 为现行引擎每扫过一行/每个负项计 1；"
                 "lookup/adaptive 为探针 1 + 每条索引返回候选 1 + 负项 1。")
    lines.append("")
    lines.append("## 总工作量与轮次")
    lines.append("")
    lines.append("| 布局 | 边 | 站点 | fixed work | fixed 轮次 | lookup work | "
                 "lookup/fixed | adaptive work | adaptive/fixed | reordered work |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in records:
        p = r["production"]
        lk = r["strategies"]["lookup"]["work"]
        ad = r["strategies"]["adaptive"]["work"]
        ro = r["strategies"]["reordered"]["work"]
        lines.append(f"| {r['layout']} | {r['path_edges']} | {r['station_rows']} | "
                     f"{p['work']} | {p['rounds']} | {lk} | {lk / p['work']:.3f} | "
                     f"{ad} | {ad / p['work']:.3f} | {ro} |")
    lines.append("")
    lines.append("## 语义与首次见证对照（相对现行 fixed 引擎）")
    lines.append("")
    lines.append("| 布局 | 策略 | 结果指纹一致 | 见证完全一致 | 仅 support 顺序漂移行 | "
                 "support 集合漂移行 | 轮次/规则/缺席漂移 |")
    lines.append("|---|---|:---:|:---:|---:|---:|---:|")
    for r in records:
        for mode in ("lookup", "adaptive", "reordered"):
            q = r["parity"][mode]
            lines.append(f"| {r['layout']} | {mode} | {q['result_hash_same']} | "
                         f"{q['witness_exact']} | {q['order_drift_rows']} | "
                         f"{q['support_drift_rows']} | {q['struct_drift_relations']} |")
    lines.append("")
    lines.append("## lookup 计费分类与索引维护")
    lines.append("")
    lines.append("| 布局 | scan_row | probe | index_row | neg | 使用的索引列 | "
                 "每轮重建条目合计 | 轮次数 | 期间新增行 |")
    lines.append("|---|---:|---:|---:|---:|---|---:|---:|---:|")
    for r in records:
        s = r["strategies"]["lookup"]
        c = s["counts"]
        lines.append(f"| {r['layout']} | {c['scan_row']} | {c['probe']} | "
                     f"{c['index_row']} | {c['neg']} | `{'`, `'.join(s['used_indexes'])}` | "
                     f"{s['index_build_entries_total']} | {s['index_build_calls']} | "
                     f"{s['row_insertions_total']} |")
    lines.append("")
    lines.append("## adaptive 选择的非原序排列（仅列翻转）")
    lines.append("")
    flipped = False
    for r in records:
        for entry in r["strategies"]["adaptive"]["orders"]:
            identity = list(range(len(entry["order"])))
            if entry["order"] != identity:
                flipped = True
                lines.append(f"- {r['layout']} 层{entry['stratum']} 第{entry['round']}轮 "
                             f"{entry['rule']} -> {entry['order']}")
    if not flipped:
        lines.append("- （所有轮次均保留原顺序）")
    lines.append("")
    return "\n".join(lines)


def cmd_report(args):
    layouts = [x.strip() for x in args.layouts.split(",") if x.strip()]
    widths = [int(x) for x in args.widths.split(",")] if args.widths else [args.width]
    records = []
    for width in widths:
        for name in layouts:
            if name == "propagation" and width != args.width and args.widths:
                continue  # propagation 与宽度无关，扫描只跑一次
            records.append(run_layout(name, width))
    markdown = markdown_report(records)
    print(markdown)
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = {"tool": "examples.access_lab", "widths": widths,
                   "layouts": layouts,
                   "note": "work 为各策略自己计费口径下的 Meter 累计；"
                           "fixed 即 yunstep.fixpoint.evaluate 现行数字。",
                   "records": [{k: v for k, v in r.items() if not k.startswith("_")}
                               for r in records]}
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
                       encoding="utf-8")
        print(f"\n[access_lab] 指标 JSON 已写入 {out}", file=sys.stderr)
    return 0


def cmd_parity(args):
    failures = []
    for name in DEFAULT_LAYOUTS:
        r = run_layout(name, args.width)
        for mode in ("lookup", "adaptive", "reordered"):
            q = r["parity"][mode]
            print(f"[{name:12s}] {mode:9s} hash_same={q['result_hash_same']} "
                  f"witness_exact={q['witness_exact']} order_drift={q['order_drift_rows']} "
                  f"support_drift={q['support_drift_rows']}")
        if not r["parity"]["lookup"]["result_hash_same"]:
            failures.append(f"{name}: lookup 结果指纹不一致")
        if not r["parity"]["lookup"]["witness_exact"]:
            failures.append(f"{name}: lookup 首次见证不一致")
        for mode in ("adaptive", "reordered"):
            if not r["parity"][mode]["result_hash_same"]:
                failures.append(f"{name}: {mode} 结果指纹不一致")
    if failures:
        print("\nPARITY FAIL:")
        for f in failures:
            print(" -", f)
        return 1
    print("\nPARITY OK: lookup 与现行引擎在全部布局上结果指纹与首次见证完全一致；"
          "adaptive/reordered 的顺序漂移见 report JSON。")
    return 0


# ---------------------------------------------------------------------------
# HTTP 见证快照（走真实 /api/yunstep 入口）
# ---------------------------------------------------------------------------

class HttpDesk:
    def __init__(self, port):
        self.url = f"http://127.0.0.1:{port}"

    def call(self, action, **data):
        request = urllib.request.Request(
            f"{self.url}/api/yunstep/{action}",
            json.dumps(data).encode("utf-8"),
            {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.load(response)


def capture_snapshot():
    snapshot = {"tool": "examples.access_lab.snapshot", "layouts": {}}
    with server("127.0.0.1", 0) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        desk = HttpDesk(httpd.server_port)
        try:
            for name in DEFAULT_LAYOUTS:
                width = 24
                document = workload(name, width) if name != "propagation" \
                    else workload("propagation")
                run = desk.call("execute", document=document)
                run_key = run["run"]
                entry = {"input_hash": run["input_hash"], "result_hash": run["result_hash"],
                         "work": run["work"], "rounds": len(run["rounds"]),
                         "probes": {}, "proofs": {}, "compare_self": None,
                         "receipt_replay_hash": None}
                for relation, row in SENTINELS[name]["probe"]:
                    probe = desk.call("probe", run=run_key, relation=relation, row=row)
                    entry["probes"][f"{relation}:{json.dumps(row, ensure_ascii=False)}"] = {
                        "present": probe["present"], "round": probe["round"],
                        "stratum": probe["stratum"]}
                for relation, row in SENTINELS[name]["proof"]:
                    proof = desk.call("proof", run=run_key, relation=relation, row=row)
                    # 只保留语义内容；node id 由遍历顺序决定，正是要对照的部分。
                    entry["proofs"][f"{relation}:{json.dumps(row, ensure_ascii=False)}"] = {
                        "root": proof["root"], "nodes": proof["nodes"],
                        "truncated": proof["truncated"], "omitted": proof["omitted"]}
                compare = desk.call("compare", left=run_key, right=run_key,
                                    relation="emits", maximum=300)
                entry["compare_self"] = {k: compare[k] for k in (
                    "added_count", "removed_count", "shared_count", "truncated")}
                receipt = desk.call("receipt", run=run_key)
                # 在第二个全新服务上独立复算凭证（与 examples.desk_walk.replay 同路径）。
                with server("127.0.0.1", 0) as fresh:
                    fresh_thread = threading.Thread(target=fresh.serve_forever, daemon=True)
                    fresh_thread.start()
                    try:
                        receiver = HttpDesk(fresh.server_port)
                        replayed = receiver.call("replay", receipt=receipt)
                        entry["receipt_replay_hash"] = replayed["result_hash"]
                    finally:
                        fresh.shutdown()
                        fresh_thread.join()
                snapshot["layouts"][name] = entry
        finally:
            httpd.shutdown()
            thread.join()
    return snapshot


SEMANTIC_FIELDS = ("input_hash", "result_hash", "probes", "proofs",
                   "compare_self", "receipt_replay_hash")


def cmd_snapshot(args):
    if args.check:
        baseline = json.loads(Path(args.check).read_text(encoding="utf-8"))
        current = capture_snapshot()
        diffs = []
        for name, base_entry in baseline["layouts"].items():
            cur_entry = current["layouts"].get(name)
            if cur_entry is None:
                diffs.append(f"{name}: 当前快照缺少该布局")
                continue
            for field in SEMANTIC_FIELDS:
                if base_entry.get(field) != cur_entry.get(field):
                    diffs.append(f"{name}: 语义字段 {field} 发生变化")
                    if field in ("probes", "result_hash", "receipt_replay_hash"):
                        diffs.append(f"  baseline={json.dumps(base_entry.get(field), ensure_ascii=False)[:400]}")
                        diffs.append(f"  current ={json.dumps(cur_entry.get(field), ensure_ascii=False)[:400]}")
                    elif field == "proofs":
                        for key, bp in base_entry["proofs"].items():
                            cp = cur_entry["proofs"].get(key)
                            if cp != bp:
                                diffs.append(f"  proof {key} 变化")
                                diffs.append("  base root supports=" + json.dumps(
                                    bp["nodes"][0].get("supports"), ensure_ascii=False))
                                diffs.append("  curr root supports=" + json.dumps(
                                    (cp or {}).get("nodes", [{}])[0].get("supports"),
                                    ensure_ascii=False))
        if diffs:
            print("SNAPSHOT CHECK FAILED:")
            for line in diffs:
                print(line)
            return 1
        print(f"SNAPSHOT CHECK OK: {len(baseline['layouts'])} 个布局的指纹、探针轮次、"
              f"完整见证图、自对照计数与凭证复算哈希均与基线一致。")
        return 0
    snapshot = capture_snapshot()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    print(f"[access_lab] 见证基线已写入 {out}（{len(snapshot['layouts'])} 个布局）")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="候选访问策略测量与语义对照")
    sub = parser.add_subparsers(dest="command", required=True)

    p_report = sub.add_parser("report", help="跑策略矩阵并输出 Markdown/JSON")
    p_report.add_argument("--width", type=int, default=24)
    p_report.add_argument("--widths", default=None, help="逗号分隔的宽度扫描，如 8,24,48,80")
    p_report.add_argument("--layouts", default=",".join(DEFAULT_LAYOUTS))
    p_report.add_argument("--json-out", default=str(METRICS_PATH))
    p_report.set_defaults(func=cmd_report)

    p_parity = sub.add_parser("parity", help="原型策略与现行引擎的语义一致性闸门")
    p_parity.add_argument("--width", type=int, default=24)
    p_parity.set_defaults(func=cmd_parity)

    p_snap = sub.add_parser("snapshot", help="经 HTTP 入口抓取/核对见证基线")
    p_snap.add_argument("--out", default=str(SNAPSHOT_PATH))
    p_snap.add_argument("--check", default=None, help="与已保存基线 JSON 核对")
    p_snap.set_defaults(func=cmd_snapshot)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
