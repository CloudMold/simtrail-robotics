"""Check one catalogue-accepted JSON argument against a pinned Python declaration."""

import ast
import hashlib
import inspect
import keyword
import re

from . import tool_contract as contract
from .quality_readers import _sha

REPORT = "simtrail.tool-signature-witness/1"
FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFINITIONS = (*FUNCTIONS, ast.ClassDef)
P = inspect.Parameter
DEFAULT_PRESENT = object()
RECEIVER = object()


class Unresolved(ValueError):
    """The source cannot establish an ordinary static callable signature."""


def _scope(body):
    stack = list(reversed(body))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, (*DEFINITIONS, ast.Lambda)):
            stack.extend(reversed(list(ast.iter_child_nodes(node))))


def _binds(node, name):
    if isinstance(node, DEFINITIONS):
        return node.name == name
    if isinstance(node, ast.Name):
        return node.id == name and isinstance(node.ctx, (ast.Store, ast.Del))
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return any(
            alias.name == "*" or (alias.asname or alias.name.split(".")[0]) == name
            for alias in node.names
        )
    if isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return node.name == name
    return isinstance(node, ast.MatchMapping) and node.rest == name


def _declared(body, name, expected):
    definitions = [n for n in body if isinstance(n, expected) and n.name == name]
    if len(definitions) != 1:
        raise Unresolved("missing_or_ambiguous_declaration")
    target = definitions[0]
    for node in _scope(body):
        if node is not target and _binds(node, name):
            raise Unresolved("declaration_can_be_rebound")
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "exec"
        ):
            raise Unresolved("dynamic_scope")
    if target.decorator_list:
        raise Unresolved("decorated_declaration")
    return target


def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = _dotted(node.value)
        return f"{prefix}.{node.attr}" if prefix is not None else None
    return None


def _writes_attribute(node, names, attr):
    if isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
        return _dotted(node.value) in names and node.attr == attr
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id in ("setattr", "delattr")
        and len(node.args) >= 2
    ):
        receiver, key = node.args[:2]
    elif (
        isinstance(node, ast.Subscript)
        and isinstance(node.ctx, (ast.Store, ast.Del))
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "__dict__"
    ):
        receiver, key = node.value.value, node.slice
    else:
        return False
    return _dotted(receiver) in names and (
        not isinstance(key, ast.Constant) or key.value == attr
    )


def _declaration(source, qualname, mode):
    if len(source) > 2_000_000:
        raise Unresolved("source_resource_limit")
    try:
        # Decode ourselves so a source-provided encoding never triggers a codec
        # import or a custom codec hook. Unsupported legacy encodings remain pending.
        encoding = "utf-8-sig"
        for line in source.removeprefix(b"\xef\xbb\xbf").split(b"\n", 2)[:2]:
            cookie = re.match(rb"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)", line)
            if cookie:
                codec = cookie.group(1).lower().replace(b"_", b"-")
                if codec in (b"ascii", b"us-ascii"):
                    encoding = "ascii"
                elif codec not in (b"utf-8", b"utf8"):
                    raise Unresolved("unsupported_source_encoding")
                break
        module = ast.parse(source.decode(encoding), filename="<pinned source>")
    except Unresolved:
        raise
    except (SyntaxError, ValueError, UnicodeError, RecursionError) as exc:
        raise Unresolved("unparseable_source") from exc
    if sum(1 for _ in ast.walk(module)) > 100_000:
        raise Unresolved("source_resource_limit")
    names = qualname.split(".")
    if mode == "function":
        target = _declared(module.body, names[0], FUNCTIONS)
        for node in _scope(module.body):
            if any(
                _writes_attribute(node, {names[0]}, a)
                for a in ("__code__", "__defaults__", "__kwdefaults__")
            ):
                raise Unresolved("dynamic_function_signature")
        return target, None
    name, attribute = names
    cls = _declared(module.body, name, ast.ClassDef)
    bare_object = (
        len(cls.bases) == 1
        and isinstance(cls.bases[0], ast.Name)
        and cls.bases[0].id == "object"
        and not any(_binds(n, "object") for n in _scope(module.body))
    )
    if cls.keywords or cls.bases and not bare_object:
        raise Unresolved("custom_class_construction_or_inheritance")
    if attribute.startswith("__") and attribute.endswith("__"):
        raise Unresolved("special_method_binding")
    if any(
        _binds(n, special)
        for n in _scope(cls.body)
        for special in ("__getattribute__", "__setattr__", "__delattr__")
    ):
        raise Unresolved("custom_attribute_access")
    target = _declared(cls.body, attribute, FUNCTIONS)
    if any(
        _writes_attribute(n, {qualname}, kind)
        for n in ast.walk(module)
        for kind in ("__code__", "__defaults__", "__kwdefaults__")
    ) or any(
        _writes_attribute(n, {attribute}, kind)
        for n in _scope(cls.body)
        for kind in ("__code__", "__defaults__", "__kwdefaults__")
    ):
        raise Unresolved("dynamic_function_signature")
    if any(_writes_attribute(node, {name}, attribute) for node in ast.walk(module)):
        raise Unresolved("dynamic_method_replacement")
    for fn in cls.body:
        if not isinstance(fn, FUNCTIONS):
            continue
        positional = fn.args.posonlyargs + fn.args.args
        if positional and any(
            _writes_attribute(node, {positional[0].arg}, attribute)
            for node in ast.walk(fn)
        ):
            raise Unresolved("instance_method_shadowing")
    return target, name


