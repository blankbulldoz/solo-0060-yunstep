"""构建可独立提交给工作台的示例输入。"""
import argparse
import json
from pathlib import Path


def propagation():
    path = Path(__file__).resolve().parents[1] / 'yunstep/web/propagation.json'
    return json.loads(path.read_text(encoding='utf-8'))


def blocked():
    path = Path(__file__).resolve().parents[1] / 'yunstep/web/blocked.json'
    return json.loads(path.read_text(encoding='utf-8'))


def workload(kind, width=24):
    if kind == 'propagation':
        return propagation()
    if kind == 'blocked':
        return blocked()
    document = propagation()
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
    parser.add_argument('kind', choices=('propagation', 'blocked', 'chain', 'fan'))
    parser.add_argument('--width', type=int, choices=range(4, 81), metavar='4..80', default=24)
    args = parser.parse_args()
    print(json.dumps(workload(args.kind, args.width), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
