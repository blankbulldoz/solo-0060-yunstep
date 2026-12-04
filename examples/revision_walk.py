"""可复核的局部修订走查：三批变化、复用计费、与高额度从头执行逐项核对。

通过实际 HTTP 服务演示：
  B1 撤去仍有替代根 b 支撑的根 a —— 正循环结果保持，仅见证来源变化；
  B2 在 B1 之上撤去让正循环启动的最后一个根 b —— reach 正循环整体消失；
  B3 从基线撤去低层否定事实 blocked(d) —— 低层否定结果 live/dead 翻转。
输入还含一片代价高昂且只读 bulk_* 关系的分量，三批变化都不触及它，
因此相同小额度下修订成功，而从头执行在该额度耗尽预算。
"""
import argparse
import json
from copy import deepcopy
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from examples.labs import revision
from yunstep.httpd import server

# 小到足以让从头执行失败、又足以让任何一批局部修订完成的额度。
SMALL_BUDGET = 1_200_000
HIGH_BUDGET = 2_000_000


class Desk:
    def __init__(self, port):
        self.url = f'http://127.0.0.1:{port}'
        self.document = revision()

    def call(self, action, **data):
        request = Request(f'{self.url}/api/yunstep/{action}', json.dumps(data).encode(),
                          {'Content-Type': 'application/json'})
        with urlopen(request, timeout=10) as response:
            return json.load(response)

    def expect(self, code, action, **data):
        try:
            self.call(action, **data)
        except HTTPError as error:
            payload = json.load(error)
            assert payload['error'] == code, payload
            return payload
        raise AssertionError(f'{action} 应拒绝 {code}')


def apply_changes(document, changes):
    out = deepcopy(document)
    for change in changes:
        facts = out['facts'].setdefault(change['relation'], [])
        if change['op'] == 'add' and change['row'] not in facts:
            facts.append(change['row'])
        elif change['op'] == 'remove' and change['row'] in facts:
            facts.remove(change['row'])
    return out


def relation_rows(desk, run_key, name):
    rows = []
    offset = 0
    while True:
        page = desk.call('relation', run=run_key, relation=name, offset=offset, size=100)
        rows.extend(tuple(row) for row in page['rows'])
        if page['next'] is None:
            return sorted(rows)
        offset = page['next']


def all_witnesses(desk, run_key, document):
    graphs = {}
    for relation in document['relations']:
        if relation['role'] != 'derived':
            continue
        name = relation['name']
        for row in relation_rows(desk, run_key, name):
            graphs[(name, tuple(row))] = desk.call('proof', run=run_key, relation=name,
                                                   row=list(row), nodes=300)
    return graphs


def witness_signature(graphs):
    """只保留可与另一运行逐项核对的首次见证要素（规则、轮次、正行、缺席）。"""
    signature = {}
    for key, graph in graphs.items():
        root = next(node for node in graph['nodes'] if node['id'] == graph['root'])
        signature[key] = json.dumps(
            {'rule': root.get('rule'), 'round': root.get('round'),
             'supports': sorted((link['relation'], tuple(link['row']))
                                for link in root.get('supports', [])),
             'absent': sorted((item['relation'], tuple(item['row']))
                              for item in root.get('absent', []))},
            ensure_ascii=False, sort_keys=True)
    return signature


def cross_check(desk, label, revised_run, revised_document, expected_semantics):
    # 高额度从头执行同一修订后输入，作为逐项核对的权威参照。
    full = desk.call('execute', document=revised_document, limit=HIGH_BUDGET)
    assert full['result_hash'] == revised_run['result_hash'], (label, '结果指纹不一致')

    relation_mismatch = []
    for relation in revised_document['relations']:
        name = relation['name']
        left = relation_rows(desk, revised_run['run'], name)
        right = relation_rows(desk, full['run'], name)
        if left != right:
            relation_mismatch.append(name)
    assert not relation_mismatch, (label, '关系结果不一致', relation_mismatch)

    left_sig = witness_signature(all_witnesses(desk, revised_run['run'], revised_document))
    right_sig = witness_signature(all_witnesses(desk, full['run'], revised_document))
    assert left_sig == right_sig, (label, '首次见证逐项核对失败')

    # 首轮（轮次统计）逐项核对：只比较实际重算层的轮次。
    reused = set(revised_run['reused']['reused_strata'])
    left_rounds = [r for r in revised_run['rounds'] if r['stratum'] not in reused]
    right_rounds = [r for r in full['rounds'] if r['stratum'] not in reused]
    assert left_rounds == right_rounds, (label, '首轮统计不一致')

    for name, expected in expected_semantics.items():
        actual = relation_rows(desk, revised_run['run'], name)
        assert actual == sorted(expected), (label, name, actual, expected)
    return full