def _signature(fn, class_name):
    def parameter(arg, kind, has_default=False):
        # Class private parameter names use the same mangling as the declaration.
        name = arg.arg
        if (
            class_name
            and name.startswith("__")
            and not name.endswith("__")
            and class_name.strip("_")
        ):
            name = "_" + class_name.lstrip("_") + name
        return P(name, kind, default=DEFAULT_PRESENT if has_default else P.empty)

    args = fn.args
    ordinary = [(a, P.POSITIONAL_ONLY) for a in args.posonlyargs] + [
        (a, P.POSITIONAL_OR_KEYWORD) for a in args.args
    ]
    cutoff = len(ordinary) - len(args.defaults)
    params = [parameter(a, kind, i >= cutoff) for i, (a, kind) in enumerate(ordinary)]
    if args.vararg:
        params.append(parameter(args.vararg, P.VAR_POSITIONAL))
    params.extend(
        parameter(a, P.KEYWORD_ONLY, d is not None)
        for a, d in zip(args.kwonlyargs, args.kw_defaults)
    )
    if args.kwarg:
        params.append(parameter(args.kwarg, P.VAR_KEYWORD))
    return inspect.Signature(params)


def _binding(source, qualname, mode, argument, known_argument):
    result = {
        "status": "INCONCLUSIVE",
        "reason": None,
        "line": None,
        "end_line": None,
        "parameters": [],
        "detail": None,
    }
    try:
        node, cls = _declaration(source, qualname, mode)
        sig = _signature(node, cls)
    except Unresolved as exc:
        result["reason"] = str(exc)
        return result
    except (RecursionError, ValueError, TypeError):
        result["reason"] = "unsupported_python_signature"
        return result
    result.update(
        line=node.lineno,
        end_line=node.end_lineno,
        parameters=[
            {
                "name": p.name,
                "kind": p.kind.name,
                "has_default": p.default is not P.empty,
            }
            for p in sig.parameters.values()
        ],
    )
    if not known_argument:
        result["reason"] = "unavailable_argument_mapping"
    elif not isinstance(argument, dict):
        result.update(status="UNBINDABLE", reason="arguments_not_a_keyword_mapping")
    else:
        # In Python, a key named like a positional-only parameter goes into **kwargs.
        # Some supported inspect versions instead reject the collision. Dropping those
        # keys for this existence check preserves both required positional arguments
        # and ordinary duplicate-receiver errors without invoking any callable.
        keywords = argument
        if any(p.kind is P.VAR_KEYWORD for p in sig.parameters.values()):
            positional_only = {
                p.name for p in sig.parameters.values() if p.kind is P.POSITIONAL_ONLY
            }
            keywords = {k: v for k, v in argument.items() if k not in positional_only}
        try:
            sig.bind(*((RECEIVER,) if mode == "bound-method" else ()), **keywords)
        except TypeError as exc:
            result.update(
                status="UNBINDABLE",
                reason="keyword_binding_failed",
                detail=str(exc)[:256],
            )
        else:
            result.update(status="BINDABLE", reason="keyword_binding_satisfied")
    return result


