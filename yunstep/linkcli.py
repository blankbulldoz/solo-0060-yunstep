"""蕴阶多单元链接命令行。

用法（仓库根目录）::

    python3 -m yunstep.linkcli contract examples/link_units/collector.json
    python3 -m yunstep.linkcli check    examples/link_units/link_good.json
    python3 -m yunstep.linkcli plan     examples/link_units/link_good.json
    python3 -m yunstep.linkcli run      examples/link_units/link_good.json
    python3 -m yunstep.linkcli flatten  examples/link_units/link_good.json -o /tmp/flat.json

失败时以结构化 JSON 输出 ``error/message/location/details`` 并返回退出码 2。
"""
import argparse
import json
import sys
from pathlib import Path

from .errors import Problem
from .fingerprints import result_identity
from .linking import (compile_link, execute_link, flatten_document,
                       link_plan_view, load_link)
from .units import check_unit_file, unit_contract_report


def _print_json(value, stream=sys.stdout):
    json.dump(value, stream, ensure_ascii=False, indent=2, sort_keys=False)
    stream.write('\n')


def _contract(args):
    report = unit_contract_report(check_unit_file(args.unit))
    _print_json(report)
    return 0


def _check(args):
    link = load_link(args.manifest)
    _print_json({'link': link.report})
    return 0


def _plan(args):
    link = load_link(args.manifest)
    plan = compile_link(link)
    _print_json(link_plan_view(link, plan))
    return 0


def _run(args):
    link = load_link(args.manifest)
    model = execute_link(link, args.limit)
    _print_json({
        'link_id': link.report['id'],
        'result_hash': result_identity(model),
        'work': model.work,
        'rounds': model.rounds,
        'relations': [{'name': name, 'count': len(rows),
                        'stratum': model.plan.levels[name]}
                       for name, rows in sorted(model.rows.items())],
    })
    return 0


def _flatten(args):
    link = load_link(args.manifest)
    document = flatten_document(link)
    text = json.dumps(document, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        Path(args.output).write_text(text, encoding='utf-8')
        print(f'已写出等价平铺单文档：{args.output}')
    else:
        sys.stdout.write(text)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog='python3 -m yunstep.linkcli',
        description='蕴阶规则单元链接工具：合约检查、链接计划、执行与平铺导出')
    sub = parser.add_subparsers(dest='command', required=True)

    p_contract = sub.add_parser('contract', help='单独检查一份规则单元合约')
    p_contract.add_argument('unit', help='单元 JSON 文件路径')
    p_contract.set_defaults(func=_contract)

    p_check = sub.add_parser('check', help='链接清单合并核对（签名/许可/映射）')
    p_check.add_argument('manifest', help='yunstep-link:v1 清单路径')
    p_check.set_defaults(func=_check)

    p_plan = sub.add_parser('plan', help='链接并编译分层计划（含跨单元来源）')
    p_plan.add_argument('manifest')
    p_plan.set_defaults(func=_plan)

    p_run = sub.add_parser('run', help='链接后直接求值并输出关系计数与指纹')
    p_run.add_argument('manifest')
    p_run.add_argument('--limit', type=int, default=800000, help='候选检查预算')
    p_run.set_defaults(func=_run)

    p_flat = sub.add_parser('flatten', help='导出等价的平铺单文档（原入口可执行）')
    p_flat.add_argument('manifest')
    p_flat.add_argument('-o', '--output', help='输出文件；缺省打印到标准输出')
    p_flat.set_defaults(func=_flatten)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Problem as problem:
        _print_json(problem.payload(), sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
