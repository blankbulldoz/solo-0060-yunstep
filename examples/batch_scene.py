"""构建定向批次核验场景：根可达长链 + 无关大扇出 + 共享中间工作的目标 + 无根环。

同一份输入文档包含三个互不连通的组件：

* ``chain_*``：从 ``core`` 出发、沿 ``clink`` 逐跳传播两种能力的根可达长链，
  链中段 ``k18`` 登记在 ``coff`` 中，``cawake`` 用负体把离线站点排除，因此
  传播在 ``k18`` 前截断——正递归与低层缺席同时参与；
* ``fan_*``：与链查询没有任何依赖边的大扇出（一个根、数千叶子），其规则被
  分层抬到第 3 层（经过两级负依赖闸门），是完整执行候选计数的主要消耗；
* ``cycle_*``：``lx ↔ ly`` 的无根正环，``loop`` 没有任何种子事实，最小不动点
  恒为空，可对绑定给出确证缺席。

``build_targets`` 给出同一份批次的 9 个目标：前 7 个是站点↔能力的两个查询方向
加负依赖/无根环探针（其中 ``site-mid-c10`` 与 ``cap-sync`` 共享整条链的中间
工作），后 2 个查询大扇出关系，在紧额度下属于“未完成”的其余目标。
"""
import argparse
import json

CHAIN_DEFAULT = 28
FAN_DEFAULT = 2000
FAN_CAPS_DEFAULT = 2
OUTAGE_DEFAULT = 18

# 主查询目标：只涉及长链、负依赖与无根环，作用域不含大扇出。
PRIMARY_TARGET_IDS = (
    'site-mid-c10', 'cap-sync', 'cap-tilt', 'site-down-c25',
    'quiet-c10', 'quiet-c25', 'cycle-lx',
)
ALL_TARGET_IDS = PRIMARY_TARGET_IDS + ('fan-root', 'fan-cap0')


def build_scene(chain=CHAIN_DEFAULT, fan=FAN_DEFAULT, fan_caps=FAN_CAPS_DEFAULT,
                outage=OUTAGE_DEFAULT):
    if not 2 <= chain <= 200:
        raise ValueError('chain 宽度须在 2..200')
    if not 0 <= outage < chain:
        raise ValueError('outage 须是链上的合法下标')
    if not 1 <= fan <= 20000:
        raise ValueError('fan 宽度须在 1..20000')
    if not 1 <= fan_caps <= 12:
        raise ValueError('fan_caps 须在 1..12')

    chain_sites = ['core'] + [f'k{i:02d}' for i in range(chain)]
    chain_edges = [['core', 'k00']] + [
        [f'k{i:02d}', f'k{i + 1:02d}'] for i in range(chain - 1)]
    fan_leaves = [f'f{i:04d}' for i in range(fan)]

    relations = [
        {'name': 'csite', 'role': 'input',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'clink', 'role': 'input',
         'columns': [{'name': 'src', 'type': 'text'}, {'name': 'dst', 'type': 'text'}]},
        {'name': 'cseed', 'role': 'input',
         'columns': [{'name': 'site', 'type': 'text'}, {'name': 'capability', 'type': 'text'}]},
        {'name': 'coff', 'role': 'input',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'cawake', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'ccan', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}, {'name': 'capability', 'type': 'text'}]},
        {'name': 'cheard', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'cquiet', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'cedge', 'role': 'input',
         'columns': [{'name': 'src', 'type': 'text'}, {'name': 'dst', 'type': 'text'}]},
        {'name': 'loop', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'fsite', 'role': 'input',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'flink', 'role': 'input',
         'columns': [{'name': 'root', 'type': 'text'}, {'name': 'leaf', 'type': 'text'}]},
        {'name': 'fseed', 'role': 'input',
         'columns': [{'name': 'root', 'type': 'text'}, {'name': 'capability', 'type': 'text'}]},
        {'name': 'foff', 'role': 'input',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'falive', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'fcount', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'flock', 'role': 'derived',
         'columns': [{'name': 'site', 'type': 'text'}]},
        {'name': 'fwide', 'role': 'derived',
         'columns': [{'name': 'root', 'type': 'text'},
                     {'name': 'site', 'type': 'text'},
                     {'name': 'capability', 'type': 'text'}]},
    ]

    facts = {
        'csite': [[site] for site in chain_sites],
        'clink': chain_edges,
        'cseed': [['core', 'sync'], ['core', 'tilt']],
        'coff': [[f'k{outage:02d}']],
        'cedge': [['lx', 'ly'], ['ly', 'lx']],
        'fsite': [['fanroot']] + [[leaf] for leaf in fan_leaves],
        'flink': [['fanroot', leaf] for leaf in fan_leaves],
        'fseed': [['fanroot', f'cap{j}'] for j in range(fan_caps)],
        'foff': [['f0000'], ['f0001']],
    }

    rules = [
        {'id': 'chain_awake',
         'head': {'relation': 'cawake', 'terms': ['?s']},
         'body': [{'relation': 'csite', 'terms': ['?s']},
                  {'relation': 'coff', 'terms': ['?s'], 'not': True}]},
        {'id': 'chain_seed_cap',
         'head': {'relation': 'ccan', 'terms': ['?s', '?c']},
         'body': [{'relation': 'cseed', 'terms': ['?s', '?c']},
                  {'relation': 'cawake', 'terms': ['?s']}]},
        {'id': 'chain_spread_cap',
         'head': {'relation': 'ccan', 'terms': ['?to', '?c']},
         'body': [{'relation': 'ccan', 'terms': ['?from', '?c']},
                  {'relation': 'clink', 'terms': ['?from', '?to']},
                  {'relation': 'cawake', 'terms': ['?to']}]},
        {'id': 'chain_heard',
         'head': {'relation': 'cheard', 'terms': ['?s']},
         'body': [{'relation': 'ccan', 'terms': ['?s', '?c']}]},
        {'id': 'chain_quiet',
         'head': {'relation': 'cquiet', 'terms': ['?s']},
         'body': [{'relation': 'csite', 'terms': ['?s']},
                  {'relation': 'cheard', 'terms': ['?s'], 'not': True}]},
        {'id': 'cycle_loop',
         'head': {'relation': 'loop', 'terms': ['?to']},
         'body': [{'relation': 'loop', 'terms': ['?from']},
                  {'relation': 'cedge', 'terms': ['?from', '?to']}]},
        {'id': 'fan_alive',
         'head': {'relation': 'falive', 'terms': ['?s']},
         'body': [{'relation': 'fsite', 'terms': ['?s']},
                  {'relation': 'foff', 'terms': ['?s'], 'not': True}]},
        {'id': 'fan_count',
         'head': {'relation': 'fcount', 'terms': ['?s']},
         'body': [{'relation': 'falive', 'terms': ['?s']}]},
        {'id': 'fan_lock',
         'head': {'relation': 'flock', 'terms': ['?s']},
         'body': [{'relation': 'falive', 'terms': ['?s']},
                  {'relation': 'fcount', 'terms': ['?s'], 'not': True}]},
        {'id': 'fan_wide',
         'head': {'relation': 'fwide', 'terms': ['?r', '?x', '?c']},
         'body': [{'relation': 'fseed', 'terms': ['?r', '?c']},
                  {'relation': 'flink', 'terms': ['?r', '?x']},
                  {'relation': 'flock', 'terms': ['?x'], 'not': True}]},
    ]

    return {'relations': relations, 'facts': facts, 'rules': rules}


