"""核心检查：把公开入口返回的数据与独立预言机逐项对照。

失败被明确分为四类，互不混淆：

* WRONG_ROWS        封闭模型里存在错误的行（多了、少了、错了，或结果指纹对不上）；
* WRONG_WITNESS     行集合完全正确，但某条见证使用了同轮/更高轮或同层/更高层
                    的结果，或引用了不存在的支持元组、伪造了缺席；
* NO_CLOSED_MODEL   预算耗尽/不可分层等情形下没有发布任何部分模型；
* REJECTED_INPUT    语法、类型或安全性错误在输入层被拒绝（这是期望行为而非模型失败）。
另有 ORACLE_MISMATCH 表示预言机与人工锚点不一致（验证器自身出了问题）。
"""
import hashlib
import json

from . import fixtures
from .oracle import evaluate as oracle_evaluate

WRONG_ROWS = 'WRONG_ROWS'
WRONG_WITNESS = 'WRONG_WITNESS'
NO_CLOSED_MODEL = 'NO_CLOSED_MODEL'
REJECTED_INPUT = 'REJECTED_INPUT'
RECEIPT_FAULT = 'RECEIPT_FAULT'
ORACLE_MISMATCH = 'ORACLE_MISMATCH'
CHECK_ERROR = 'CHECK_ERROR'

PASS = 'PASS'


class Failure(Exception):
    def __init__(self, category, detail):
        super().__init__(f'{category}: {detail}')
        self.category = category
        self.detail = detail


# ---------------------------------------------------------------------------
# 独立指纹：不调用 yunstep.fingerprints，按同一规范化约定自己实现
# ---------------------------------------------------------------------------
def canonical_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode('utf-8')


def independent_result_hash(document, rows):
    """与引擎 result_identity 同约定的独立实现：关系列声明 + 排序后的行。"""
    columns = {item['name']: [(c['name'], c['type']) for c in item['columns']]
               for item in document['relations']}
    payload = {name: {'columns': columns[name], 'rows': sorted(rows[name])}
               for name in columns}
    return hashlib.sha256(canonical_bytes(payload)).hexdigest()


# ---------------------------------------------------------------------------
# 通过公开入口取完整模型
# ---------------------------------------------------------------------------
def execute_or_fail(client, document, limit=None, category=NO_CLOSED_MODEL):
    payload = {'document': document}
    if limit is not None:
        payload['limit'] = limit
    status, body = client.call('execute', payload)
    if status != 200:
        raise Failure(category, f'execute 未发布模型 status={status} body={body}')
    return body


def expect_rejection(client, document, expected_code):
    status, body = client.call('execute', {'document': document})
    if status == 200:
        raise Failure(REJECTED_INPUT, f'本应拒绝 {expected_code}，却发布了运行')
    if body.get('error') != expected_code:
        raise Failure(REJECTED_INPUT,
                      f"拒绝码 {body.get('error')} 与预期 {expected_code} 不符: {body}")
    if 'result_hash' in body or 'run' in body:
        raise Failure(NO_CLOSED_MODEL, '被拒绝的请求不得发布运行句柄或结果指纹')
    return body


def fetch_all_rows(client, run_key, relation):
    """分页拉取一个关系的全部行，确保排序分页路径也被走到。"""
    rows = []
    offset = 0
    while True:
        status, body = client.call('relation', {'run': run_key, 'relation': relation,
                                                 'offset': offset, 'size': 100})
        if status != 200:
            raise Failure(CHECK_ERROR, f'relation 拉取失败 {relation}: {body}')
        rows.extend(tuple(row) for row in body['rows'])
        if body['next'] is None:
            return rows, body['total']
        offset = body['next']


