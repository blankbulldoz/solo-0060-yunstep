from .errors import Problem
from .results import definition
from .validation import invalid


def compare(left, right, name, maximum=100):
    original = definition(left, name)
    revised = definition(right, name)
    if original.columns != revised.columns:
        raise Problem('schema_mismatch', '字段名称、顺序和类型须一致才可比较', name, 409)
    if type(maximum) is not int or not 1 <= maximum <= 300:
        invalid('maximum', '差异样本额度须为 1 到 300 行')
    former = left.rows[name]
    latter = right.rows[name]
    added = latter - former
    removed = former - latter
    return {'relation': name, 'added': sorted(added)[:maximum], 'removed': sorted(removed)[:maximum],
            'added_count': len(added), 'removed_count': len(removed), 'shared_count': len(former & latter),
            'truncated': len(added) > maximum or len(removed) > maximum}
