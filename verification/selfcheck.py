"""可复现的故障注入自检。

对每一类失败，构造一个只经公开 HTTP 协议生效的故障代理，把引擎的正确响应
篡改成对应反例，再运行同一份检查逻辑，断言它报出预期的失败类别。
这样可以明确说明“每条检查能抓住哪类反例”，而不是只在正确实现上空转。
"""
from . import fixtures
from .checks import (NO_CLOSED_MODEL, RECEIPT_FAULT, WRONG_ROWS, WRONG_WITNESS, Failure,
                     check_receipt_roundtrip, check_rows, check_witnesses)
from .client import Mutator, TamperProxy
from .oracle import evaluate as oracle_evaluate


class Caught(Exception):
    def __init__(self, expected, got):
        super().__init__(f'期望 {expected}，得到 {got}')
        self.expected = expected
        self.got = got


def expect_category(expected, fn):
    try:
        fn()
    except Failure as failure:
        if failure.category != expected:
            raise Caught(expected, f'{failure.category}: {failure.detail}')
        return failure.detail
    raise Caught(expected, '检查通过了，反例没有被抓住')


def _tiny_context(client):
    document = fixtures.tiny_document()
    expected = oracle_evaluate(document)
    status, run = client.call('execute', {'document': document})
    assert status == 200
    return document, expected, run


def selfcheck(engine):
    results = []

    def run(name, expected_category, mutators, fn):
        proxy = TamperProxy(engine, mutators)
        try:
            detail = expect_category(expected_category, lambda: fn(proxy))
            results.append((name, expected_category, detail))
        finally:
            proxy.stop()

    document, expected, run_body = _tiny_context(engine)

    # 反例 1：结果里凭空多出一行（错误行；行数相同也会被逐元组集合差异抓住）
    def mut_inject_apply(request_data, status, payload):
        if payload['relation'] == 'loop' and ['z'] not in payload['rows']:
            payload = dict(payload)
            payload['rows'] = [*payload['rows'], ['z']]
            payload['total'] = payload['total'] + 1
        return status, payload

    mut_inject = Mutator(
        'inject_row', 'relation', mut_inject_apply,
        when=lambda data: data.get('relation') == 'loop',
    )
    run('注入不存在的 loop(z) 行', WRONG_ROWS, [mut_inject],
        lambda proxy: check_rows(proxy, document, expected, run_body))

    # 反例 2：抽掉一行（结果指纹也会对不上）
    mut_drop = Mutator(
        'drop_row', 'relation',
        lambda data, status, payload: (
            status,
            {**payload, 'rows': [r for r in payload['rows'] if r != ['d', 'd']],
             'total': payload['total'] - 1}
            if payload['relation'] == 'loop' else payload))
    run('抽掉 loop(d) 行', WRONG_ROWS, [mut_drop],
        lambda proxy: check_rows(proxy, document, expected, run_body))

    # 反例 3：行集合正确但公布假结果指纹
    mut_hash = Mutator(
        'fake_hash', 'execute',
        lambda data, status, payload: (status, {**payload, 'result_hash': 'f' * 64}))
    run('行全对但结果指纹造假', WRONG_ROWS, [mut_hash],
        lambda proxy: check_rows(proxy, document, expected,
                                 {**run_body, 'result_hash': 'f' * 64}))

    # 反例 4：见证引用同轮结果（违反轮次屏障）——只改 proof 响应，行保持正确
    def same_round(data, status, payload):
        for node in payload['nodes']:
            if node.get('kind') == 'rule' and node.get('supports'):
                # 把第一个规则类型正支持的轮次抬到与当前节点同轮
                for link in node['supports']:
                    child = next(n for n in payload['nodes'] if n['id'] == link['node'])
                    if child.get('kind') == 'rule' and child.get('round') is not None:
                        child['round'] = node['round']
                        return status, payload
        return status, payload

    mut_same_round = Mutator('same_round', 'proof', same_round)
    run('见证使用同轮结果', WRONG_WITNESS, [mut_same_round],
        lambda proxy: check_witnesses(proxy, document, expected, run_body))

    # 反例 5：见证引用模型中不存在的支持元组（错误连边）
    def phantom(data, status, payload):
        root = payload['nodes'][0]
        if root.get('supports'):
            target_id = root['supports'][0]['node']
            for node in payload['nodes']:
                if node['id'] == target_id:
                    node['row'] = ['ghost', 'ghost']
            for link in root['supports'][:1]:
                link['row'] = ['ghost', 'ghost']
        return status, payload

    mut_phantom = Mutator('phantom_support', 'proof', phantom)
    run('见证连到不存在的元组', WRONG_WITNESS, [mut_phantom],
        lambda proxy: check_witnesses(proxy, document, expected, run_body))

    # 反例 6：把缺席项抬到与当前节点同层（违反低层否定的层级屏障）
    def raise_absent(data, status, payload):
        for node in payload['nodes']:
            if node.get('absent'):
                node['absent'] = [{**item, 'stratum': node['stratum']}
                                  for item in node['absent']]
        return status, payload

    mut_raise = Mutator('raise_absent', 'proof', raise_absent)
    run('缺席项不再位于严格低层', WRONG_WITNESS, [mut_raise],
        lambda proxy: check_witnesses(proxy, document, expected, run_body))

    # 反例 7：预算耗尽却返回 200 和运行句柄（发布部分模型）
    def leak_partial(data, status, payload):
        return 200, {'run': 'a' * 32, 'result_hash': 'b' * 64}

    mut_leak = Mutator('leak_partial', 'execute', leak_partial,
                       when=lambda data: data.get('limit') == 1)
    from .checks import check_budget_exhaustion
    run('预算耗尽仍发布部分模型', NO_CLOSED_MODEL, [mut_leak],
        lambda proxy: check_budget_exhaustion(proxy))

    # 反例 8：凭证复算时输入指纹被篡改却被接受（伪造的句柄后续无法访问，
    # 检查必须先在指纹一致性处判定 RECEIPT_FAULT，而不是走到分页才报 CHECK_ERROR）
    def accept_tampered_receipt(data, status, payload):
        return 200, {'run': 'c' * 32,
                     'input_hash': data['receipt']['input_hash'],
                     'result_hash': data['receipt']['result_hash']}

    mut_replay = Mutator('accept_bad_receipt', 'replay', accept_tampered_receipt)

    def receipt_through_proxy(proxy):
        # 输入指纹被改成全 0；诚实的复算应返回 input_mismatch
        document_local, expected_local, run_local = _tiny_context(engine)
        status, receipt = proxy.call('receipt', {'run': run_local['run']})
        assert status == 200
        tampered = dict(receipt)
        tampered['input_hash'] = '0' * 64
        status, body = proxy.call('replay', {'receipt': tampered})
        if status == 200:
            raise Failure(RECEIPT_FAULT, f'篡改凭证被接受: {body}')
        if body.get('error') != 'input_mismatch':
            raise Failure(RECEIPT_FAULT, f'应拒绝为 input_mismatch，实际: {body}')
        check_receipt_roundtrip(proxy, document_local, expected_local, run_local)

    run('接受输入指纹不符的凭证', RECEIPT_FAULT, [mut_replay], receipt_through_proxy)

    return results
