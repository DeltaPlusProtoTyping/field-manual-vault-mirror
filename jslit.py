"""Parse the JS object literals SvelteKit inlines into SSR pages (devalue output).

Handles unquoted keys, JSON-style strings, numbers, true/false/null, `void 0`,
and bare identifiers (IIFE parameter refs), which are returned as None.
"""
import json
import re

_NUM = re.compile(r'-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?')
_IDENT = re.compile(r'[A-Za-z_$][\w$]*')


class _P:
    def __init__(self, s, i):
        self.s, self.i = s, i

    def ws(self):
        s, i = self.s, self.i
        while i < len(s) and s[i] in ' \t\r\n':
            i += 1
        self.i = i

    def value(self):
        self.ws()
        c = self.s[self.i]
        if c == '{':
            return self.obj()
        if c == '[':
            return self.arr()
        if c in '"\'':
            return self.string()
        m = _NUM.match(self.s, self.i)
        if m and (c.isdigit() or c in '-.'):
            self.i = m.end()
            t = m.group()
            return float(t) if any(ch in t for ch in '.eE') else int(t)
        m = _IDENT.match(self.s, self.i)
        if m:
            self.i = m.end()
            w = m.group()
            if w == 'true':
                return True
            if w == 'false':
                return False
            if w == 'void':
                self.ws()
                self.value()
                return None
            if w == 'new':  # new Date("..."), new URL(...) etc.
                self.ws()
                _IDENT.match(self.s, self.i)
                self.i = _IDENT.match(self.s, self.i).end()
                self.ws()
                self.expect('(')
                args = []
                self.ws()
                while self.s[self.i] != ')':
                    args.append(self.value())
                    self.ws()
                    if self.s[self.i] == ',':
                        self.i += 1
                    self.ws()
                self.i += 1
                return args[0] if args else None
            return None  # null, undefined, or a parameter reference
        raise ValueError(f'unexpected {c!r} at {self.i}: {self.s[self.i:self.i+60]!r}')

    def expect(self, ch):
        self.ws()
        if self.s[self.i] != ch:
            raise ValueError(f'expected {ch!r} at {self.i}: {self.s[self.i:self.i+60]!r}')
        self.i += 1

    def string(self):
        s, q = self.s, self.s[self.i]
        j = self.i + 1
        while s[j] != q:
            j += 2 if s[j] == '\\' else 1
        raw = s[self.i + 1:j]
        self.i = j + 1
        if q == "'":
            raw = raw.replace("\\'", "'").replace('"', '\\"')
        return json.loads('"' + raw + '"')

    def key(self):
        self.ws()
        c = self.s[self.i]
        if c in '"\'':
            return self.string()
        m = _NUM.match(self.s, self.i) if c.isdigit() else _IDENT.match(self.s, self.i)
        self.i = m.end()
        return m.group()

    def obj(self):
        self.expect('{')
        out = {}
        self.ws()
        if self.s[self.i] == '}':
            self.i += 1
            return out
        while True:
            k = self.key()
            self.expect(':')
            out[k] = self.value()
            self.ws()
            if self.s[self.i] == ',':
                self.i += 1
                continue
            self.expect('}')
            return out

    def arr(self):
        self.expect('[')
        out = []
        self.ws()
        if self.s[self.i] == ']':
            self.i += 1
            return out
        while True:
            self.ws()
            if self.s[self.i] == ',':  # hole
                out.append(None)
                self.i += 1
                continue
            out.append(self.value())
            self.ws()
            if self.s[self.i] == ',':
                self.i += 1
                self.ws()
                if self.s[self.i] == ']':
                    self.i += 1
                    return out
                continue
            self.expect(']')
            return out


def parse_at(s, i):
    """Parse one literal starting at index i; returns (value, end_index)."""
    p = _P(s, i)
    v = p.value()
    return v, p.i


def page_data(html, marker):
    """Find the inlined data node containing `marker` (e.g. '{type:"data",data:{pub:')."""
    i = html.find(marker)
    if i < 0:
        return None
    v, _ = parse_at(html, i)
    return v.get('data')
