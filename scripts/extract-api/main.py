#!/usr/bin/env python3
"""Extract the public Poli Page Python SDK surface into MDX reference pages.

Output shape matches the Poli Page SDK docs convention (§2c/§4): one MDX file
per public method under `docs/src/content/docs/reference/methods/`, plus
`client.mdx`, `types.mdx`, `errors.mdx`, `runtime-support.mdx`, and an
`_meta.json` sidecar.

Implementation: stdlib `ast`. No third-party deps — keeps the CI step lean
and avoids pulling griffe into the docs build.

Which methods, params and error codes exist comes from the API contract's
`contract.json`: the file `POLI_CONTRACT` names, else the one of the commit
`api-contract.pin` names, downloaded. `surface.map` maps the contract's names
to the SDK's classes. Signatures, types and docstrings come from the source.
The build fails on a method or param the SDK lacks and on a code that has no
docstring in `error_codes.py`.

Source of truth for code examples: `examples/` at the repo root. A method page
embeds `examples/<namespace>_<function>.py` verbatim, else the first example
that calls the method by that name (`documents.verify_file(`); the build fails
without one.
"""

from __future__ import annotations

import ast
import datetime as dt
import json
import os
import re
import shutil
import sys
import textwrap
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parent.parent
SRC_ROOT = REPO_ROOT / "src" / "poli_page"
EXAMPLES_DIR = REPO_ROOT / "examples"
REFERENCE_OUT = REPO_ROOT / "docs" / "src" / "content" / "docs" / "reference"
EXTRACTOR_VERSION = "0.2.0"

CONTRACT_URL = "https://raw.githubusercontent.com/poli-page/api-contract/{commit}/contract.json"

# The SDK codes a method can raise, by the function it reaches that raises them.
# Every method with a route can also raise `network_error` and `timeout`.
SDK_CODES_BY_CALL = {
    "_require_project_mode": "PROJECT_REQUIRED_FOR_DOCUMENT",
    "_request_json": "invalid_response",
    "_fetch_bytes": "DOWNLOAD_FAILED",
    "_PdfStreamContext": "DOWNLOAD_FAILED",
    "_sha256_hex_of_file": "io_error",
    "_open_part": "io_error",
}

# ParamsTable prose by param name; `PARAM_OVERRIDES` is by (method, param).
PARAM_DOCS = {
    "input": "Render input: the fields below.",
    "id": "The `document_id` of the stored document.",
    "options": "Optional thumbnail options: the fields below. Unset options take the API's defaults.",
    "sha256": "SHA-256 of the PDF, 64 lowercase hex characters. Sent as given; the API validates it.",
    "data": "The bytes of the PDF. Hashed locally with SHA-256, never uploaded.",
    "path": "Path of the PDF. Read in chunks, hashed locally with SHA-256, never uploaded. "
    "Regular files only.",
    "client": "A `PoliPage` instance.",
}
PARAM_OVERRIDES = {
    ("documents.get", "id"): "The `document_id` returned by a prior `render.document` call.",
    ("documents.preview", "id"): "The `document_id` of the stored document to preview.",
    ("documents.delete", "id"): "The `document_id` of the stored document to delete.",
    ("documents.proof", "id"): "The `document_id` of the stored document. "
    "A deleted or expired document is answered too.",
    ("render_to_file", "path"): "Destination path. Parent directories are created automatically.",
}