def walk(desk):
    report = {'budget_small': SMALL_BUDGET, 'budget_high': HIGH_BUDGET, 'batches': []}
    base = desk.call('execute', document=desk.document, limit=HIGH_BUDGET)
    report['baseline'] = {'run': base['run'], 'work': base['work'],
                          'result_hash': base['result_hash'],
                          'bulk_rows': next(r['count'] for r in base['relations']
                                            if r['name'] == 'bulk_reach')}
    assert base['work'] > SMALL_BUDGET

    batches = [
        ('B1', '撤去仍有替代根 b 支撑的根 root(a)',
         [{'op': 'remove', 'relation': 'root', 'row': ['a']}],
         {'reach': [('b', 'b'), ('b', 'c')],
          'reached': [('b',), ('c',)],
          'dead': [('a',), ('d',), ('e',)]}),
        ('B2', '在 B1 之上再撤去启动正循环的最后根 root(b)',
         [{'op': 'remove', 'relation': 'root', 'row': ['b']}],
         {'reach': [], 'reached': [], 'dead': [('a',), ('b',), ('c',), ('d',), ('e',)]}),
        ('B3', '从基线撤去低层否定事实 blocked(d)',
         [{'op': 'remove', 'relation': 'blocked', 'row': ['d']}],
         {'live': [('a',), ('b',), ('c',), ('d',), ('e',)],
          'dead': [], 'idle': []}),
    ]

    cumulative_document = desk.document
    previous = base['run']
    for index, (label, title, changes, semantics) in enumerate(batches):
        if label == 'B3':
            # B3 独立从基线出发，演示低层否定翻转，不继承 B1/B2。
            cumulative_document = desk.document
            previous = base['run']
        revised = desk.call('patch', run=previous, changes=changes, limit=SMALL_BUDGET)
        revised_document = apply_changes(cumulative_document, changes)
        full = cross_check(desk, label, revised, revised_document, semantics)

        # 同一小额度下，从头执行必须耗尽预算且不发布新运行。
        failure = desk.expect('work_limit', 'execute', document=revised_document,
                              limit=SMALL_BUDGET)
        # 旧运行仍可独立查看。
        assert desk.call('probe', run=previous, relation='node', row=['a'])['present'] in (True, False)

        entry = {'label': label, 'title': title, 'changes': changes,
                 'revised_run': revised['run'], 'mode': revised['reused']['mode'],
                 'billed_work': revised['billed_work'], 'baseline_work': revised['baseline_work'],
                 'from_scratch_work': full['work'],
                 'reused_strata': revised['reused']['reused_strata'],
                 'affected_strata': revised['reused']['affected_strata'],
                 'reused_rows': revised['reused']['reused_rows'],
                 'reused_witnesses': revised['reused']['reused_witnesses'],
                 'result_hash': revised['result_hash'],
                 'from_scratch_failed_at_small_budget': failure['error'] == 'work_limit',
                 'old_run_still_viewable': True}
        report['batches'].append(entry)
        cumulative_document = revised_document
        if label in ('B1', 'B2'):
            previous = revised['run']

    # 安全失败路径：额度低到连核心层都跑不完时，修订被拒绝且基线仍可查看。
    desk.expect('work_limit', 'patch', run=base['run'],
                changes=batches[0][2], limit=1)
    report['unsafe_patch_rejected'] = True
    report['baseline_viewable_after_rejection'] = bool(
        desk.call('relation', run=base['run'], relation='dead', size=5))
    return report


def main():
    parser = argparse.ArgumentParser(description='三批局部修订的可复核走查')
    parser.add_argument('workflow', choices=('walk',), nargs='?', default='walk')
    args = parser.parse_args()
    with server('127.0.0.1', 0) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            report = walk(Desk(http.server_port))
        finally:
            http.shutdown()
            thread.join()
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
