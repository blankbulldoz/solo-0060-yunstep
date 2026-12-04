"""把契约层的来源追踪对象序列化成可进 JSON 响应的普通字典。"""


def loc_dict(loc):
    if loc is None:
        return None
    return {'file': loc.file, 'path': loc.path, 'line': loc.line, 'column': loc.column}


def field_dict(field):
    return {'index': field.index, 'name': field.name, 'type': field.type,
            'location': loc_dict(field.location)}


def origin_dict(origin):
    if origin is None:
        return None
    return {'unit': origin.unit, 'maintainer': origin.maintainer,
            'rule_id': origin.rule_id, 'location': loc_dict(origin.location),
            'head_fields': [field_dict(field) for field in origin.head_fields],
            'head_terms': [loc_dict(loc) for loc in origin.head_terms]}


def trace_dict(trace):
    if trace is None:
        return None
    return {'unit': trace.unit, 'maintainer': trace.maintainer,
            'local_name': trace.local_name, 'visibility': trace.visibility,
            'public_name': trace.public_name, 'declaration': loc_dict(trace.declaration),
            'fields': [field_dict(field) for field in trace.fields],
            'contributors': list(trace.contributors)}
