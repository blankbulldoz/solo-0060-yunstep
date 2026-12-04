"""构建可独立提交给工作台的示例输入。"""
import argparse
import json
from pathlib import Path


def propagation():
    path = Path(__file__).resolve().parents[1] / 'yunstep/web/propagation.json'
    return json.loads(path.read_text(encoding='utf-8'))


def workload(kind, width=24):
    document = propagation()
    if kind == 'propagation':
        return document
    root = 'hub'
    if kind == 'fan':
        links = [[root, 'tip'], *[['dormant', f'fan{i:03}'] for i in range(width - 1)]]
    else:
        links = [[root, 'n000'], *[[f'n{i:03}', f'n{i+1:03}'] for i in range(width - 1)]]
    names = {name for link in links for name in link}
    document['facts'] = {'source': [[root, 'timing']], 'path': links,
                         'offline': [], 'station': [[name] for name in sorted(names)]}
    return document


def support_survey():
    """构造支持对照专用输入：首见证不变而支持减少、仅轮次/顺序不同、含环无根。"""
    return {
        'relations': [
            {'name': 'base', 'role': 'input', 'columns': [{'name': 'id', 'type': 'text'}]},
            {'name': 'edge', 'role': 'input', 'columns': [
                {'name': 'origin', 'type': 'text'}, {'name': 'target', 'type': 'text'}]},
            {'name': 'block_a', 'role': 'input', 'columns': [{'name': 'id', 'type': 'text'}]},
            {'name': 'block_b', 'role': 'input', 'columns': [{'name': 'id', 'type': 'text'}]},
            {'name': 'picked', 'role': 'derived', 'columns': [{'name': 'id', 'type': 'text'}]},
            {'name': 'ordered', 'role': 'derived', 'columns': [{'name': 'id', 'type': 'text'}]},
            {'name': 'middle', 'role': 'derived', 'columns': [{'name': 'id', 'type': 'text'}]},
            {'name': 'chain', 'role': 'derived', 'columns': [{'name': 'id', 'type': 'text'}]},
            {'name': 'loop', 'role': 'derived', 'columns': [
                {'name': 'origin', 'type': 'text'}, {'name': 'target', 'type': 'text'}]},
        ],
        'facts': {
            'base': [['a'], ['b'], ['c'], ['seed']],
            'edge': [['a', 'x'], ['b', 'x'], ['c', 'y'], ['seed', 'm'], ['m', 'z'], ['z', 'q']],
            'block_a': [],
            'block_b': [['c']],
        },
        'rules': [
            {'id': 'pick_via_a', 'head': {'relation': 'picked', 'terms': ['?x']},
             'body': [{'relation': 'base', 'terms': ['?a']}, {'relation': 'edge', 'terms': ['?a', '?x']},
                      {'relation': 'block_a', 'terms': ['?a'], 'not': True}]},
            {'id': 'order_via_middle', 'head': {'relation': 'ordered', 'terms': ['?z']},
             'body': [{'relation': 'middle', 'terms': ['?z']},
                      {'relation': 'block_b', 'terms': ['seed'], 'not': True}]},
            {'id': 'order_direct', 'head': {'relation': 'ordered', 'terms': ['?z']},
             'body': [{'relation': 'base', 'terms': ['?c']}, {'relation': 'edge', 'terms': ['?c', '?z']},
                      {'relation': 'block_b', 'terms': ['?c'], 'not': True}]},
            {'id': 'middle_step', 'head': {'relation': 'middle', 'terms': ['?z']},
             'body': [{'relation': 'base', 'terms': ['seed']}, {'relation': 'edge', 'terms': ['seed', '?m']},
                      {'relation': 'edge', 'terms': ['?m', '?z']}]},
            {'id': 'chain_seed', 'head': {'relation': 'chain', 'terms': ['?z']},
             'body': [{'relation': 'middle', 'terms': ['?z']},
                      {'relation': 'block_b', 'terms': ['seed'], 'not': True}]},
            {'id': 'chain_along', 'head': {'relation': 'chain', 'terms': ['?q']},
             'body': [{'relation': 'chain', 'terms': ['?z']}, {'relation': 'edge', 'terms': ['?z', '?q']}]},
            {'id': 'chain_wide', 'head': {'relation': 'chain', 'terms': ['?q']},
             'body': [{'relation': 'base', 'terms': ['seed']}, {'relation': 'edge', 'terms': ['seed', '?m']},
                      {'relation': 'edge', 'terms': ['?m', '?z']}, {'relation': 'edge', 'terms': ['?z', '?q']},
                      {'relation': 'base', 'terms': ['c']},
                      {'relation': 'block_b', 'terms': ['c'], 'not': True}]},
            {'id': 'loop_seed', 'head': {'relation': 'loop', 'terms': ['?u', '?v']},
             'body': [{'relation': 'base', 'terms': ['?u']}, {'relation': 'edge', 'terms': ['?u', '?v']}]},
            {'id': 'loop_step', 'head': {'relation': 'loop', 'terms': ['?w', '?v']},
             'body': [{'relation': 'loop', 'terms': ['?u', '?v']}, {'relation': 'edge', 'terms': ['?u', '?w']}]},
        ],
    }


def main():
    parser = argparse.ArgumentParser(description='生成蕴阶完整输入文档')
    parser.add_argument('kind', choices=('propagation', 'chain', 'fan', 'support'))
    parser.add_argument('--width', type=int, choices=range(4, 81), metavar='4..80', default=24)
    args = parser.parse_args()
    document = support_survey() if args.kind == 'support' else workload(args.kind, args.width)
    print(json.dumps(document, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
