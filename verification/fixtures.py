"""可枚举的小输入、手工预期与语义变换。

每个输入都小到可以人工逐轮推演；HAND_EXPECT 里的行与轮次是人工独立推导的
锚点，既用来核对被测引擎，也用来核对 verification.oracle 自身——
预言机和引擎若共享同一处错误，仍会被手工锚点抓住。
"""
from copy import deepcopy


# ---------------------------------------------------------------------------
# 夹具一：tiny —— 递归、同一变量重复出现、低层否定、类型化连接
# ---------------------------------------------------------------------------
def tiny_document():
    return {
        'relations': [
            {'name': 'link', 'role': 'input',
             'columns': [{'name': 'u', 'type': 'text'}, {'name': 'v', 'type': 'text'}]},
            {'name': 'off', 'role': 'input',
             'columns': [{'name': 'n', 'type': 'text'}]},
            {'name': 'item', 'role': 'input',
             'columns': [{'name': 'n', 'type': 'text'}]},
            {'name': 'reach', 'role': 'derived',
             'columns': [{'name': 'a', 'type': 'text'}, {'name': 'b', 'type': 'text'}]},
            {'name': 'loop', 'role': 'derived',
             'columns': [{'name': 'n', 'type': 'text'}]},
            {'name': 'open', 'role': 'derived',
             'columns': [{'name': 'n', 'type': 'text'}]},
            {'name': 'live', 'role': 'derived',
             'columns': [{'name': 'a', 'type': 'text'}, {'name': 'b', 'type': 'text'}]},
            {'name': 'triangle', 'role': 'derived',
             'columns': [{'name': 'x', 'type': 'text'}]},
            {'name': 'both', 'role': 'derived',
             'columns': [{'name': 'n', 'type': 'text'}]},
        ],
        'facts': {
            # a→b→c→a 构成三环；d→d 是自环
            'link': [['a', 'b'], ['b', 'c'], ['c', 'a'], ['d', 'd']],
            'off': [['c'], ['e']],
            'item': [['a'], ['b'], ['c'], ['d'], ['e']],
        },
        'rules': [
            # 递归：传递闭包，层 0，轮次屏障的主要观察对象
            {'id': 'reach_base', 'head': {'relation': 'reach', 'terms': ['?a', '?b']},
             'body': [{'relation': 'link', 'terms': ['?a', '?b']}]},
            {'id': 'reach_step', 'head': {'relation': 'reach', 'terms': ['?a', '?b']},
             'body': [{'relation': 'reach', 'terms': ['?a', '?c']},
                      {'relation': 'link', 'terms': ['?c', '?b']}]},
            # 同一变量 ?n 在同一个文字里重复出现：只匹配自环
            {'id': 'loop_self', 'head': {'relation': 'loop', 'terms': ['?n']},
             'body': [{'relation': 'link', 'terms': ['?n', '?n']}]},
            # 低层否定：open = item − off，负体 off 位于更低的层 0
            {'id': 'open_node', 'head': {'relation': 'open', 'terms': ['?n']},
             'body': [{'relation': 'item', 'terms': ['?n']},
                      {'relation': 'off', 'terms': ['?n'], 'not': True}]},
            # 引用否定结果（open 在层 1，live 同在层 1，正依赖）
            {'id': 'live_from_reach', 'head': {'relation': 'live', 'terms': ['?a', '?b']},
             'body': [{'relation': 'reach', 'terms': ['?a', '?b']},
                      {'relation': 'open', 'terms': ['?b']}]},
            # 同一变量跨文字重复：?x 同时出现在第一条与第三条边里
            {'id': 'triangle_find', 'head': {'relation': 'triangle', 'terms': ['?x']},
             'body': [{'relation': 'link', 'terms': ['?x', '?y']},
                      {'relation': 'link', 'terms': ['?y', '?z']},
                      {'relation': 'link', 'terms': ['?z', '?x']}]},
            # 同型连接：?n 同时出现在两个输入关系里
            {'id': 'both_join', 'head': {'relation': 'both', 'terms': ['?n']},
             'body': [{'relation': 'item', 'terms': ['?n']},
                      {'relation': 'off', 'terms': ['?n']}]},
        ],
    }


