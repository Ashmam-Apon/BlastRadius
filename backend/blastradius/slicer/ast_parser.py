from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import tree_sitter_python as tspython
import tree_sitter_typescript as tstypescript
from tree_sitter import Language as TSLLanguage, Node, Parser

from blastradius.schemas import Language, SymbolNode

_PY_LANGUAGE = TSLLanguage(tspython.language())
_TS_LANGUAGE = TSLLanguage(tstypescript.language_typescript())
_TSX_LANGUAGE = TSLLanguage(tstypescript.language_tsx())


@dataclass(frozen=True)
class RawCallSite:
    """Unresolved call site extracted from an AST function/method body."""

    caller_id: str
    callee_name: str
    qualifier: str | None
    call_site_line: int


@dataclass
class ParsedFile:
    """All symbols, imports, and unresolved call sites extracted from one file."""

    file_path: str
    language: Language
    symbols: list[SymbolNode] = field(default_factory=list)
    call_sites: list[RawCallSite] = field(default_factory=list)
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)
    # imports maps local identifier -> (module_specifier, original_symbol_or_None)


def detect_language(file_path: str | Path) -> Language | None:
    """Return the supported Language for a file extension, or None if unsupported."""
    suffix = Path(file_path).suffix.lower()
    if suffix == ".py":
        return Language.PYTHON
    if suffix in {".ts", ".tsx"}:
        return Language.TYPESCRIPT
    return None


def _get_parser(file_path: str, language: Language) -> Parser:
    if language == Language.PYTHON:
        return Parser(_PY_LANGUAGE)
    if file_path.lower().endswith(".tsx"):
        return Parser(_TSX_LANGUAGE)
    return Parser(_TS_LANGUAGE)


