"""构建可独立提交给工作台的示例输入。

kind 取值：
- propagation：仓库自带的完整遥测样例（yunstep/web/propagation.json）。
- chain：24 条边的单链，种子 hub 位于链首，每轮只向前推进一个节点。
- fan：24 条边中只有 hub->tip 在种子可达分量内；其余 23 条是
  dormant->fanNNN 的不可达密扇（根 dormant 没有 source 种子、也没有入边）。
- star：连接选择率反转对照。同样 width 条边的密扇，但扇根就是种子 hub，
  高重复度的 path(?from,?to) 谓词每一轮都真正参与连接。
- bush：两层灌木，width 条边分布在 hub->b_i 与 b_i->叶 两层，
  用于对比“深链”与“宽树”的候选检查分布。
- diamond：hub 分两路汇入 m 再拖一条长链；m 的 emits 行有两条等长
  推导路径，用于观察首次见证的顺序/选择敏感性。

所有 chain/fan/star/bush/diamond 的 path 边数都恰好等于 --width。
"""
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
    elif kind == 'chain':
        links = [[root, 'n000'], *[[f'n{i:03}', f'n{i+1:03}'] for i in range(width - 1)]]
    elif kind == 'star':
        # 可达密扇：width 条边全部以种子根 hub 为 origin。
        links = [[root, f'tip{i:03}'] for i in range(width)]
    elif kind == 'bush':
        # 每个枝节点消耗 3 条边（hub->b_i 一条，b_i->两个叶两条），
        # 余数 0..2 条补成 b000 的额外叶边，保证总边数恰为 width。
        n_branch = max(1, width // 3)
        links = [[root, f'b{i:03}'] for i in range(n_branch)]
        for i in range(n_branch):
            links.append([f'b{i:03}', f'k{i:03}0'])
            links.append([f'b{i:03}', f'k{i:03}1'])
        for extra in range(width - len(links)):
            links.append(['b000', f'x{extra:03}'])
    elif kind == 'diamond':
        # 菱形汇流（4 条边）+ m 起的单链尾巴（width-4 条边）。
        links = [['hub', 'a0'], ['hub', 'a1'], ['a0', 'm'], ['a1', 'm']]
        if width >= 5:
            links.append(['m', 'c000'])
            links.extend([[f'c{i:03}', f'c{i+1:03}'] for i in range(width - 5)])
    else:
        raise KeyError(f'未知 lab kind: {kind}')
    names = {name for link in links for name in link}
    document['facts'] = {'source': [[root, 'timing']], 'path': links,
                         'offline': [], 'station': [[name] for name in sorted(names)]}
    return document


KINDS = ('propagation', 'chain', 'fan', 'star', 'bush', 'diamond')


def main():
    parser = argparse.ArgumentParser(description='生成蕴阶完整输入文档')
    parser.add_argument('kind', choices=KINDS)
    parser.add_argument('--width', type=int, choices=range(4, 81), metavar='4..80', default=24)
    args = parser.parse_args()
    print(json.dumps(workload(args.kind, args.width), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
