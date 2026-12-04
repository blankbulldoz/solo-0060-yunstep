"""保持/改变语义的变换检查。

保持语义：行集合必须逐行相同，结果指纹按约定保持或随规范化输入改变；
改变语义：预言机独立推导变换后的完整预期，引擎必须在预言机指出的关系上
恰好发生这些变化，其余关系一行不动。
"""
from . import fixtures
from .checks import (NO_CLOSED_MODEL, WRONG_ROWS, Failure, check_rows, check_witnesses,
                     fetch_all_rows, independent_result_hash)
from .oracle import evaluate as oracle_evaluate


def _execute(client, document):
    status, body = client.call('execute', {'document': document})
    if status != 200:
        raise Failure(NO_CLOSED_MODEL, f'变换后执行失败: {body}')
    return body


def run_preserving(client):
    base_doc = fixtures.tiny_document()
    base = _execute(client, base_doc)
    expected_base = oracle_evaluate(base_doc)

    for transform in fixtures.PRESERVING:
        changed_doc, contract = transform(base_doc)
        label = transform.__name__
        run = _execute(client, changed_doc)
        expected = oracle_evaluate(changed_doc)
        check_rows(client, changed_doc, expected, run)

        if contract['result_hash'] == 'equal' and run['result_hash'] != base['result_hash']:
            raise Failure(WRONG_ROWS,
                          f'{label}: 语义保持但结果指纹发生了变化 '
                          f'{base["result_hash"]} -> {run["result_hash"]}')
        if contract['input_hash'] == 'equal' and run['input_hash'] != base['input_hash']:
            raise Failure(WRONG_ROWS,
                          f'{label}: 规范化输入应当相同，但输入指纹变化 '
                          f'{base["input_hash"]} -> {run["input_hash"]}')
        if contract['input_hash'] == 'changed' and run['input_hash'] == base['input_hash']:
            raise Failure(WRONG_ROWS, f'{label}: 变换实际改变了文档，输入指纹却未变')

        # 逐关系逐元组比对，保证“同样的行在同样的关系里”
        for relation in expected_base.relations:
            before = set(expected_base.rows[relation])
            after = set(expected.rows[relation])
            if before != after:
                raise Failure(WRONG_ROWS,
                              f'{label}: 预言机自身判定 {relation} 变化，变换前提不成立')
        # 见证在变换后依然要合法（例如否定前置后见证结构必须仍正确）
        check_witnesses(client, changed_doc, expected, run)


def run_changing(client):
    base_doc = fixtures.tiny_document()
    base_expected = oracle_evaluate(base_doc)
    base_run = _execute(client, base_doc)
    base_actual = _actual_rows(client, base_run, base_expected)

    for transform in fixtures.CHANGING:
        label = transform.__name__
        changed_doc, note = transform(base_doc)
        expected = oracle_evaluate(changed_doc)
        run = _execute(client, changed_doc)
        check_rows(client, changed_doc, expected, run)

        actual = _actual_rows(client, run, expected)
        changed_relations = note['changed_relations']

        for relation in base_expected.relations:
            # 输入关系的变化是变换手段本身，只校验派生关系是否恰好按预期变化
            if base_expected.relations[relation].role == 'input':
                continue
            before, after = base_actual[relation], actual[relation]
            diff_added, diff_removed = after - before, before - after
            if relation in changed_relations:
                if not diff_added and not diff_removed:
                    raise Failure(WRONG_ROWS,
                                  f'{label}: {relation} 预期应变化，实际一行未变')
            elif diff_added or diff_removed:
                raise Failure(WRONG_ROWS,
                              f'{label}: {relation} 语义上不应变化，却出现 '
                              f'新增 {sorted(diff_added)}、撤去 {sorted(diff_removed)}')

        # 与预言机独立推导的具体新增/撤去元组精确对照
        for relation, tuples in note.get('new_tuples', {}).items():
            got = actual[relation] - base_actual[relation]
            if got != tuples:
                raise Failure(WRONG_ROWS,
                              f'{label}: {relation} 新增元组 {sorted(got)} 与预期 {sorted(tuples)} 不符')
        for relation, tuples in note.get('removed_tuples', {}).items():
            got = base_actual[relation] - actual[relation]
            if got != tuples:
                raise Failure(WRONG_ROWS,
                              f'{label}: {relation} 撤去元组 {sorted(got)} 与预期 {sorted(tuples)} 不符')

        # 结果指纹必须改变，且独立复算后与引擎公布值一致
        if run['result_hash'] == base_run['result_hash']:
            raise Failure(WRONG_ROWS, f'{label}: 语义已改变但结果指纹未变')
        rebuilt = independent_result_hash(changed_doc, actual)
        if rebuilt != run['result_hash']:
            raise Failure(WRONG_ROWS, f'{label}: 独立结果指纹与引擎公布值不符')
        check_witnesses(client, changed_doc, expected, run)


def _actual_rows(client, run, expected):
    rows = {}
    for relation in expected.relations:
        page_rows, total = fetch_all_rows(client, run['run'], relation)
        rows[relation] = set(page_rows)
        if total != len(rows[relation]):
            raise Failure(WRONG_ROWS, f'{relation} 分页计数不一致')
    return rows
