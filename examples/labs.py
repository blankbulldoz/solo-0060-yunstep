"""构建可独立提交给工作台的示例输入。"""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def propagation():
    return json.loads((ROOT / 'yunstep/web/propagation.json').read_text(encoding='utf-8'))


def redundancy():
    return json.loads((ROOT / 'yunstep/web/redundancy.json').read_text(encoding='utf-8'))


def sparse_redundancy(sites=2000, capabilities=20):
    """大量空组、少量重复路径的稀疏工位，用于观察单遍去重计数。"""
    document = redundancy()
    document['facts'] = {
        'receiver': [[f'site{i:05}'] for i in range(sites)],
        'ability': [[f'cap{j:02}'] for j in range(capabilities)],
        'origin': [['alpha', 'cap00'], ['bravo', 'cap00']],
        'link': [['alpha', 'site00000'], ['alpha', 'site00001'], ['bravo', 'site00000']],
        'dark': [],
    }
    return document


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


def main():
    parser = argparse.ArgumentParser(description='生成蕴阶完整输入文档')
    parser.add_argument('kind', choices=('propagation', 'chain', 'fan', 'redundancy', 'sparse'))
    parser.add_argument('--width', type=int, choices=range(4, 81), metavar='4..80', default=24)
    args = parser.parse_args()
    if args.kind == 'redundancy':
        payload = redundancy()
    elif args.kind == 'sparse':
        payload = sparse_redundancy()
    else:
        payload = workload(args.kind, args.width)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