# 人工独立推导的预期（不经过任何程序生成），同时作为 oracle 的正确性锚点
TINY_HAND_EXPECT = {
    'rows': {
        'reach': {('a', 'a'), ('a', 'b'), ('a', 'c'),
                  ('b', 'a'), ('b', 'b'), ('b', 'c'),
                  ('c', 'a'), ('c', 'b'), ('c', 'c'),
                  ('d', 'd')},
        'loop': {('d',)},
        'open': {('a',), ('b',), ('d',)},
        # reach 中终点属于 open(a,b,d) 的行
        'live': {('a', 'a'), ('a', 'b'), ('b', 'a'), ('b', 'b'),
                 ('c', 'a'), ('c', 'b'), ('d', 'd')},
        # 三环的三个节点各自满足，自环 d 也满足
        'triangle': {('a',), ('b',), ('c',), ('d',)},
        'both': {('c',), ('e',)},
    },
    # reach 的首次成立轮次：轮 1 直接边，轮 2 两步，轮 3 三步
    'reach_rounds': {
        ('a', 'b'): 1, ('b', 'c'): 1, ('c', 'a'): 1, ('d', 'd'): 1,
        ('a', 'c'): 2, ('b', 'a'): 2, ('c', 'b'): 2,
        ('a', 'a'): 3, ('b', 'b'): 3, ('c', 'c'): 3,
    },
    'strata': {'link': 0, 'off': 0, 'item': 0, 'reach': 0, 'loop': 0,
               'triangle': 0, 'both': 0, 'open': 1, 'live': 1},
}


# ---------------------------------------------------------------------------
# 夹具二：typed —— text/int/bool 严格区分，常量匹配
# ---------------------------------------------------------------------------
def typed_document():
    return {
        'relations': [
            {'name': 'num', 'role': 'input',
             'columns': [{'name': 'k', 'type': 'text'}, {'name': 'v', 'type': 'int'}]},
            {'name': 'name', 'role': 'input',
             'columns': [{'name': 'k', 'type': 'text'}, {'name': 'v', 'type': 'text'}]},
            {'name': 'switch', 'role': 'input',
             'columns': [{'name': 'k', 'type': 'text'}, {'name': 'on', 'type': 'bool'}]},
            {'name': 'int_pair', 'role': 'derived',
             'columns': [{'name': 'k', 'type': 'text'}, {'name': 'v', 'type': 'int'}]},
            {'name': 'text_one', 'role': 'derived',
             'columns': [{'name': 'k', 'type': 'text'}]},
        ],
        'facts': {
            # 文本 "1"、整数 1、布尔 true 同时存在，验证不可混用
            'num': [['a', 1], ['a', 2], ['b', 1]],
            'name': [['a', '1'], ['b', 'x'], ['c', '1']],
            'switch': [['a', True], ['b', False]],
        },
        'rules': [
            # 布尔常量 true 只匹配 bool 列
            {'id': 'int_pair_rule', 'head': {'relation': 'int_pair', 'terms': ['?k', '?v']},
             'body': [{'relation': 'num', 'terms': ['?k', '?v']},
                      {'relation': 'switch', 'terms': ['?k', True]}]},
            # 文本常量 "1" 不得匹配整数 1
            {'id': 'text_one_rule', 'head': {'relation': 'text_one', 'terms': ['?k']},
             'body': [{'relation': 'name', 'terms': ['?k', '1']}]},
        ],
    }


TYPED_HAND_EXPECT = {
    'rows': {
        'int_pair': {('a', 1), ('a', 2)},       # b 的开关为 false，被排除
        'text_one': {('a',), ('c',)},           # num 里的整数 1 不参与
    },
}


# ---------------------------------------------------------------------------
# 夹具三：long_chain —— 收敛需要远超预算允许的候选数
# ---------------------------------------------------------------------------
def chain_document(width=602):
    edges = [[f'n{i:04}', f'n{i + 1:04}'] for i in range(width)]
    return {
        'relations': [
            {'name': 'link', 'role': 'input',
             'columns': [{'name': 'u', 'type': 'text'}, {'name': 'v', 'type': 'text'}]},
            {'name': 'reach', 'role': 'derived',
             'columns': [{'name': 'a', 'type': 'text'}, {'name': 'b', 'type': 'text'}]},
        ],
        'facts': {'link': edges},
        'rules': [
            {'id': 'reach_base', 'head': {'relation': 'reach', 'terms': ['?a', '?b']},
             'body': [{'relation': 'link', 'terms': ['?a', '?b']}]},
            {'id': 'reach_step', 'head': {'relation': 'reach', 'terms': ['?a', '?b']},
             'body': [{'relation': 'reach', 'terms': ['?a', '?c']},
                      {'relation': 'link', 'terms': ['?c', '?b']}]},
        ],
    }


# ---------------------------------------------------------------------------
# 夹具四：负依赖成环 —— 不存在分层模型
# ---------------------------------------------------------------------------
def negative_cycle_document():
    return {
        'relations': [
            {'name': 'seed', 'role': 'input',
             'columns': [{'name': 'x', 'type': 'text'}]},
            {'name': 'p', 'role': 'derived',
             'columns': [{'name': 'x', 'type': 'text'}]},
            {'name': 'q', 'role': 'derived',
             'columns': [{'name': 'x', 'type': 'text'}]},
        ],
        'facts': {'seed': [['s']]},
        'rules': [
            # p 负依赖 q，q 又正依赖 p：负边在环上，无法分层
            {'id': 'p_rule', 'head': {'relation': 'p', 'terms': ['?x']},
             'body': [{'relation': 'seed', 'terms': ['?x']},
                      {'relation': 'q', 'terms': ['?x'], 'not': True}]},
            {'id': 'q_rule', 'head': {'relation': 'q', 'terms': ['?x']},
             'body': [{'relation': 'p', 'terms': ['?x']}]},
        ],
    }


