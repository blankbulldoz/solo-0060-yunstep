import hashlib
import json

from .document import serialize
from .errors import Problem

DOCUMENT_BYTES = 3 * 1024 * 1024


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def input_identity(program, facts):
    payload = canonical(serialize(program, facts))
    if len(payload) > DOCUMENT_BYTES:
        raise Problem('document_limit', '规范化文档超出 3 MiB，无法作为单份凭证复算', 'document', 413)
    return hashlib.sha256(payload).hexdigest()


def result_identity(model):
    return digest({name: {'columns': relation.columns, 'rows': sorted(model.rows[name])}
                   for name, relation in model.plan.program.relations.items()})