def build_targets():
    """9 个批次目标的原始请求描述（绑定可落在任意已声明字段上）。"""
    return [
        {'id': 'site-mid-c10', 'relation': 'ccan', 'bindings': {'site': 'k10'}},
        {'id': 'cap-sync', 'relation': 'ccan', 'bindings': {'capability': 'sync'}},
        {'id': 'cap-tilt', 'relation': 'ccan', 'bindings': {'capability': 'tilt'}},
        {'id': 'site-down-c25', 'relation': 'ccan', 'bindings': {'site': 'k25'}},
        {'id': 'quiet-c10', 'relation': 'cquiet', 'bindings': {'site': 'k10'}},
        {'id': 'quiet-c25', 'relation': 'cquiet', 'bindings': {'site': 'k25'}},
        {'id': 'cycle-lx', 'relation': 'loop', 'bindings': {'site': 'lx'}},
        {'id': 'fan-root', 'relation': 'fwide', 'bindings': {'root': 'fanroot'}},
        {'id': 'fan-cap0', 'relation': 'fwide', 'bindings': {'capability': 'cap0'}},
    ]


def reachable_chain_sites(outage=OUTAGE_DEFAULT):
    """链上能力实际可达的站点（离线断点之前，含根）。"""
    return ['core'] + [f'k{i:02d}' for i in range(outage)]


def main():
    parser = argparse.ArgumentParser(description='生成定向批次核验场景的完整输入文档')
    parser.add_argument('--chain', type=int, default=CHAIN_DEFAULT, metavar='2..200')
    parser.add_argument('--fan', type=int, default=FAN_DEFAULT, metavar='1..20000')
    parser.add_argument('--fan-caps', type=int, default=FAN_CAPS_DEFAULT)
    parser.add_argument('--outage', type=int, default=OUTAGE_DEFAULT)
    args = parser.parse_args()
    print(json.dumps(build_scene(args.chain, args.fan, args.fan_caps, args.outage),
                     ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
