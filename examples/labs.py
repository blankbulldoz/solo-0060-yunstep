"""构建可独立提交给工作台的示例输入。"""
import argparse
import json
from pathlib import Path


def propagation():
    path = Path(__file__).resolve().parents[1] / 'yunstep/web/propagation.json'
    return json.loads(path.read_text(encoding='utf-8'))


def revision(width=1200):
    """三批局部修订所用文档：核心小网络 + 一片代价高昂且独立的 bulk 分量。

    bulk 分量的规则只读 bulk_* 原始关系，依赖闭包永远不会触及它，
    因此核心事实的任何修订都可整层复用其结果。
    """
    core_nodes = ['a', 'b', 'c', 'd', 'e']
    edge = [['a', 'c'], ['b', 'c'], ['c', 'd'], ['d', 'e'], ['e', 'c']]
    # 星形：所有 bulk 叶子在两轮内从 b0 到达，轮次少而候选检查总量高。
    chain = [['b0', f'leaf{i:04}'] for i in range(width)]
    return {
        'relations': [
            {'name': 'node', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'blocked', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'root', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'edge', 'role': 'input', 'columns': [
                {'name': 'origin', 'type': 'text'}, {'name': 'target', 'type': 'text'}]},
            {'name': 'bulk_node', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_link', 'role': 'input', 'columns': [
                {'name': 'origin', 'type': 'text'}, {'name': 'target', 'type': 'text'}]},
            {'name': 'live', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'reach', 'role': 'derived', 'columns': [
                {'name': 'origin', 'type': 'text'}, {'name': 'target', 'type': 'text'}]},
            {'name': 'reached', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'unreached', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'idle', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'quiet', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'dead', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_off', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_other', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_token2', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_token3', 'role': 'input', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_gate', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_seen', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_hold', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_keep', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_lift', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
            {'name': 'bulk_reach', 'role': 'derived', 'columns': [{'name': 'station', 'type': 'text'}]},
        ],
        'facts': {
            'node': [[name] for name in core_nodes],
            'blocked': [['d']],
            'root': [['a'], ['b']],
            'edge': edge,
            'bulk_node': [['b0']],
            'bulk_off': [],
            'bulk_other': [['z9']],
            'bulk_token2': [['t2']],
            'bulk_token3': [['t3']],
            'bulk_link': chain,
        },
        'rules': [
            {'id': 'live_station', 'head': {'relation': 'live', 'terms': ['?s']},
             'body': [{'relation': 'node', 'terms': ['?s']},
                      {'relation': 'blocked', 'terms': ['?s'], 'not': True}]},
            {'id': 'reach_root', 'head': {'relation': 'reach', 'terms': ['?s', '?s']},
             'body': [{'relation': 'root', 'terms': ['?s']}, {'relation': 'live', 'terms': ['?s']}]},
            {'id': 'reach_step', 'head': {'relation': 'reach', 'terms': ['?x', '?z']},
             'body': [{'relation': 'reach', 'terms': ['?x', '?y']},
                      {'relation': 'edge', 'terms': ['?y', '?z']}, {'relation': 'live', 'terms': ['?z']}]},
            {'id': 'reached_station', 'head': {'relation': 'reached', 'terms': ['?s']},
             'body': [{'relation': 'reach', 'terms': ['?x', '?s']}]},
            {'id': 'unreached_station', 'head': {'relation': 'unreached', 'terms': ['?s']},
             'body': [{'relation': 'node', 'terms': ['?s']},
                      {'relation': 'reached', 'terms': ['?s'], 'not': True}]},
            {'id': 'idle_station', 'head': {'relation': 'idle', 'terms': ['?s']},
             'body': [{'relation': 'reached', 'terms': ['?s']},
                      {'relation': 'live', 'terms': ['?s'], 'not': True}]},
            {'id': 'quiet_station', 'head': {'relation': 'quiet', 'terms': ['?s']},
             'body': [{'relation': 'unreached', 'terms': ['?s']},
                      {'relation': 'idle', 'terms': ['?s'], 'not': True}]},
            {'id': 'dead_station', 'head': {'relation': 'dead', 'terms': ['?s']},
             'body': [{'relation': 'quiet', 'terms': ['?s']}]},
            {'id': 'bulk_gate_open', 'head': {'relation': 'bulk_gate', 'terms': ['?s']},
             'body': [{'relation': 'bulk_node', 'terms': ['?s']},
                      {'relation': 'bulk_off', 'terms': ['?s'], 'not': True}]},
            # 以下四条提升规则只用 bulk_* 关系，逐级把 bulk 分量抬到核心层之上。
            # 每层用互不相交的令牌（z9/t2/t3）做否定，保证 b0 令牌不被误删，
            # 最终昂贵的 bulk_reach 单独落在第 4 层，与核心 1–3 层完全隔离。
            {'id': 'bulk_gate_other', 'head': {'relation': 'bulk_gate', 'terms': ['?s']},
             'body': [{'relation': 'bulk_other', 'terms': ['?s']}]},
            {'id': 'bulk_mark_seen', 'head': {'relation': 'bulk_seen', 'terms': ['?s']},
             'body': [{'relation': 'bulk_other', 'terms': ['?s']},
                      {'relation': 'bulk_gate', 'terms': ['?s']}]},
            {'id': 'bulk_hold_gate', 'head': {'relation': 'bulk_hold', 'terms': ['?s']},
             'body': [{'relation': 'bulk_gate', 'terms': ['?s']},
                      {'relation': 'bulk_seen', 'terms': ['?s'], 'not': True}]},
            {'id': 'bulk_hold_token', 'head': {'relation': 'bulk_hold', 'terms': ['?s']},
             'body': [{'relation': 'bulk_token2', 'terms': ['?s']},
                      {'relation': 'bulk_gate', 'terms': ['?s'], 'not': True}]},
            {'id': 'bulk_keep_gate', 'head': {'relation': 'bulk_keep', 'terms': ['?s']},
             'body': [{'relation': 'bulk_hold', 'terms': ['?s']},
                      {'relation': 'bulk_token2', 'terms': ['?s'], 'not': True}]},
            {'id': 'bulk_keep_token', 'head': {'relation': 'bulk_keep', 'terms': ['?s']},
             'body': [{'relation': 'bulk_token3', 'terms': ['?s']},
                      {'relation': 'bulk_hold', 'terms': ['?s'], 'not': True}]},
            {'id': 'bulk_lift_gate', 'head': {'relation': 'bulk_lift', 'terms': ['?s']},
             'body': [{'relation': 'bulk_keep', 'terms': ['?s']},
                      {'relation': 'bulk_token3', 'terms': ['?s'], 'not': True}]},
            {'id': 'bulk_lift_token', 'head': {'relation': 'bulk_lift', 'terms': ['?s']},
             'body': [{'relation': 'bulk_token3', 'terms': ['?s']},
                      {'relation': 'bulk_keep', 'terms': ['?s'], 'not': True}]},
            {'id': 'bulk_seed', 'head': {'relation': 'bulk_reach', 'terms': ['?s']},
             'body': [{'relation': 'bulk_lift', 'terms': ['?s']},
                      {'relation': 'bulk_token3', 'terms': ['?s'], 'not': True}]},
            {'id': 'bulk_walk', 'head': {'relation': 'bulk_reach', 'terms': ['?z']},
             'body': [{'relation': 'bulk_reach', 'terms': ['?s']},
                      {'relation': 'bulk_link', 'terms': ['?s', '?z']}]},
        ],
    }


def workload(kind, width=24):
    document = propagation()
    if kind == 'propagation':
        return document
    if kind == 'revision':
        return revision(width)
    root = 'hub'
    if kind == 'fan':
        links = [[root, 'tip'], *[['dormant', f'fan{i:03}'] for i in range(width - 1)]]
    else:
        links = [[root, 'n000'], *[[f'n{i:03}', f'n{i+1:03}'] for i in range(width - 1)]]
    names = {name for link in links for name in link}
    document['facts'] = {'source': [[root, 'timing']], 'path': links,
                         'offline': [], 'station': [[name] for name in sorted(names)]}
    return document


def main():
    parser = argparse.ArgumentParser(description='生成蕴阶完整输入文档')
    parser.add_argument('kind', choices=('propagation', 'chain', 'fan', 'revision'))
    parser.add_argument('--width', type=int, choices=range(4, 1201), metavar='4..1200', default=24)
    args = parser.parse_args()
    print(json.dumps(workload(args.kind, args.width), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