def _node_text(node: Node, source_bytes: bytes) -> str:
    return source_bytes[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _extract_signature(source_code: str, language: Language) -> str:
    """Extract a concise single-line function/method signature."""
    lines = [line.strip() for line in source_code.splitlines() if line.strip()]
    if not lines:
        return ""
    # Skip leading Python decorators to capture the actual def line when present.
    if language == Language.PYTHON:
        for line in lines:
            if line.startswith(("def ", "async def ")):
                return line.rstrip(":").strip()
    first = lines[0]
    if "{" in first:
        first = first.split("{", 1)[0].strip()
    return first


def _normalize_rel_path(file_path: str | Path) -> str:
    return Path(file_path).as_posix().lstrip("./")


def parse_file(file_path: Path, repo_root: Path) -> ParsedFile | None:
    """Parse a Python or TypeScript file on disk relative to repo_root."""
    rel_path = _normalize_rel_path(file_path.relative_to(repo_root))
    lang = detect_language(rel_path)
    if lang is None:
        return None
    source_text = file_path.read_text(encoding="utf-8", errors="replace")
    return parse_source(source_text, rel_path, lang)


def parse_source(source_text: str, rel_path: str, language: Language | None = None) -> ParsedFile:
    """Parse raw source code string into symbols, imports, and call sites."""
    norm_path = _normalize_rel_path(rel_path)
    lang = language or detect_language(norm_path)
    if lang is None:
        raise ValueError(f"Unsupported file extension for AST parsing: {rel_path}")

    source_bytes = source_text.encode("utf-8")
    parser = _get_parser(norm_path, lang)
    tree = parser.parse(source_bytes)
    parsed = ParsedFile(file_path=norm_path, language=lang)

    if lang == Language.PYTHON:
        _collect_python(tree.root_node, source_bytes, norm_path, parsed)
    else:
        _collect_typescript(tree.root_node, source_bytes, norm_path, parsed)

    return parsed


# ---------------------------------------------------------------------------
# Python AST traversal
# ---------------------------------------------------------------------------


def _collect_python(root: Node, src: bytes, rel_path: str, parsed: ParsedFile) -> None:
    for child in root.children:
        if child.type in {"import_statement", "import_from_statement"}:
            _parse_python_import(child, src, parsed.imports)
        elif child.type == "decorated_definition":
            definition = child.child_by_field_name("definition")
            if definition is None:
                continue
            if definition.type == "function_definition":
                _add_python_function(definition, child, None, src, rel_path, parsed)
            elif definition.type == "class_definition":
                _collect_python_class(definition, src, rel_path, parsed)
        elif child.type == "function_definition":
            _add_python_function(child, child, None, src, rel_path, parsed)
        elif child.type == "class_definition":
            _collect_python_class(child, src, rel_path, parsed)


def _collect_python_class(
    class_node: Node, src: bytes, rel_path: str, parsed: ParsedFile
) -> None:
    name_node = class_node.child_by_field_name("name")
    body_node = class_node.child_by_field_name("body")
    if name_node is None or body_node is None:
        return
    class_name = _node_text(name_node, src)
    for item in body_node.children:
        if item.type == "decorated_definition":
            definition = item.child_by_field_name("definition")
            if definition is not None and definition.type == "function_definition":
                _add_python_function(definition, item, class_name, src, rel_path, parsed)
        elif item.type == "function_definition":
            _add_python_function(item, item, class_name, src, rel_path, parsed)


def _add_python_function(
    func_node: Node,
    span_node: Node,
    class_name: str | None,
    src: bytes,
    rel_path: str,
    parsed: ParsedFile,
) -> None:
    name_node = func_node.child_by_field_name("name")
    if name_node is None:
        return
    func_name = _node_text(name_node, src)
    qualified = f"{class_name}.{func_name}" if class_name else func_name
    symbol_id = f"{rel_path}::{qualified}"
    source_code = _node_text(span_node, src)
    symbol = SymbolNode(
        symbol_id=symbol_id,
        name=qualified,
        file_path=rel_path,
        language=Language.PYTHON,
        start_line=span_node.start_point[0] + 1,
        end_line=span_node.end_point[0] + 1,
        signature=_extract_signature(source_code, Language.PYTHON),
        source_code=source_code,
        is_modified=False,
    )
    parsed.symbols.append(symbol)
    body = func_node.child_by_field_name("body")
    if body is not None:
        _collect_python_calls(body, src, symbol_id, parsed.call_sites)


def _collect_python_calls(
    node: Node, src: bytes, caller_id: str, out: list[RawCallSite]
) -> None:
    if node.type == "call":
        fn = node.child_by_field_name("function")
        if fn is not None:
            line = fn.start_point[0] + 1
            if fn.type == "identifier":
                out.append(RawCallSite(caller_id, _node_text(fn, src), None, line))
            elif fn.type == "attribute":
                attr = fn.child_by_field_name("attribute")
                obj = fn.child_by_field_name("object")
                if attr is not None:
                    qualifier = _node_text(obj, src) if obj is not None else None
                    out.append(RawCallSite(caller_id, _node_text(attr, src), qualifier, line))
    for child in node.children:
        _collect_python_calls(child, src, caller_id, out)


def _parse_python_import(
    node: Node, src: bytes, imports: dict[str, tuple[str, str | None]]
) -> None:
    text = _node_text(node, src).strip()
    if node.type == "import_statement":
        # e.g. "import pkg.mod as m" or "import pkg.mod"
        rest = text[len("import ") :].strip()
        for part in rest.split(","):
            part = part.strip()
            if not part:
                continue
            if " as " in part:
                mod, alias = [p.strip() for p in part.split(" as ", 1)]
                imports[alias] = (mod, None)
            else:
                top_name = part.split(".", 1)[0]
                imports[top_name] = (part, None)
    elif node.type == "import_from_statement" and " import " in text:
        head, tail = text.split(" import ", 1)
        module_name = head[len("from ") :].strip()
        tail = tail.strip().strip("()")
        for part in tail.split(","):
            part = part.strip()
            if not part or part == "*":
                continue
            if " as " in part:
                orig, alias = [p.strip() for p in part.split(" as ", 1)]
                imports[alias] = (module_name, orig)
            else:
                imports[part] = (module_name, part)


# ---------------------------------------------------------------------------
# TypeScript / TSX AST traversal
# ---------------------------------------------------------------------------


def _collect_typescript(root: Node, src: bytes, rel_path: str, parsed: ParsedFile) -> None:
    for child in root.children:
        if child.type == "import_statement":
            _parse_ts_import(child, src, parsed.imports)
        elif child.type == "export_statement":
            decl = child.child_by_field_name("declaration")
            if decl is not None:
                _handle_ts_declaration(decl, child, src, rel_path, parsed)
        else:
            _handle_ts_declaration(child, child, src, rel_path, parsed)


def _handle_ts_declaration(
    decl: Node, span_node: Node, src: bytes, rel_path: str, parsed: ParsedFile
) -> None:
    if decl.type in {"function_declaration", "generator_function_declaration"}:
        name_node = decl.child_by_field_name("name")
        body_node = decl.child_by_field_name("body")
        if name_node is not None:
            _add_ts_symbol(
                _node_text(name_node, src),
                span_node,
                body_node,
                src,
                rel_path,
                parsed,
            )
    elif decl.type == "class_declaration":
        _collect_ts_class(decl, src, rel_path, parsed)
    elif decl.type in {"lexical_declaration", "variable_declaration"}:
        for child in decl.children:
            if child.type != "variable_declarator":
                continue
            name_node = child.child_by_field_name("name")
            value_node = child.child_by_field_name("value")
            if (
                name_node is not None
                and value_node is not None
                and value_node.type in {"arrow_function", "function_expression", "function"}
            ):
                body_node = value_node.child_by_field_name("body")
                _add_ts_symbol(
                    _node_text(name_node, src),
                    span_node,
                    body_node,
                    src,
                    rel_path,
                    parsed,
                )


def _collect_ts_class(
    class_node: Node, src: bytes, rel_path: str, parsed: ParsedFile
) -> None:
    name_node = class_node.child_by_field_name("name")
    body_node = class_node.child_by_field_name("body")
    if name_node is None or body_node is None:
        return
    class_name = _node_text(name_node, src)
    for member in body_node.children:
        if member.type == "method_definition":
            m_name = member.child_by_field_name("name")
            m_body = member.child_by_field_name("body")
            if m_name is not None:
                _add_ts_symbol(
                    f"{class_name}.{_node_text(m_name, src)}",
                    member,
                    m_body,
                    src,
                    rel_path,
                    parsed,
                )


def _add_ts_symbol(
    qualified_name: str,
    span_node: Node,
    body_node: Node | None,
    src: bytes,
    rel_path: str,
    parsed: ParsedFile,
) -> None:
    symbol_id = f"{rel_path}::{qualified_name}"
    source_code = _node_text(span_node, src)
    symbol = SymbolNode(
        symbol_id=symbol_id,
        name=qualified_name,
        file_path=rel_path,
        language=Language.TYPESCRIPT,
        start_line=span_node.start_point[0] + 1,
        end_line=span_node.end_point[0] + 1,
        signature=_extract_signature(source_code, Language.TYPESCRIPT),
        source_code=source_code,
        is_modified=False,
    )
    parsed.symbols.append(symbol)
    if body_node is not None:
        _collect_ts_calls(body_node, src, symbol_id, parsed.call_sites)


def _collect_ts_calls(
    node: Node, src: bytes, caller_id: str, out: list[RawCallSite]
) -> None:
    if node.type == "call_expression":
        fn = node.child_by_field_name("function")
        if fn is not None:
            line = fn.start_point[0] + 1
            if fn.type == "identifier":
                out.append(RawCallSite(caller_id, _node_text(fn, src), None, line))
            elif fn.type == "member_expression":
                prop = fn.child_by_field_name("property")
                obj = fn.child_by_field_name("object")
                if prop is not None:
                    qualifier = _node_text(obj, src) if obj is not None else None
                    out.append(RawCallSite(caller_id, _node_text(prop, src), qualifier, line))
    for child in node.children:
        _collect_ts_calls(child, src, caller_id, out)


def _parse_ts_import(
    node: Node, src: bytes, imports: dict[str, tuple[str, str | None]]
) -> None:
    source_node = node.child_by_field_name("source")
    if source_node is None:
        return
    module_spec = _node_text(source_node, src).strip().strip("'\"")
    text = _node_text(node, src)
    if " from " not in text:
        return
    clause = text[len("import ") :].split(" from ", 1)[0].strip()
    if clause.startswith("type "):
        clause = clause[len("type ") :].strip()
    if "{" in clause and "}" in clause:
        before_brace, rest = clause.split("{", 1)
        default_name = before_brace.strip().rstrip(",").strip()
        if default_name:
            imports[default_name] = (module_spec, None)
        named_part = rest.split("}", 1)[0]
        for item in named_part.split(","):
            item = item.strip()
            if not item:
                continue
            if item.startswith("type "):
                item = item[len("type ") :].strip()
            if " as " in item:
                orig, alias = [p.strip() for p in item.split(" as ", 1)]
                imports[alias] = (module_spec, orig)
            else:
                imports[item] = (module_spec, item)
    elif clause.startswith("* as "):
        alias = clause[len("* as ") :].strip()
        imports[alias] = (module_spec, None)
    elif clause:
        imports[clause] = (module_spec, None)
