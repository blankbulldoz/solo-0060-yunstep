import re

from .errors import Problem

IDENTIFIER = re.compile(r'[A-Za-z_][A-Za-z_0-9]{0,47}')
TYPES = {'text': str, 'int': int, 'bool': bool}


def invalid(path, message):
    raise Problem('invalid_input', message, path)


def shape(value, required, path, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys():
        invalid(path, '对象缺少必需字段')
    if value.keys() - set(required) - set(optional):
        invalid(path, '对象包含未声明字段')
    return value


def sequence(value, path, minimum=0, maximum=256):
    if not isinstance(value, (list, tuple)) or not minimum <= len(value) <= maximum:
        invalid(path, f'需要包含 {minimum} 到 {maximum} 项的数组')
    return value


def identifier(value, path):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        invalid(path, '标识符须以英文字母或下划线开头，最多 48 个字符')
    return value


def cell(value, path, kind=None):
    if type(value) not in TYPES.values() or (kind and type(value) is not TYPES[kind]):
        invalid(path, f'值必须符合 {kind or "text、int 或 bool"} 类型')
    if isinstance(value, str):
        if len(value) > 240 or any(0xD800 <= ord(ch) <= 0xDFFF for ch in value):
            invalid(path, '文本须为有效 Unicode，最多 240 个字符')
    if type(value) is int and not -(2**53 - 1) <= value <= 2**53 - 1:
        invalid(path, '整数超出浏览器精确范围')
    return value


def row(value, relation, path):
    width = len(relation.columns)
    return tuple(cell(item, f'{path}[{i}]', kind) for i, (item, (_, kind)) in
                 enumerate(zip(sequence(value, path, width, width), relation.columns)))