RETURN_DOCS = {
    "render.pdf": "the rendered PDF as raw bytes.",
    "render.pdf_stream": "a context manager yielding `Iterator[bytes]` chunks of the PDF stream.",
    "render.document": "a `DocumentDescriptor` whose `download_pdf()` fetches the bytes on demand.",
    "render.preview": "a `DocumentPreviewResult` with `html` and `page_count`; nothing is stored.",
    "documents.get": "a `DocumentDescriptor` refreshed with a new `presigned_pdf_url` "
    "(15-minute TTL).",
    "documents.preview": "a `DocumentPreviewResult` with `html` and `page_count`.",
    "documents.thumbnails": "a list of `Thumbnail` objects in page order, base64-encoded.",
    "documents.delete": "`None`. The PDF is purged; metadata is retained for audit. "
    "An already-deleted document is not an error.",
    "documents.proof": "a `DocumentProofResult`: the `proof` and the same payload signed as "
    "a compact `jws`.",
    "documents.verify": "a `VerifyResult`: the `matches`, newest first (empty when no document "
    "has this hash).",
    "documents.verify_bytes": "a `VerifyResult`, as `documents.verify`, for the SHA-256 of `data`.",
    "documents.verify_file": "a `VerifyResult`, as `documents.verify`, for the SHA-256 of "
    "the file.",
    "auth.whoami": "an `Identity`: the key's `auth`, `key` and `org`.",
    "render_to_file": "`None`. The PDF is streamed to disk at `path`.",
}

# Return types and signatures that name a private helper, as the caller sees them.
PUBLIC_RETURNS = {"render.pdf_stream": "ContextManager[Iterator[bytes]]"}

NAMESPACE_DOCS = {
    "render": "render PDFs (in memory, streaming, or to a stored document), or preview the HTML.",
    "documents": "fetch, preview, thumbnail, prove, verify or delete stored documents.",
    "auth": "who the API key is.",
}

# The errors page's sections, by HTTP status; 500 and above is "Server".
STATUS_SECTIONS = {
    400: "Validation",
    413: "Validation",
    401: "Authentication",
    403: "Permission",
    404: "Not found",
    410: "Not found",
    429: "Rate and quota",
}
ERROR_SECTIONS = [
    "SDK-internal",
    "Validation",
    "Authentication",
    "Permission",
    "Not found",
    "Rate and quota",
    "Server",
    "Other",
]


# ----------------------------------------------------------------------------
# AST helpers
# ----------------------------------------------------------------------------


@dataclass(slots=True)
class Field:
    name: str
    type: str
    required: bool
    doc: str


@dataclass(slots=True)
class Method:
    name: str
    slug: str
    namespace: str
    func: ast.FunctionDef
    owner: str
    contract: dict[str, Any] | None
    route: str = ""


@dataclass(slots=True)
class Sources:
    """The parsed SDK: classes (and `fs` under `FS`) with their functions, and `types.py`."""

    classes: dict[str, dict[str, ast.FunctionDef]]
    typed_dicts: dict[str, list[Field]]
    type_docs: dict[str, str]
    surface: dict[str, Any]


FS = "fs"