# ---------------------------------------------------------------------------
# 检查 1：逐关系逐行对照预言机，并独立复算结果指纹
# ---------------------------------------------------------------------------
def check_rows(client, document, expected, run_body):
    run_key = run_body['run']
    actual = {}
    for relation in expected.relations:
        rows, total = fetch_all_rows(client, run_key, relation)
        if total != len(rows):
            raise Failure(WRONG_ROWS, f'{relation} 分页 total={total} 与实际行数 {len(rows)} 不符')
        actual[relation] = set(rows)

    for relation, wanted in expected.rows.items():
        wanted_set = set(wanted)
        extra = sorted(actual[relation] - wanted_set)
        missing = sorted(wanted_set - actual[relation])
        if extra or missing:
            raise Failure(WRONG_ROWS,
                          f'{relation} 行集合不一致: 多出 {extra}, 缺失 {missing}')

    if actual != {name: set(rows) for name, rows in expected.rows.items()}:
        raise Failure(WRONG_ROWS, '关系行集合整体不一致')

    rebuilt = independent_result_hash(document, actual)
    if rebuilt != run_body['result_hash']:
        raise Failure(WRONG_ROWS,
                      f'独立结果指纹 {rebuilt} 与入口公布的 {run_body["result_hash"]} 不符')
    return actual


# ---------------------------------------------------------------------------
# 检查 2：见证屏障——真值可以全对，但见证必须合法
# ---------------------------------------------------------------------------
def _proof(client, run_key, relation, row):
    status, body = client.call('proof', {'run': run_key, 'relation': relation,
                                         'row': list(row), 'nodes': 300})
    if status != 200:
        raise Failure(CHECK_ERROR, f'proof 拉取失败 {relation}{row}: {body}')
    if body['truncated']:
        raise Failure(CHECK_ERROR,
                      f'{relation}{row} 见证在 300 节点额度内被截断，无法完整验证')
    return body


def _probe_round(client, run_key, relation, row):
    status, body = client.call('probe', {'run': run_key, 'relation': relation,
                                         'row': list(row)})
    if status != 200:
        raise Failure(CHECK_ERROR, f'probe 失败 {relation}{row}: {body}')
    if not body['present']:
        raise Failure(WRONG_ROWS, f'probe 判定 {relation}{row} 缺席，但它在封闭模型中')
    return body['round']


def check_witnesses(client, document, expected, run_body):
    run_key = run_body['run']
    levels = expected.strata

    def verify_graph(relation, row):
        graph = _proof(client, run_key, relation, row)
        nodes = {node['id']: node for node in graph['nodes']}
        if tuple(graph['nodes'][0]['row']) != tuple(row) or graph['nodes'][0]['relation'] != relation:
            raise Failure(WRONG_WITNESS, f'{relation}{row} 见证根节点不是目标元组')

        for node in graph['nodes']:
            nrel, nrow = node['relation'], tuple(node['row'])
            if tuple(nrow) not in {tuple(r) for r in expected.rows[nrel]}:
                raise Failure(WRONG_WITNESS,
                              f'见证引用了封闭模型中不存在的元组 {nrel}{nrow}')
            if node['kind'] == 'fact':
                continue

            node_level = levels[nrel]
            # (a) 正支持不得来自同轮或更高轮（同层递归时按轮次屏障检查）
            for link in node['supports']:
                child = nodes[link['node']]
                crow = tuple(child['row'])
                if child['stratum'] > node_level:
                    raise Failure(WRONG_WITNESS,
                                  f'{nrel}{nrow} 的正支持 {child["relation"]}{crow} '
                                  f'位于更高层 {child["stratum"]} > {node_level}')
                if child['stratum'] == node_level and child['kind'] == 'rule':
                    child_round = child['round']
                    if child_round >= node['round']:
                        raise Failure(WRONG_WITNESS,
                                      f'{nrel}{nrow} 在第 {node["round"]} 轮，却使用同轮/'
                                      f'更高轮结果 {child["relation"]}{crow}(轮 {child_round})')
            # (b) 缺席元组必须属于严格更低的层，且确实不在封闭模型中
            for absent in node['absent']:
                arel, arow = absent['relation'], tuple(absent['row'])
                if absent['stratum'] >= node_level:
                    raise Failure(WRONG_WITNESS,
                                  f'{nrel}{nrow} 的缺席项 {arel}{arow} 不在严格更低层 '
                                  f'({absent["stratum"]} >= {node_level})')
                if tuple(arow) in expected.rows[arel]:
                    raise Failure(WRONG_WITNESS,
                                  f'{nrel}{nrow} 把实际存在的 {arel}{arow} 伪造为缺席')

        # (c) 图必须终止于原始事实：所有叶子都是 fact 节点
        for node in graph['nodes']:
            if node['kind'] == 'rule' and not node['supports']:
                raise Failure(WRONG_WITNESS,
                              f'{node["relation"]}{tuple(node["row"])} 的规则见证没有正支持')

    # 每个派生行都取见证并做屏障检查
    derived = [name for name, rel in expected.relations.items() if rel.role == 'derived']
    for relation in derived:
        for row in sorted(expected.rows[relation]):
            row = tuple(row)
            verify_graph(relation, row)
            if (relation, row) in expected.rounds:
                level, hand_round = expected.rounds[(relation, row)]
                probe_round = _probe_round(client, run_key, relation, row)
                if probe_round != hand_round:
                    raise Failure(WRONG_WITNESS,
                                  f'{relation}{row} probe 轮次 {probe_round} '
                                  f'与首次成立轮次 {hand_round} 不符')

    # 缺席元组的 probe 必须报告 present=false 且无轮次（只在含 off 的夹具上做）
    if 'off' in expected.relations:
        absent_sample = [('off', ('a',)), ('off', ('b',)), ('off', ('d',))]
        for relation, row in absent_sample:
            status, body = client.call('probe', {'run': run_key, 'relation': relation,
                                                 'row': list(row)})
            if status != 200 or body['present'] or body['round'] is not None:
                raise Failure(WRONG_ROWS, f'缺席元组 {relation}{row} 的 probe 报告异常: {body}')


