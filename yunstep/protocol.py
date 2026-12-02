import json

from .errors import Problem

MAX_REQUEST_BYTES = 4 * 1024 * 1024


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError(value)


def read_json(headers, stream):
    if headers.get_content_type() != 'application/json':
        raise Problem('content_type', '请求须使用 application/json', '', 415)
    value = headers.get('Content-Length', '')
    if len(value) > 12 or not value.isascii() or not value.isdecimal():
        raise Problem('content_length', '请求须有有效的内容长度', '', 400)
    length = int(value)
    if not 1 <= length <= MAX_REQUEST_BYTES:
        raise Problem('body_limit', '请求体须非空且不超过 4 MiB', '', 413)
    try:
        body = stream.read(length)
        if len(body) != length:
            raise ValueError('incomplete')
        return json.loads(body.decode('utf-8'), object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        raise Problem('invalid_json', '请求含无效、过深或有重复键的 JSON', '', 400) from None
