"""Leitura enxuta: esqueleto de codigo (assinaturas, sem corpos) e leitura por intervalo."""
from __future__ import annotations

import ast
import re
from pathlib import Path

from . import telemetry

SMALL_FILE_LINES = 200
MAX_RANGE_LINES = 400
BRACE_EXTS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".rs", ".go", ".java", ".cs",
              ".c", ".cpp", ".h", ".hpp", ".kt", ".kts"}
MIN_BODY_LINES = 5       # corpos de funcao ate N linhas ficam inteiros
DATA_BODY_LINES = 40     # interface/enum/struct/type ate N linhas ficam inteiros
CONTAINER = re.compile(r"\b(class|impl|namespace|mod|trait|module|object)\b")
DATA_LIKE = re.compile(r"\b(interface|enum|struct|type|union)\b")


class SkeletonError(Exception):
    pass


def resolve_in_root(path: str, root: Path) -> Path:
    """Impede que a tool MCP leia fora do projeto (../../.ssh/id_rsa)."""
    root = root.resolve()
    p = (root / path).resolve()
    if p != root and root not in p.parents:
        raise SkeletonError(f"caminho fora da raiz do projeto: {path}")
    if not p.is_file():
        raise SkeletonError(f"arquivo nao encontrado: {path}")
    return p


def _marker(a: int, b: int, hidden: str, indent: str, comment: str) -> str:
    return f"{indent}{comment} ... [linhas {a}-{b} omitidas | {telemetry.count_tokens(hidden)} tokens]"


def _fmt(n: int, text: str) -> str:
    return f"{n:>4}| {text.rstrip()[:200]}"


