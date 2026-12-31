"""Lexer propio de líneas de comando. No ejecuta nada."""

from __future__ import annotations

from dataclasses import dataclass


class Unknown(Exception):
    """El comando no se puede clasificar con certeza."""


@dataclass(frozen=True)
class Segment:
    argv: tuple[str, ...]
    assignments: tuple[str, ...]
    nested: bool
    start: int
    end: int
    inner: tuple[Segment, ...] = ()


@dataclass(frozen=True)
class Parse:
    segments: tuple[Segment, ...]
    unknown: bool


_OPERATORS = ("&&", "||", ";;", "|&", "|", "&", ";", "(", ")", "\n")
_SHELLS = {"bash", "sh", "zsh", "dash"}


def parse(command: str) -> Parse:
    lexer = _Lexer(command)
    try:
        segments = lexer.parse_list(None, nested=False, depth=0)
        lexer.skip_space()
        if lexer.i != len(command):
            raise Unknown
        return Parse(tuple(segments), False)
    except Unknown:
        return Parse((), True)


class _Lexer:
    def __init__(self, text: str) -> None:
        self.text = text
        self.i = 0

    def parse_list(self, stop: str | None, nested: bool, depth: int) -> list[Segment]:
        found: list[Segment] = []
        while True:
            self.skip_space()
            if self.i >= len(self.text):
                if stop is not None:
                    raise Unknown
                return found
            if stop is not None and self.text.startswith(stop, self.i):
                return found
            if self._peek_op() in {";", "&&", "||", "|", "|&", "&", "\n", ";;"}:
                self._take_op()
                continue
            found.append(self.parse_segment(nested, depth))
            self.skip_space()
            op = self._peek_op()
            if op in {";", "&&", "||", "|", "|&", "&", "\n", ";;"}:
                self._take_op()
                continue
            if stop is not None and self.text.startswith(stop, self.i):
                return found
            if self.i >= len(self.text):
                if stop is not None:
                    raise Unknown
                return found
            if op == ")":
                if stop == ")":
                    return found
                raise Unknown

    def parse_segment(self, nested: bool, depth: int) -> Segment:
        self.skip_space()
        start = self.i
        if self._peek_op() == "(":
            if depth >= 4:
                raise Unknown
            self.i += 1
            inner = self.parse_list(")", nested=True, depth=depth + 1)
            if not self.text.startswith(")", self.i):
                raise Unknown
            self.i += 1
            return Segment((), (), True, start, self.i, tuple(inner))
        assignments: list[str] = []
        argv: list[str] = []
        nested_parts: list[Segment] = []
        saw_nested = nested
        while self.i < len(self.text):
            self.skip_space_not_newline()
            if self.i >= len(self.text) or self._at_break():
                break
            if self._at_redir():
                self._take_redir()
                continue
            word, word_inner, word_nested = self._read_word(depth)
            nested_parts.extend(word_inner)
            saw_nested = saw_nested or word_nested
            if not argv and _is_assignment(word):
                assignments.append(word.split("=", 1)[0])
                continue
            argv.append(word)
        if not argv and not assignments and not nested_parts:
            raise Unknown
        extra, extra_nested = self._shell_inner(argv, depth)
        nested_parts.extend(extra)
        saw_nested = saw_nested or extra_nested
        return Segment(
            tuple(argv),
            tuple(assignments),
            saw_nested,
            start,
            self.i,
            tuple(nested_parts),
        )

    def skip_space(self) -> None:
        while self.i < len(self.text) and self.text[self.i] in " \t":
            self.i += 1

    def skip_space_not_newline(self) -> None:
        while self.i < len(self.text) and self.text[self.i] in " \t":
            self.i += 1

    def _at_break(self) -> bool:
        if self.text[self.i] == "\n":
            return True
        return self._peek_op() in {"&&", "||", "|", "|&", "&", ";", ";;", ")", "("}

    def _peek_op(self) -> str | None:
        if self.i >= len(self.text):
            return None
        for op in _OPERATORS:
            if self.text.startswith(op, self.i):
                return op
        return None

    def _take_op(self) -> str:
        op = self._peek_op()
        if op is None:
            raise Unknown
        self.i += len(op)
        return op

    def _at_redir(self) -> bool:
        j = self.i
        if j < len(self.text) and self.text[j].isdigit():
            while j < len(self.text) and self.text[j].isdigit():
                j += 1
        return j < len(self.text) and self.text[j] in "<>"

    def _take_redir(self) -> None:
        while self.i < len(self.text) and self.text[self.i].isdigit():
            self.i += 1
        if self.text.startswith("<<", self.i) or self.text.startswith("<(", self.i):
            raise Unknown
        for token in (">>", ">&", "<&", "<>", ">|", ">", "<"):
            if self.text.startswith(token, self.i):
                self.i += len(token)
                break
        else:
            raise Unknown
        self.skip_space_not_newline()
        if self.i >= len(self.text) or self._at_break() or self._at_redir():
            raise Unknown
        self._read_word(0)

    def _read_word(self, depth: int) -> tuple[str, list[Segment], bool]:
        if self.i >= len(self.text):
            raise Unknown
        chars: list[str] = []
        inner: list[Segment] = []
        nested = False
        while self.i < len(self.text):
            ch = self.text[self.i]
            if ch in " \t\n" or self._at_break() or (self._at_redir() and not chars):
                break
            if ch in "<>" and chars:
                break
            if ch == "'":
                chars.append(self._single())
                continue
            if ch == '"':
                piece, piece_inner, piece_nested = self._double(depth)
                chars.append(piece)
                inner.extend(piece_inner)
                nested = nested or piece_nested
                continue
            if (
                ch == "`"
                or self.text.startswith("<(", self.i)
                or self.text.startswith(">(", self.i)
            ):
                raise Unknown
            if self.text.startswith("$(", self.i):
                piece_inner, piece_nested = self._subst(depth)
                inner.extend(piece_inner)
                nested = True
                chars.append("$(…)")
                continue
            if ch == "\\" and self.i + 1 < len(self.text):
                chars.append(self.text[self.i + 1])
                self.i += 2
                continue
            chars.append(ch)
            self.i += 1
        if not chars and not inner:
            raise Unknown
        return "".join(chars), inner, nested

    def _single(self) -> str:
        self.i += 1
        start = self.i
        while self.i < len(self.text) and self.text[self.i] != "'":
            self.i += 1
        if self.i >= len(self.text):
            raise Unknown
        value = self.text[start : self.i]
        self.i += 1
        return value

    def _double(self, depth: int) -> tuple[str, list[Segment], bool]:
        self.i += 1
        chars: list[str] = []
        inner: list[Segment] = []
        nested = False
        while self.i < len(self.text) and self.text[self.i] != '"':
            if self.text[self.i] == "`":
                raise Unknown
            if self.text.startswith("$(", self.i):
                piece_inner, piece_nested = self._subst(depth)
                inner.extend(piece_inner)
                nested = True
                chars.append("$(…)")
                continue
            if self.text[self.i] == "\\" and self.i + 1 < len(self.text):
                chars.append(self.text[self.i + 1])
                self.i += 2
                continue
            chars.append(self.text[self.i])
            self.i += 1
        if self.i >= len(self.text):
            raise Unknown
        self.i += 1
        return "".join(chars), inner, nested

    def _subst(self, depth: int) -> tuple[list[Segment], bool]:
        if depth >= 4:
            raise Unknown
        self.i += 2
        inner = self.parse_list(")", nested=True, depth=depth + 1)
        if not self.text.startswith(")", self.i):
            raise Unknown
        self.i += 1
        return inner, True

    def _shell_inner(self, argv: list[str], depth: int) -> tuple[list[Segment], bool]:
        if not argv:
            return [], False
        name = argv[0].rsplit("/", 1)[-1]
        if name not in _SHELLS:
            return [], False
        try:
            flag = argv.index("-c")
        except ValueError:
            return [], False
        if flag + 1 >= len(argv):
            raise Unknown
        if depth >= 4:
            raise Unknown
        inner = parse(argv[flag + 1])
        if inner.unknown:
            raise Unknown
        nested = tuple(
            Segment(
                item.argv,
                item.assignments,
                True,
                item.start,
                item.end,
                item.inner,
            )
            for item in inner.segments
        )
        return list(nested), True


def _is_assignment(word: str) -> bool:
    if "=" not in word or word.startswith("="):
        return False
    name = word.split("=", 1)[0]
    if not name or not (name[0].isalpha() or name[0] == "_"):
        return False
    return all(ch.isalnum() or ch == "_" for ch in name)
