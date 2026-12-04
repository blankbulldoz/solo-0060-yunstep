from pathlib import Path

from .budget import DEFAULT_LIMIT
from .changes import revise
from .document import parse
from .fingerprints import input_identity, result_identity
from .fixpoint import evaluate
from .linking import (build_link, check_inline_unit, compile_link,
                      link_plan_view, load_link)
from .planning import compile_program
from .receipts import replay
from .results import summary
from .runs import Runs

REPO_ROOT = Path(__file__).resolve().parents[1]
LINK_SCENARIOS = {
    'good': 'link_good.json',
    'cycle': 'link_cycle.json',
    'order': 'link_bad_order.json',
}


class Workbench:
    def __init__(self):
        self.runs = Runs()

    def plan(self, document):
        return compile_program(parse(document)).describe()

    def execute(self, document, limit=DEFAULT_LIMIT):
        return self._evaluate(compile_program(parse(document)), limit)

    def patch(self, key, changes, limit=DEFAULT_LIMIT):
        return self._evaluate(revise(self.runs.get(key).model.plan, changes), limit)

    def recover(self, receipt, limit=DEFAULT_LIMIT):
        return self._publish(*replay(receipt, limit))

    # -- 多单元链接 -------------------------------------------------------

    def unit_check(self, unit):
        """单独核验一份规则单元的合约（不做跨单元核对）。"""
        return check_inline_unit(unit)

    def link_check(self, manifest):
        """链接多份单元：签名次序、贡献许可与合并映射，返回链接报告。"""
        return build_link(manifest).report

    def link_plan(self, manifest):
        link = build_link(manifest)
        plan = compile_link(link)
        return {'link': link.report, 'plan': link_plan_view(link, plan)}

    def link_execute(self, manifest, limit=DEFAULT_LIMIT):
        return self._publish_link(build_link(manifest), limit)

    def link_scenario(self, scenario, limit=DEFAULT_LIMIT):
        """加载随仓库分发的链接场景（文件级来源位置完整）并执行。"""
        from .errors import Problem
        name = LINK_SCENARIOS.get(scenario)
        if name is None:
            raise Problem('invalid_input',
                          f'内置链接场景须为 {sorted(LINK_SCENARIOS)}', 'scenario')
        path = REPO_ROOT / 'examples' / 'link_units' / name
        return self._publish_link(load_link(path), limit)

    def _publish_link(self, link, limit):
        plan = compile_link(link)
        input_hash = input_identity(plan.program)
        model = evaluate(plan, limit)
        result_hash = result_identity(model)
        return self._publish(model, input_hash, result_hash, extra={
            'link': link.report,
            'link_plan': link_plan_view(link, plan),
        })

    def _evaluate(self, plan, limit):
        input_hash = input_identity(plan.program)
        model = evaluate(plan, limit)
        return self._publish(model, input_hash, result_identity(model))

    def _publish(self, model, input_hash, result_hash, extra=None):
        run = self.runs.publish(model, input_hash, result_hash)
        response = {'run': run.key, 'input_hash': input_hash, 'result_hash': result_hash,
                    'plan': model.plan.describe(), **summary(model)}
        if extra:
            response.update(extra)
        return response