def skeleton_python(src: str) -> str:
    tree = ast.parse(src)
    lines = src.splitlines()
    out: list[str] = []

    def emit_range(a: int, b: int) -> None:
        for n in range(a, b + 1):
            out.append(_fmt(n, lines[n - 1]))

    def hide(a: int, b: int, indent: str) -> None:
        out.append(_fmt(a, _marker(a, b, "\n".join(lines[a - 1:b]), indent, "#")))

    def doc_first_line(node) -> str | None:
        d = ast.get_docstring(node, clean=True)
        return d.splitlines()[0] if d else None

    def visit(body: list[ast.stmt], indent: str) -> None:
        for node in body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                emit_range(node.lineno, node.end_lineno)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                first = node.body[0]
                if first.lineno == node.lineno:  # def f(): return 1
                    emit_range(start, node.end_lineno)
                    continue
                emit_range(start, first.lineno - 1)
                has_doc = (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                           and isinstance(first.value.value, str))
                inner = indent + "    "
                if has_doc:
                    out.append(_fmt(first.lineno, f'{inner}"""{doc_first_line(node)}"""'))
                rest = node.body[1:] if has_doc else node.body
                if not rest:
                    continue
                if isinstance(node, ast.ClassDef):
                    visit(rest, inner)
                else:
                    a, b = rest[0].lineno, node.end_lineno
                    if b - a + 1 > MIN_BODY_LINES:
                        hide(a, b, inner)
                    else:
                        emit_range(a, b)
            elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                out.append(_fmt(node.lineno, lines[node.lineno - 1]
                                + (" ..." if node.end_lineno > node.lineno else "")))
            elif isinstance(node, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                if node.end_lineno - node.lineno + 1 <= MIN_BODY_LINES:
                    emit_range(node.lineno, node.end_lineno)
                else:
                    out.append(_fmt(node.lineno, lines[node.lineno - 1]))
                    hide(node.lineno + 1, node.end_lineno, indent + "    ")

    mod_doc = doc_first_line(tree)
    if mod_doc:
        out.append(_fmt(1, f'"""{mod_doc}"""'))
    visit(tree.body, "")
    return "\n".join(out)


def _scan_blocks(text: str, ext: str) -> list[dict]:
    """Extrai blocos {..} como arvore, ignorando chaves em strings e comentarios."""
    roots: list[dict] = []
    stack: list[dict] = []
    line = 0
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        two = text[i:i + 2]
        if c == "\n":
            line += 1
        elif two == "//":
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif two == "/*":
            i += 2
            depth = 1
            nested = ext in (".kt", ".kts", ".rs")
            while i < n and depth > 0:
                if nested and text[i:i + 2] == "/*":
                    depth += 1
                    i += 2
                elif text[i:i + 2] == "*/":
                    depth -= 1
                    i += 2
                else:
                    line += text[i] == "\n"
                    i += 1
            continue
        elif text[i:i + 3] == '"""' and ext in (".kt", ".kts", ".java"):
            # Raw strings / text blocks nao processam escapes de barra invertida
            i += 3
            while i < n and text[i:i + 3] != '"""':
                line += text[i] == "\n"
                i += 1
            i += 3
            continue
        elif c in "\"'`":
            if c == "'" and ext == ".rs" and not re.match(r"'(\\.|[^\\'])'", text[i:i + 4]):
                i += 1  # lifetime ('a), nao string
                continue
            q = c
            i += 1
            while i < n and text[i] != q:
                if text[i] == "\\":
                    i += 1
                line += text[i] == "\n" if i < n else 0
                i += 1
        elif c == "{":
            stack.append({"s": line, "kids": []})
        elif c == "}" and stack:
            node = stack.pop()
            node["e"] = line
            (stack[-1]["kids"] if stack else roots).append(node)
        i += 1
    return roots


def skeleton_braces(src: str, ext: str) -> str:
    lines = src.splitlines()
    hidden: dict[int, int] = {}  # linha inicial oculta -> final (0-based, inclusive)

    def _clean(ln: str) -> str:
        # Remove literais de string antes do comentario // para evitar falsos positivos (ex: "https://")
        no_str = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', '""', ln)
        return no_str.split("//", 1)[0]

    def header(s: int) -> str:
        h = s
        while h > 0 and lines[h].strip() in ("{", ""):
            h -= 1
        cur = _clean(lines[h])
        chunk = [cur]
        bal = cur.count(")") - cur.count("(")
        while h > 0:
            prev = _clean(lines[h - 1]).strip()
            if not prev or prev.endswith(("{", "}", ";")):
                break
            cur_s = cur.strip()
            is_cont = (
                bal > 0
                or prev.endswith((",", ":", "("))
                or cur_s.startswith((":", "where ", "extends ", "implements "))
            )
            if not is_cont:
                break
            h -= 1
            cur = _clean(lines[h])
            chunk.append(cur)
            bal += cur.count(")") - cur.count("(")
        joined = " ".join(reversed(chunk))
        # Remove listas de parametros (...) para que nomes como `type: String` nao confundam DATA_LIKE
        prev_joined = None
        while prev_joined != joined:
            prev_joined = joined
            joined = re.sub(r"\([^()]*\)", "", joined)
        return joined

    def walk(nodes: list[dict]) -> None:
        for nd in nodes:
            s, e = nd["s"], nd["e"]
            span = e - s
            head = header(s)
            if CONTAINER.search(head) and not DATA_LIKE.search(head):
                walk(nd["kids"])
            elif span > (DATA_BODY_LINES if DATA_LIKE.search(head) else MIN_BODY_LINES):
                if span > 1:
                    hidden[s + 1] = e - 1

    walk(_scan_blocks(src, ext))
    out: list[str] = []
    i = 0
    while i < len(lines):
        if i in hidden:
            j = hidden[i]
            indent = re.match(r"\s*", lines[i]).group()
            out.append(_fmt(i + 1, _marker(i + 1, j + 1, "\n".join(lines[i:j + 1]), indent, "//")))
            i = j + 1
            continue
        if lines[i].strip():
            out.append(_fmt(i + 1, lines[i]))
        i += 1
    return "\n".join(out)


def read_skeleton(path: str, root: Path, agent_dir: Path | None = None) -> str:
    p = resolve_in_root(path, root)
    raw = p.read_text(encoding="utf-8", errors="replace")
    n_lines = len(raw.splitlines())
    ext = p.suffix.lower()
    if n_lines <= SMALL_FILE_LINES:
        out = f"[arquivo pequeno, {n_lines} linhas: conteudo integral]\n{raw}"
    elif ext == ".py":
        try:
            out = skeleton_python(raw)
        except SyntaxError as e:
            raise SkeletonError(f"python invalido ({e.msg}, linha {e.lineno}); use read_lines")
    elif ext in BRACE_EXTS:
        out = skeleton_braces(raw, ext)
    else:
        raise SkeletonError(f"extensao {ext or '(nenhuma)'} sem suporte; use read_lines")
    raw_tok, out_tok = telemetry.count_tokens(raw), telemetry.count_tokens(out)
    if n_lines > SMALL_FILE_LINES and out_tok >= raw_tok * 0.9:
        out = f"[esqueleto nao economiza; conteudo integral]\n{raw}"  # evita inflacao
        out_tok = telemetry.count_tokens(out)
    if agent_dir is not None:
        telemetry.record(agent_dir / "metrics.jsonl", f"skeleton: {path}",
                         telemetry.Usage(input_uncached=out_tok),
                         telemetry.Usage(input_uncached=raw_tok))
    return out


def read_lines(path: str, start: int, end: int, root: Path,
               agent_dir: Path | None = None) -> str:
    p = resolve_in_root(path, root)
    raw = p.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    start = max(1, start)
    end = min(len(lines), end, start + MAX_RANGE_LINES - 1)
    if start > end:
        raise SkeletonError(f"intervalo invalido; arquivo tem {len(lines)} linhas")
    out = "\n".join(f"{n:>4}| {lines[n - 1]}" for n in range(start, end + 1))
    if agent_dir is not None:
        telemetry.record(agent_dir / "metrics.jsonl", f"read_lines: {path}:{start}-{end}",
                         telemetry.Usage(input_uncached=telemetry.count_tokens(out)),
                         telemetry.Usage(input_uncached=telemetry.count_tokens(raw)))
    return out
