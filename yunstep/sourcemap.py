"""为 JSON 文本建立 JSON Pointer 到行列位置的索引。

规则单元以 JSON 文件提交时，链接诊断需要把 ``rules[2].head.terms[1]``
这样的路径落到具体文件的行、列。这里用一个小型递归下降扫描记录每个值
的起点；值本身仍由标准库 ``json`` 解析，保证语义一致。
"""
import json
from bisect import bisect_right


class PositionIndex:
    def __init__(self, text):
        self.text = text
        self.line_starts = [0]
        for i, ch in enumerate(text):
            if ch == '\n':
                self.line_starts.append(i + 1)
        self.pointers = {}
        self._scan_value('', 0)

    def line_col(self, offset):
        line = bisect_right(self.line_starts, offset)
        column = offset - self.line_starts[line - 1] + 1
        return line, column

    def loc(self, pointer):
        offset = self.pointers.get(pointer)
        if offset is None:
            return None
        line, column = self.line_col(offset)
        return line, column

    # -- 扫描器 ---------------------------------------------------------

    def _skip_ws(self, i):
        while i < len(self.text) and self.text[i] in ' \t\r\n':
            i += 1
        return i

    def _scan_string(self, i):
        assert self.text[i] == '"'
        i += 1
        while i < len(self.text):
            ch = self.text[i]
            if ch == '\\':
                i += 2
                continue
            if ch == '"':
                return i + 1
            i += 1
        raise ValueError('unterminated JSON string')

    def _scan_scalar(self, i):
        start = i
        while i < len(self.text) and self.text[i] not in ',}] \t\r\n':
            i += 1
        return i if i > start else start + 1

    def _scan_value(self, pointer, i):
        i = self._skip_ws(i)
        if i >= len(self.text):
            raise ValueError('unexpected end of JSON')
        self.pointers[pointer] = i
        ch = self.text[i]
        if ch == '{':
            return self._scan_object(pointer, i + 1)
        if ch == '[':
            return self._scan_array(pointer, i + 1)
        if ch == '"':
            return self._scan_string(i)
        return self._scan_scalar(i)

    def _scan_object(self, pointer, i):
        i = self._skip_ws(i)
        if self.text[i] == '}':
            return i + 1
        while True:
            i = self._skip_ws(i)
            key_start = i
            key_end = self._scan_string(i)
            key = json.loads(self.text[key_start:key_end])
            i = self._skip_ws(key_end)
            if self.text[i] != ':':
                raise ValueError('expected colon')
            i = self._skip_ws(i + 1)
            child = pointer + '/' + _escape(key)
            i = self._scan_value(child, i)
            i = self._skip_ws(i)
            if self.text[i] == ',':
                i += 1
                continue
            if self.text[i] == '}':
                return i + 1
            raise ValueError('expected comma or closing brace')

    def _scan_array(self, pointer, i):
        i = self._skip_ws(i)
        if self.text[i] == ']':
            return i + 1
        index = 0
        while True:
            i = self._scan_value(f'{pointer}/{index}', i)
            index += 1
            i = self._skip_ws(i)
            if self.text[i] == ',':
                i += 1
                continue
            if self.text[i] == ']':
                return i + 1
            raise ValueError('expected comma or closing bracket')


def _escape(key):
    return key.replace('~', '~0').replace('/', '~1')


def load_json_text(text):
    """严格解析 JSON：拒绝重复键，返回 (data, PositionIndex)。"""
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f'duplicate key {key}')
            result[key] = value
        return result

    data = json.loads(text, object_pairs_hook=unique)
    return data, PositionIndex(text)