def check(
    catalogue_bytes,
    source_bytes,
    arguments_bytes,
    *,
    expected_catalogue_sha256,
    expected_source_sha256,
    tool_name,
    qualname,
    mode,
):
    """Compare this data-only witness to its schema and handler(**kwargs) declaration."""
    if any(
        not isinstance(b, bytes)
        for b in (catalogue_bytes, source_bytes, arguments_bytes)
    ):
        raise ValueError("Supply the original catalogue, source and argument bytes.")
    if (
        not _sha(expected_catalogue_sha256)
        or not _sha(expected_source_sha256)
        or not contract._tool_name(tool_name)
    ):
        raise ValueError(
            "Supply the independently selected catalogue/source digests and tool name."
        )
    if (
        not isinstance(qualname, str)
        or len(qualname) > 256
        or mode not in ("function", "bound-method")
    ):
        raise ValueError("Choose a qualified declaration and binding mode.")
    names = qualname.split(".")
    if len(names) != (1 if mode == "function" else 2) or not all(
        n.isidentifier() and not keyword.iskeyword(n) for n in names
    ):
        raise ValueError("Use one module-level function or a Class.method declaration.")
    cat_sha = hashlib.sha256(catalogue_bytes).hexdigest()
    src_sha = hashlib.sha256(source_bytes).hexdigest()
    arg_sha = hashlib.sha256(arguments_bytes).hexdigest()
    schema = {"status": "INCONCLUSIVE", "reason": None, "issues": []}
    known = False
    argument = None
    try:
        if len(arguments_bytes) > contract.MAX_ARGUMENT_BYTES:
            raise contract.Unsupported("argument_resource_limit")
        text = arguments_bytes.decode("utf-8")
        argument = contract._json(text)
        known = True
    except (contract.Unsupported, RecursionError):
        text = None
        schema["reason"] = "argument_resource_limit"
    except (ValueError, UnicodeError):
        text = None
        schema["reason"] = "invalid_arguments_json"
    try:
        catalogue = contract._catalogue(catalogue_bytes, expected_catalogue_sha256)
        if tool_name not in catalogue:
            schema["reason"] = "tool_not_registered"
        elif text is not None:
            state, details = contract._call(
                {"name": tool_name, "arguments_json": text}, 0, catalogue, catalogue
            )
            schema.update(
                status={
                    "VALID": "ACCEPTED",
                    "INVALID": "REJECTED",
                    "INCONCLUSIVE": "INCONCLUSIVE",
                }[state],
                reason="schema_accepted" if state == "VALID" else details[0]["code"],
                issues=details,
            )
        elif schema["reason"] == "invalid_arguments_json":
            schema["status"] = "REJECTED"
    except contract.Unsupported as exc:
        schema["reason"] = str(exc)
    if src_sha != expected_source_sha256:
        binding = {
            "status": "INCONCLUSIVE",
            "reason": "source_digest_mismatch",
            "line": None,
            "end_line": None,
            "parameters": [],
            "detail": None,
        }
    else:
        binding = _binding(source_bytes, qualname, mode, argument, known)
    mismatch = None
    if schema["status"] != "INCONCLUSIVE" and binding["status"] != "INCONCLUSIVE":
        mismatch = schema["status"] == "ACCEPTED" and binding["status"] == "UNBINDABLE"
    return {
        "schema": REPORT,
        "status": "INCONCLUSIVE"
        if mismatch is None
        else "MISMATCH"
        if mismatch
        else "NO_MISMATCH_FOR_WITNESS",
        "mismatch": mismatch,
        "tool_name": tool_name,
        "qualname": qualname,
        "mode": mode,
        "expected_catalogue_sha256": expected_catalogue_sha256,
        "catalogue_sha256": cat_sha,
        "expected_source_sha256": expected_source_sha256,
        "source_sha256": src_sha,
        "arguments_sha256": arg_sha,
        "schema_status": schema["status"],
        "schema_result": schema,
        "binding_status": binding["status"],
        "binding": binding,
        "scope": "one_witness_static_keyword_binding",
        "call_style": "handler(**arguments)",
        "runtime_dispatch_verified": False,
        "handler_executed": False,
    }