# ---------------------------------------------------------------------------
# 夹具五：类型非法 —— 输入层即拒绝（区别于“无封闭模型”）
# ---------------------------------------------------------------------------
def bad_type_document():
    doc = typed_document()
    doc['facts']['num'] = [['a', 1], ['a', True]]      # bool 混进 int 列
    return doc


def unbound_document():
    doc = tiny_document()
    doc = deepcopy(doc)
    # 头变量 ?z 从未在正体绑定
    doc['rules'].append({
        'id': 'bad_unbound', 'head': {'relation': 'reach', 'terms': ['?z', '?z']},
        'body': [{'relation': 'item', 'terms': ['?n']}]})
    return doc


# ---------------------------------------------------------------------------
# 保持语义的变换（针对 tiny）
# ---------------------------------------------------------------------------
def preserve_rule_order(doc):
    """打乱规则顺序：解析后规则按 id 排序，规范化输入与结果都应不变。"""
    out = deepcopy(doc)
    out['rules'] = list(reversed(out['rules']))
    return out, {'input_hash': 'equal', 'result_hash': 'equal'}


def preserve_fact_order_and_dup(doc):
    """事实乱序并制造重复元组：去重加排序后规范化输入不变。"""
    out = deepcopy(doc)
    out['facts']['link'] = [list(row) for row in reversed(out['facts']['link'])]
    out['facts']['link'].append(['a', 'b'])            # 重复行
    out['facts']['item'].append(['a'])
    return out, {'input_hash': 'equal', 'result_hash': 'equal'}


def preserve_body_order(doc):
    """把否定文字挪到最前面：执行仍先做正匹配，行集合不变，输入指纹改变。"""
    out = deepcopy(doc)
    rule = next(r for r in out['rules'] if r['id'] == 'open_node')
    rule['body'] = [rule['body'][1], rule['body'][0]]
    return out, {'input_hash': 'changed', 'result_hash': 'equal'}


def preserve_redundant_rule(doc):
    """增加一条头关系相同、结论已被蕴含的规则：行集合不变，输入指纹改变。"""
    out = deepcopy(doc)
    out['rules'] = [*out['rules'], {
        'id': 'reach_base_dup',
        'head': {'relation': 'reach', 'terms': ['?a', '?b']},
        'body': [{'relation': 'link', 'terms': ['?a', '?b']}]}]
    return out, {'input_hash': 'changed', 'result_hash': 'equal'}


PRESERVING = [preserve_rule_order, preserve_fact_order_and_dup,
              preserve_body_order, preserve_redundant_rule]


# ---------------------------------------------------------------------------
# 改变语义的变换（针对 tiny）；changed 标注预期发生变化的关系
# ---------------------------------------------------------------------------
def change_add_edge(doc):
    """新增 link(b,d)：reach 与 live 各多 3 行，其余关系一行不变。"""
    out = deepcopy(doc)
    out['facts']['link'].append(['b', 'd'])
    return out, {
        'changed_relations': {'reach', 'live'},
        'new_tuples': {
            'reach': {('b', 'd'), ('a', 'd'), ('c', 'd')},
            'live': {('b', 'd'), ('a', 'd'), ('c', 'd')},
        },
    }


def change_drop_recursion(doc):
    """删掉递归规则：reach 退化为直接边，依赖它的 live 同步收缩。"""
    out = deepcopy(doc)
    out['rules'] = [r for r in out['rules'] if r['id'] != 'reach_step']
    return out, {
        'changed_relations': {'reach', 'live'},
        'removed_tuples': {
            'reach': {('a', 'a'), ('a', 'c'), ('b', 'a'), ('b', 'b'),
                      ('c', 'b'), ('c', 'c')},
        },
    }


def change_flip_negation(doc):
    """把 open 的否定翻成肯定：open 变成 item ∩ off，live 只剩终点为 c 的行。"""
    out = deepcopy(doc)
    rule = next(r for r in out['rules'] if r['id'] == 'open_node')
    rule['body'][1]['not'] = False
    return out, {
        'changed_relations': {'open', 'live'},
        'new_tuples': {
            'open': {('c',), ('e',)},
        },
    }


CHANGING = [change_add_edge, change_drop_recursion, change_flip_negation]