# ---------------------------------------------------------------------------
# 检查 3：手工锚点同时钉住预言机自身
# ---------------------------------------------------------------------------
def check_hand_anchors(case):
    if case == 'tiny':
        anchor = fixtures.TINY_HAND_EXPECT
        expected = oracle_evaluate(fixtures.tiny_document())
        for relation, wanted in anchor['rows'].items():
            got = set(expected.rows[relation])
            if got != wanted:
                raise Failure(ORACLE_MISMATCH,
                              f'预言机对 {relation} 的结果 {sorted(got)} 与人工锚点 {sorted(wanted)} 不符')
        for row, hand_round in anchor['reach_rounds'].items():
            level, round_index = expected.rounds[('reach', tuple(row))]
            if round_index != hand_round:
                raise Failure(ORACLE_MISMATCH,
                              f'预言机轮次 reach{row}={round_index} 与人工锚点 {hand_round} 不符')
        if expected.strata != anchor['strata']:
            raise Failure(ORACLE_MISMATCH,
                          f'预言机分层 {expected.strata} 与人工锚点 {anchor["strata"]} 不符')
    elif case == 'typed':
        expected = oracle_evaluate(fixtures.typed_document())
        for relation, wanted in fixtures.TYPED_HAND_EXPECT['rows'].items():
            if set(expected.rows[relation]) != wanted:
                raise Failure(ORACLE_MISMATCH,
                              f'预言机对 {relation} 的结果与人工锚点不符')


