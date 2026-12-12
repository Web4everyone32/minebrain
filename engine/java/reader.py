"""A Brigadier-compatible string reader (cursor over a command line)."""

from __future__ import annotations


class ArgumentError(ValueError):
    def __init__(self, message: str, cursor: int) -> None:
        super().__init__(message)
        self.message = message
        self.cursor = cursor


_UNQUOTED = set("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_-.+")
_NUMBER = set("0123456789.-")


class StringReader:
    def __init__(self, text: str, cursor: int = 0) -> None:
        self.text = text
        self.cursor = cursor

    # ---- basics ----------------------------------------------------------
    def can_read(self, n: int = 1) -> bool:
        return self.cursor + n <= len(self.text)

    def peek(self, offset: int = 0) -> str:
        return self.text[self.cursor + offset]

    def read(self) -> str:
        c = self.text[self.cursor]
        self.cursor += 1
        return c

    def skip(self) -> None:
        self.cursor += 1

    @property
    def remaining(self) -> str:
        return self.text[self.cursor:]

    def error(self, message: str) -> ArgumentError:
        return ArgumentError(message, self.cursor)

    def expect(self, c: str) -> None:
        if not self.can_read() or self.peek() != c:
            raise self.error(f"expected {c!r}")
        self.skip()

    def skip_whitespace(self) -> None:
        while self.can_read() and self.peek() == " ":
            self.skip()

    # ---- tokens ----------------------------------------------------------
    def read_unquoted(self) -> str:
        start = self.cursor
        while self.can_read() and self.peek() in _UNQUOTED:
            self.skip()
        return self.text[start:self.cursor]

    def read_quoted(self) -> str:
        if not self.can_read():
            return ""
        quote = self.peek()
        if quote not in "\"'":
            raise self.error("expected quote to start a string")
        self.skip()
        out: list[str] = []
        escaped = False
        while self.can_read():
            c = self.read()
            if escaped:
                if c not in (quote, "\\"):
                    self.cursor -= 1
                    raise self.error(f"invalid escape sequence \\{c}")
                out.append(c)
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == quote:
                return "".join(out)
            else:
                out.append(c)
        raise self.error("unclosed quoted string")

    def read_string(self) -> str:
        if self.can_read() and self.peek() in "\"'":
            return self.read_quoted()
        return self.read_unquoted()

    def _read_number_text(self) -> str:
        start = self.cursor
        while self.can_read() and self.peek() in _NUMBER:
            # stop before a range operator "..", e.g. "1..5"
            if self.peek() == "." and self.can_read(2) and self.peek(1) == ".":
                break
            self.skip()
        return self.text[start:self.cursor]

    def read_int(self) -> int:
        start = self.cursor
        s = self._read_number_text()
        if not s:
            raise self.error("expected integer")
        try:
            return int(s)
        except ValueError:
            self.cursor = start
            raise self.error(f"invalid integer {s!r}") from None

    def read_float(self) -> float:
        start = self.cursor
        s = self._read_number_text()
        if not s:
            raise self.error("expected number")
        try:
            return float(s)
        except ValueError:
            self.cursor = start
            raise self.error(f"invalid number {s!r}") from None

    def read_bool(self) -> bool:
        start = self.cursor
        s = self.read_string()
        if s == "true":
            return True
        if s == "false":
            return False
        self.cursor = start
        raise self.error(f"invalid boolean {s!r}")

    def read_balanced(self) -> str:
        """Read one SNBT/JSON-like value: a bracketed block or a bare token.

        Tracks (), [] and {} nesting and quoted strings, so spaces inside
        brackets do not end the value.
        """
        start = self.cursor
        if not self.can_read():
            raise self.error("expected a value")
        if self.peek() in "\"'":
            self.read_quoted()
            return self.text[start:self.cursor]
        stack: list[str] = []
        pairs = {"{": "}", "[": "]", "(": ")"}
        while self.can_read():
            c = self.peek()
            if c in "\"'":
                self.read_quoted()
                continue
            if c in pairs:
                stack.append(pairs[c])
            elif c in pairs.values():
                if not stack:
                    break
                if stack.pop() != c:
                    raise self.error(f"mismatched bracket {c!r}")
            elif c == " " and not stack:
                break
            self.skip()
        if stack:
            raise self.error(f"unclosed bracket, expected {stack[-1]!r}")
        if self.cursor == start:
            raise self.error("expected a value")
        return self.text[start:self.cursor]