def _parse_module(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _unparse(node: ast.AST | None) -> str:
    return "" if node is None else ast.unparse(node)


def _fold(name: str) -> str:
    """One spelling of a name: `pdfStream` and `pdf_stream`, as the census compares them."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


def _format_signature(name: str, func: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    # Strip `self` / `cls` from the rendered signature; callers don't pass it.
    args = func.args
    parts: list[str] = []

    posonly = list(args.posonlyargs)
    pos = list(args.args)
    if posonly and posonly[0].arg in {"self", "cls"}:
        posonly = posonly[1:]
    if not posonly and pos and pos[0].arg in {"self", "cls"}:
        pos = pos[1:]

    defaults_all = list(args.defaults)
    total_with_defaults = len(posonly) + len(pos)
    pad = total_with_defaults - len(defaults_all)
    defaults: list[ast.expr | None] = [None] * pad + defaults_all

    flat = list(posonly) + list(pos)
    for arg, default in zip(flat, defaults, strict=True):
        rendered = arg.arg
        if arg.annotation is not None:
            rendered += f": {_unparse(arg.annotation)}"
        if default is not None:
            rendered += f" = {_unparse(default)}"
        parts.append(rendered)

    if args.vararg is not None:
        v = args.vararg
        s = f"*{v.arg}"
        if v.annotation is not None:
            s += f": {_unparse(v.annotation)}"
        parts.append(s)
    elif args.kwonlyargs:
        parts.append("*")

    for kw_arg, kw_default in zip(args.kwonlyargs, args.kw_defaults, strict=True):
        s = kw_arg.arg
        if kw_arg.annotation is not None:
            s += f": {_unparse(kw_arg.annotation)}"
        if kw_default is not None:
            s += f" = {_unparse(kw_default)}"
        parts.append(s)

    if args.kwarg is not None:
        k = args.kwarg
        s = f"**{k.arg}"
        if k.annotation is not None:
            s += f": {_unparse(k.annotation)}"
        parts.append(s)

    sig = f"{name}({', '.join(parts)})"
    if func.returns is not None:
        sig += f" -> {_unparse(func.returns)}"
    if isinstance(func, ast.AsyncFunctionDef):
        sig = f"async {sig}"
    return sig


def _collect_class_doc(mod_path: Path, class_name: str) -> str:
    tree = _parse_module(mod_path)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            return ast.get_docstring(node) or ""
    return ""


def _functions(body: list[ast.stmt]) -> dict[str, ast.FunctionDef]:
    # The async forms are left out: the pages show the sync client.
    return {node.name: node for node in body if isinstance(node, ast.FunctionDef)}


def _attribute_docs(body: list[ast.stmt]) -> dict[str, str]:
    """The docstring written under each assignment of a module or class body."""
    docs: dict[str, str] = {}
    for node, after in zip(body, [*body[1:], ast.Pass()], strict=True):
        if isinstance(node, ast.AnnAssign):
            target = node.target
        elif isinstance(node, ast.Assign):
            target = node.targets[0]
        else:
            continue
        if (
            isinstance(target, ast.Name)
            and isinstance(after, ast.Expr)
            and isinstance(after.value, ast.Constant)
            and isinstance(after.value.value, str)
        ):
            docs[target.id] = " ".join(after.value.value.split())
    return docs


def _field(node: ast.AnnAssign, total: bool, docs: dict[str, str]) -> Field:
    name = _unparse(node.target)
    annotation = node.annotation
    required = total
    if isinstance(annotation, ast.Subscript) and _unparse(annotation.value) in {
        "Required",
        "NotRequired",
    }:
        required = _unparse(annotation.value) == "Required"
        annotation = annotation.slice
    return Field(name, _unparse(annotation), required, docs.get(name, ""))


def _read_sources() -> Sources:
    surface = json.loads((REPO_ROOT / "surface.map").read_text(encoding="utf-8"))
    classes: dict[str, dict[str, ast.FunctionDef]] = {}
    for file in surface["files"]:
        for node in _parse_module(REPO_ROOT / file).body:
            if isinstance(node, ast.ClassDef):
                classes[node.name] = _functions(node.body)
    classes[FS] = _functions(_parse_module(SRC_ROOT / "fs.py").body)

    types = _parse_module(SRC_ROOT / "types.py").body
    attribute_docs = _attribute_docs(types)
    typed_dicts: dict[str, list[Field]] = {}
    type_docs: dict[str, str] = {}
    for node in types:
        if isinstance(node, ast.ClassDef):
            type_docs[node.name] = ast.get_docstring(node) or ""
            if any(_unparse(base) == "TypedDict" for base in node.bases):
                total = not any(k.arg == "total" for k in node.keywords)
                docs = _attribute_docs(node.body)
                typed_dicts[node.name] = [
                    _field(child, total, docs)
                    for child in node.body
                    if isinstance(child, ast.AnnAssign)
                ]
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    type_docs[target.id] = attribute_docs.get(target.id, "")
    type_docs = {name: doc for name, doc in type_docs.items() if not name.startswith("_")}
    return Sources(classes, typed_dicts, type_docs, surface)


# ----------------------------------------------------------------------------
# Contract
# ----------------------------------------------------------------------------


def _load_contract() -> dict[str, Any]:
    path = os.environ.get("POLI_CONTRACT")
    if path:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    commit = (REPO_ROOT / "api-contract.pin").read_text(encoding="utf-8").split()[0]
    url = CONTRACT_URL.format(commit=commit)
    attempt = 0
    while True:
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                return json.loads(response.read())
        except OSError as exc:
            if attempt == 3:
                raise SystemExit(f"extractor: cannot download {url}: {exc}") from exc
        time.sleep(2**attempt)
        attempt += 1


def _reached(method: Method, sources: Sources) -> tuple[set[str], list[tuple[str, str]]]:
    """What `method` calls, through the sync namespaces' public methods.

    Returns the names called and the (class, function) pairs walked into.
    """
    called: set[str] = set()
    walked: list[tuple[str, str]] = []
    todo = [(method.owner, method.func)]
    while todo:
        owner, func = todo.pop(0)
        for node in ast.walk(func):
            if not isinstance(node, ast.Call):
                continue
            parts = _unparse(node.func).split(".")
            called.add(parts[-1])
            target = ""
            if parts[:-1] == ["self"]:
                target = owner
            elif len(parts) == 3 and parts[0] == "client" and parts[1] in sources.surface["types"]:
                target = sources.surface["types"][parts[1]][0]
            found = sources.classes.get(target, {}).get(parts[-1])
            if found is not None and (target, parts[-1]) not in walked:
                walked.append((target, parts[-1]))
                todo.append((target, found))
    return called, walked


def _methods(contract: dict[str, Any], sources: Sources) -> list[Method]:
    """The contract's methods and local helpers, then the helpers of `fs.py`."""
    listed = [(entry["method"], entry) for entry in contract["sdkMethods"]]
    listed += [(name, None) for name in contract["localHelpers"]]
    namespaces = list(sources.surface["types"])
    methods: list[Method] = []
    for contract_name, entry in listed:
        namespace, _, wanted = contract_name.partition(".")
        owner = sources.surface["types"].get(namespace, [""])[0]
        functions = sources.classes.get(owner, {})
        func = next(
            (f for f in functions if not f.startswith("_") and _fold(f) == _fold(wanted)), None
        )
        if func is None:
            raise SystemExit(f"extractor: the SDK has no method for {contract_name}")
        methods.append(
            Method(
                name=f"{namespace}.{func}",
                # The page name `check-consumer.py docs` expects.
                slug=re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", contract_name)
                .replace(".", "-")
                .lower(),
                namespace=namespace,
                func=functions[func],
                owner=owner,
                contract=entry,
                route=entry["route"] if entry else "",
            )
        )
    methods.sort(key=lambda m: namespaces.index(m.namespace))
    methods += [
        Method(
            name=name,
            slug=name.replace("_", "-"),
            namespace=FS,
            func=func,
            owner=FS,
            contract=None,
        )
        for name, func in sources.classes[FS].items()
        if not name.startswith(("_", "async_"))
    ]

    # A helper has the route of the contract method it calls.
    routes = {(m.owner, m.func.name): m.route for m in methods if m.contract}
    for method in methods:
        if not method.route:
            _, walked = _reached(method, sources)
            method.route = next((routes[pair] for pair in walked if pair in routes), "")
        # Without one, the page would silently lose the API's codes.
        if not method.route:
            raise SystemExit(f"extractor: no route found for {method.name}")

    called = set().union(*(_reached(method, sources)[0] for method in methods))
    unused = [name for name in SDK_CODES_BY_CALL if name not in called]
    if unused:
        raise SystemExit(f"extractor: no method calls {', '.join(unused)} (SDK_CODES_BY_CALL)")
    return methods


def _code_docs() -> dict[str, str]:
    """{code: docstring} of the constants of `error_codes.py`."""
    body = _parse_module(SRC_ROOT / "error_codes.py").body
    docs = _attribute_docs(body)
    return {
        node.value.value: docs.get(node.targets[0].id, "")
        for node in body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }


def _error_rows(codes: list[str], docs: dict[str, str]) -> list[dict[str, str]]:
    missing = [code for code in codes if not docs.get(code)]
    if missing:
        raise SystemExit(
            f"extractor: no docstring in error_codes.py for {', '.join(sorted(set(missing)))}"
        )
    return [{"code": code, "when": docs[code]} for code in codes]


def _method_codes(method: Method, contract: dict[str, Any], sources: Sources) -> list[str]:
    codes = [
        row["code"]
        for row in contract["errors"]
        if f"{row['method']} {row['route']}" == method.route
    ]
    if method.route:
        codes += ["network_error", "timeout"]
    called, _ = _reached(method, sources)
    codes += [code for name, code in SDK_CODES_BY_CALL.items() if name in called]
    return list(dict.fromkeys(codes))


def _sections(contract: dict[str, Any]) -> dict[str, list[str]]:
    """The codes of the errors page, by section."""
    api_codes = {**contract["policy"]["apiCodes"], **contract["reservedCodes"]}
    sdk_codes = set(contract["policy"]["sdkErrors"]) - set(api_codes)
    # Only the SDKs with cancellation raise `aborted`.
    if "python" not in contract["policy"]["cancellationSdks"]:
        sdk_codes.discard("aborted")
    sections: dict[str, list[str]] = {name: [] for name in ERROR_SECTIONS}
    sections["SDK-internal"] = sorted(sdk_codes)
    for code, status in sorted(api_codes.items(), key=lambda item: (item[1], item[0])):
        section = STATUS_SECTIONS.get(status, "Server" if status >= 500 else "Other")
        sections[section].append(code)
    return {name: codes for name, codes in sections.items() if codes}


# ----------------------------------------------------------------------------
# MDX builders
# ----------------------------------------------------------------------------


def _mdx_escape_for_jsx_string(s: str) -> str:
    return s.replace("\\", "\\\\").replace("`", "\\`")


def _yaml_quote(s: str) -> str:
    """Wrap a string for safe YAML frontmatter.

    Double-quote and escape backslashes + double quotes. Handles colons,
    leading dashes, and other YAML metacharacters that would otherwise
    require careful unquoted handling.
    """
    escaped = s.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _docstring_first_line(doc: str) -> str:
    doc = (doc or "").strip()
    if not doc:
        return "(no description)"
    # First sentence, or first non-empty line — whichever is shorter.
    first_para = doc.split("\n\n", 1)[0].strip().replace("\n", " ")
    # Truncate at first sentence boundary if present.
    m = re.search(r"\.(?:\s|$)", first_para)
    if m:
        return first_para[: m.end()].strip()
    return first_para


def _example_block(method: Method) -> str:
    """`examples/<namespace>_<func>.py`, else the first example that calls the method."""
    path = EXAMPLES_DIR / f"{method.name.replace('.', '_')}.py"
    if not path.exists():
        call = f"{method.name}("
        path = next(
            (p for p in sorted(EXAMPLES_DIR.glob("*.py")) if call in p.read_text("utf-8")),
            path,
        )
    if not path.exists():
        raise SystemExit(f"extractor: no example calls {method.name} (expected {path})")
    body = path.read_text(encoding="utf-8").rstrip()
    return f"```python\n{body}\n```"


def _arguments(func: ast.FunctionDef) -> list[tuple[ast.arg, bool]]:
    """(argument, required) of each parameter a caller passes."""
    args = [*func.args.posonlyargs, *func.args.args]
    defaults = len(func.args.defaults)
    positional = [(arg, i < len(args) - defaults) for i, arg in enumerate(args)]
    keyword = [
        (arg, default is None)
        for arg, default in zip(func.args.kwonlyargs, func.args.kw_defaults, strict=True)
    ]
    return [(arg, required) for arg, required in positional + keyword if arg.arg != "self"]


def _params_for_method(method: Method, sources: Sources) -> list[dict[str, object]]:
    """One row per parameter, then one per field of a `TypedDict` parameter.

    Fails when a contract param of the method is none of these.
    """
    contract_params = method.contract["params"] if method.contract else []
    # The wire order and requiredness come first, then the SDK's own fields.
    wire = {_fold(p["name"]): (i, p["required"]) for i, p in enumerate(contract_params)}
    covered: set[str] = set()
    rows: list[dict[str, object]] = []
    for arg, required in _arguments(method.func):
        annotation = _unparse(arg.annotation) or "Any"
        covered.add(_fold(arg.arg))
        rows.append({
            "name": arg.arg,
            "type": annotation,
            "required": required,
            "description": PARAM_OVERRIDES.get(
                (method.name, arg.arg), PARAM_DOCS.get(arg.arg, "(no description)")
            ),
        })
        for type_name in re.findall(r"\w+", annotation):
            if type_name not in sources.typed_dicts:
                continue
            if type_name in sources.surface["params"]:
                covered.add(_fold(sources.surface["params"][type_name]))
            fields = sources.typed_dicts[type_name]
            for item in sorted(fields, key=lambda f: wire.get(_fold(f.name), (len(wire),))[0]):
                covered.add(_fold(item.name))
                rows.append({
                    "name": f"{arg.arg}.{item.name}",
                    "type": item.type,
                    "required": wire.get(_fold(item.name), (0, item.required))[1],
                    "description": item.doc or "(no description)",
                })

    wanted = [p["name"] for p in contract_params]
    if method.contract and method.namespace == "render":
        wanted.append("idempotencyKey")
    missing = [name for name in wanted if _fold(name) not in covered]
    if missing:
        raise SystemExit(f"extractor: {method.name} has no parameter for {', '.join(missing)}")
    return rows


def _returns_for(method: Method) -> str:
    ret = PUBLIC_RETURNS.get(method.name, _unparse(method.func.returns))
    if not ret:
        return ""
    description = RETURN_DOCS.get(method.name)
    return f"`{ret}` — {description}" if description else f"`{ret}`"


def _signature(method: Method) -> str:
    """The card's signature, under the method's public name (`render.pdf`)."""
    signature = _format_signature(method.name, method.func)
    if method.name in PUBLIC_RETURNS:
        signature = f"{signature.split(' -> ')[0]} -> {PUBLIC_RETURNS[method.name]}"
    return signature


def _method_mdx(method: Method, contract: dict[str, Any], sources: Sources,
                code_docs: dict[str, str]) -> str:
    name = method.name
    docstring = (ast.get_docstring(method.func) or "").strip()
    desc = _docstring_first_line(docstring)
    # Strip trailing period for description (matches sdk-node house style).
    desc_clean = desc.removesuffix(".")
    # Cap description at 155 chars to satisfy the page-shape lint.
    if len(desc_clean) > 150:
        desc_clean = desc_clean[:147].rstrip() + "..."

    code = _mdx_escape_for_jsx_string(_signature(method))
    params_json = json.dumps(_params_for_method(method, sources), separators=(",", ":"))
    returns = _returns_for(method)
    errors_rows = _error_rows(_method_codes(method, contract, sources), code_docs)
    errors_json = json.dumps(errors_rows, separators=(",", ":"))

    example = _example_block(method)

    # Lede: first paragraph of docstring, fall back to the description.
    lede = docstring.split("\n\n", 1)[0].strip().replace("\n", " ") if docstring else desc

    parts = [
        "---",
        f"title: {_yaml_quote(name)}",
        f"description: {_yaml_quote(desc_clean + '.')}",
        "sidebar:",
        f"  label: {_yaml_quote(name)}",
        "---",
        "",
        "import MethodSignature from '@preset/components/MethodSignature.astro';",
        "import ParamsTable from '@preset/components/ParamsTable.astro';",
        "import ErrorTable from '@preset/components/ErrorTable.astro';",
        "",
        f"<MethodSignature lang=\"python\" code={{`{code}`}} />",
        "",
        lede,
        "",
        "## Parameters",
        "",
        f"<ParamsTable params={{{params_json}}} />",
        "",
    ]
    if returns:
        parts += ["## Returns", "", returns, ""]
    if errors_rows:
        parts += ["## Errors", "", f"<ErrorTable errors={{{errors_json}}} />", ""]
    parts += [
        "## Example",
        "",
        example,
        "",
        "## See also",
        "- [Errors](../../../production/errors/)",
        "- [Configuration](../../../concepts/configuration/)",
        "",
    ]
    return "\n".join(parts)


def _client_mdx(class_doc: str, methods: list[Method]) -> str:
    lede = (
        class_doc.split("\n\n", 1)[0].strip().replace("\n", " ")
        if class_doc
        else "Poli Page client. Entry point for the namespaced render API."
    )
    # Each namespace links to its first method.
    first: dict[str, str] = {}
    for method in methods:
        if method.namespace != FS:
            first.setdefault(method.namespace, method.slug)
    namespaces = "\n".join(
        f"- [`{name}`](./methods/{slug}/) — {NAMESPACE_DOCS.get(name, '')}"
        for name, slug in first.items()
    )
    return textwrap.dedent(
        """\
        ---
        title: Client
        description: The PoliPage and AsyncPoliPage classes — the only entry points to the Python SDK.
        ---

        import MethodSignature from '@preset/components/MethodSignature.astro';

        <MethodSignature lang="python" code={`PoliPage(*, api_key: str | None = None, base_url: str | None = None, timeout: float = 60.0, max_retries: int = 2, retry_delay: float = 0.5, on_retry=None, on_error=None, http_client=None)`} />

        __LEDE__

        ## Constructor

        Every parameter is keyword-only and optional. `api_key` falls back to `POLI_PAGE_API_KEY` from the environment. See [Configuration](../../concepts/configuration/) for the full list of options and defaults, and [`PoliPageOptions`](../types/) for every field.

        ## Sync vs async

        The SDK ships two parallel client classes:

        - `PoliPage` — synchronous, backed by `httpx.Client`. Use as a context manager (`with PoliPage(...) as client:`) or call `.close()` to release sockets.
        - `AsyncPoliPage` — `asyncio`-native, backed by `httpx.AsyncClient`. Use `async with AsyncPoliPage(...) as client:` or call `await client.aclose()`.

        The two surfaces are byte-equivalent except for `async`/`await`.

        ## Namespaces

        The client exposes these namespaces:

        __NAMESPACES__

        The standalone helpers [`render_to_file`](./methods/render-to-file/) and `async_render_to_file` live in `poli_page.fs`.

        ## See also
        - [Types](../types/)
        - [Errors](../errors/)
        - [Runtime support](../runtime-support/)
        """
    ).replace("__LEDE__", lede).replace("__NAMESPACES__", namespaces)


def _types_mdx(type_docs: dict[str, str]) -> str:
    lines = [
        "---",
        "title: Types",
        "description: Public types and dataclasses exported from poli_page.",
        "---",
        "",
        "The Python SDK exposes the types below. Import any of them from the top-level `poli_page` module:",
        "",
        "```python",
        "from poli_page import (",
        "    RenderInput,",
        "    DocumentDescriptor,",
        "    AsyncDocumentDescriptor,",
        "    DocumentPreviewResult,",
        "    Thumbnail,",
        "    ThumbnailOptions,",
        "    RetryEvent,",
        ")",
        "```",
        "",
    ]
    for name in type_docs:
        doc = type_docs.get(name, "").strip()
        first = doc.split("\n\n", 1)[0].replace("\n", " ").strip() if doc else ""
        lines.append(f"### `{name}`")
        lines.append("")
        lines.append(first or "Public type exported from `poli_page`.")
        lines.append("")
    lines.append(
        "For the full field lists on each dataclass and TypedDict, see "
        "[the source on GitHub](https://github.com/poli-page/sdk-python/blob/main/src/poli_page/types.py)."
    )
    lines.append("")
    return "\n".join(lines)


def _errors_mdx(sections: dict[str, list[str]], code_docs: dict[str, str]) -> str:
    lines = [
        "---",
        "title: Errors",
        "description: All error codes raised by PoliPageError, grouped by source.",
        "---",
        "",
        "import ErrorTable from '@preset/components/ErrorTable.astro';",
        "",
        "Every failure raised by the SDK is an instance of `PoliPageError` with a `code`. "
        "SDK-internal codes are lowercase; codes from the API are uppercase.",
        "",
    ]
    for title, codes in sections.items():
        rows = json.dumps(_error_rows(codes, code_docs), separators=(",", ":"))
        lines += [f"## {title}", "", f"<ErrorTable errors={{{rows}}} />", ""]
    return "\n".join(lines)


def _runtime_support_mdx(version: str) -> str:
    return textwrap.dedent(
        f"""\
        ---
        title: Runtime support
        description: Supported Python versions and operating systems for poli-page v{version}.
        ---

        import RuntimeMatrix from '@preset/components/RuntimeMatrix.astro';

        The Python SDK is built and tested against the matrix below.

        <RuntimeMatrix matrix={{{{
          runtimes: ['3.11', '3.12', '3.13'],
          os: ['linux', 'macos', 'windows'],
          cells: {{
            '3.11': {{ linux: 'tested', macos: 'tested', windows: 'tested' }},
            '3.12': {{ linux: 'tested', macos: 'tested', windows: 'tested' }},
            '3.13': {{ linux: 'tested', macos: 'tested', windows: 'tested' }},
          }},
        }}}} />

        The minimum supported Python version is **3.11**. Earlier versions lack PEP 655 (`Required` / `NotRequired` in `TypedDict`) which the public input types rely on.

        ## Dependencies

        - `httpx>=0.25,<1.0` — the only runtime dependency. No `pydantic`, no `typing-extensions`, no `requests`.
        """
    )


def _read_version() -> str:
    text = (SRC_ROOT / "_version.py").read_text(encoding="utf-8")
    m = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return m.group(1) if m else "0.0.0"


# ----------------------------------------------------------------------------
# Entry point
# ----------------------------------------------------------------------------


def main() -> None:
    version = _read_version()
    contract = _load_contract()
    sources = _read_sources()
    code_docs = _code_docs()
    methods = _methods(contract, sources)
    sections = _sections(contract)
    client_doc = _collect_class_doc(SRC_ROOT / "_client.py", "PoliPage")

    # Reset the output directory (gitignored) on every run.
    if REFERENCE_OUT.exists():
        shutil.rmtree(REFERENCE_OUT)
    (REFERENCE_OUT / "methods").mkdir(parents=True, exist_ok=True)

    (REFERENCE_OUT / "client.mdx").write_text(
        _client_mdx(client_doc, methods), encoding="utf-8"
    )
    for method in methods:
        mdx = _method_mdx(method, contract, sources, code_docs)
        (REFERENCE_OUT / "methods" / f"{method.slug}.mdx").write_text(mdx, encoding="utf-8")

    # Build the types / errors / runtime-support pages.
    (REFERENCE_OUT / "types.mdx").write_text(_types_mdx(sources.type_docs), encoding="utf-8")
    (REFERENCE_OUT / "errors.mdx").write_text(
        _errors_mdx(sections, code_docs), encoding="utf-8"
    )
    (REFERENCE_OUT / "runtime-support.mdx").write_text(
        _runtime_support_mdx(version), encoding="utf-8"
    )

    # _meta.json sidecar consumed by LangSwitcher (§4c).
    meta = {
        "language": "python",
        "package": {"kind": "pypi", "name": "poli-page", "version": version},
        "extractedAt": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "extractorVersion": EXTRACTOR_VERSION,
        "client": {"name": "PoliPage", "kind": "class"},
        "methods": [{"slug": m.slug, "name": m.name} for m in methods],
        "types": [{"slug": t.lower().replace("_", "-"), "name": t} for t in sources.type_docs],
        "errors": [{"code": c} for c in sorted(c for codes in sections.values() for c in codes)],
    }
    (REFERENCE_OUT / "_meta.json").write_text(
        json.dumps(meta, indent=2) + "\n", encoding="utf-8"
    )

    print(f"extractor: wrote {REFERENCE_OUT}", file=sys.stderr)


if __name__ == "__main__":
    main()