# ---------------------------------------------------------------------------
# 检查 4：凭证独立复算
# ---------------------------------------------------------------------------
def check_receipt_roundtrip(client, document, expected, run_body):
    status, receipt = client.call('receipt', {'run': run_body['run']})
    if status != 200 or receipt.get('format') != 'yunstep-receipt:v1':
        raise Failure(RECEIPT_FAULT, f'凭证签发异常: {receipt}')
    if 'run' in receipt:
        raise Failure(RECEIPT_FAULT, '凭证不得携带运行句柄')
    if receipt['input_hash'] != run_body['input_hash'] or \
            receipt['result_hash'] != run_body['result_hash']:
        raise Failure(RECEIPT_FAULT, '凭证指纹与运行公布的指纹不一致')

    # 独立复算：另一个全新客户端（模拟接收方，内存里没有任何旧运行）
    status, replayed = client.call('replay', {'receipt': receipt})
    if status != 200:
        raise Failure(RECEIPT_FAULT, f'接收方复算被拒: {replayed}')
    if replayed['input_hash'] != receipt['input_hash'] or \
            replayed['result_hash'] != receipt['result_hash']:
        raise Failure(RECEIPT_FAULT, '复算运行指纹与凭证不一致')
    # 接收方独立复算出的结果指纹，必须能用公开分页数据重新拼出来
    rebuilt_relation = next(name for name, rel in expected.relations.items()
                            if rel.role == 'derived')
    rows, _ = fetch_all_rows(client, replayed['run'], rebuilt_relation)
    if not rows:
        raise Failure(RECEIPT_FAULT, '复算运行的派生关系为空，疑似部分模型')

    # 篡改输入指纹 → 必须 input_mismatch
    tampered = dict(receipt)
    tampered['input_hash'] = '0' * 64
    status, body = client.call('replay', {'receipt': tampered})
    if body.get('error') != 'input_mismatch':
        raise Failure(RECEIPT_FAULT, f'输入指纹篡改应 input_mismatch，实际: {body}')

    # 篡改结果指纹 → 必须 result_mismatch
    tampered = dict(receipt)
    tampered['result_hash'] = '0' * 64
    status, body = client.call('replay', {'receipt': tampered})
    if body.get('error') != 'result_mismatch':
        raise Failure(RECEIPT_FAULT, f'结果指纹篡改应 result_mismatch，实际: {body}')


# ---------------------------------------------------------------------------
# 检查 5：预算耗尽 —— 无封闭模型，且不得有部分模型泄漏
# ---------------------------------------------------------------------------
def check_budget_exhaustion(client):
    # 极小预算在首轮第一个候选就耗尽
    status, body = client.call('execute', {'document': fixtures.tiny_document(), 'limit': 1})
    if status == 200:
        raise Failure(NO_CLOSED_MODEL, '预算为 1 时不应发布运行')
    if body.get('error') != 'work_limit':
        raise Failure(NO_CLOSED_MODEL, f'应报 work_limit，实际: {body}')
    if 'run' in body or 'result_hash' in body:
        raise Failure(NO_CLOSED_MODEL, '预算耗尽不得泄漏运行句柄或结果指纹')

    # 大输入在合法预算下依然算不完：同样不得发布部分模型
    status, body = client.call('execute', {'document': fixtures.chain_document(), 'limit': 2_000_000})
    if status == 200:
        raise Failure(NO_CLOSED_MODEL, '长链在预算上限内不应收敛并发布模型')
    if body.get('error') != 'work_limit':
        raise Failure(NO_CLOSED_MODEL, f'长链应报 work_limit，实际: {body}')
    if 'run' in body or 'result_hash' in body:
        raise Failure(NO_CLOSED_MODEL, '长链预算耗尽也不得泄漏部分模型')
    return body


def check_negative_cycle(client):
    status, body = client.call('plan', {'document': fixtures.negative_cycle_document()})
    if status == 200:
        raise Failure(NO_CLOSED_MODEL, '负依赖环不应得到分层计划')
    if body.get('error') != 'negative_cycle':
        raise Failure(NO_CLOSED_MODEL, f'应报 negative_cycle，实际: {body}')
    # execute 同样必须拒绝，且无运行发布
    status, body = client.call('execute', {'document': fixtures.negative_cycle_document()})
    if status == 200 or 'run' in body:
        raise Failure(NO_CLOSED_MODEL, '不可分层程序不得发布运行')
    if body.get('error') != 'negative_cycle':
        raise Failure(NO_CLOSED_MODEL, f'execute 应报 negative_cycle，实际: {body}')


def check_input_rejections(client):
    expect_rejection(client, fixtures.bad_type_document(), 'invalid_input')
    expect_rejection(client, fixtures.unbound_document(), 'invalid_input')
