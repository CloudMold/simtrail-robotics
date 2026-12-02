import hashlib
import json

import pytest

from simtrail import tool_contract, tool_signature


def digest(b):
    return hashlib.sha256(b).hexdigest()


def witness(
    src, arguments, *, which="Fixture.read", mode="bound-method", params=None, **options
):
    raw = src.encode() if isinstance(src, str) else src
    catalogue = json.dumps(
        {
            "schema": tool_contract.CATALOGUE,
            "dialect": tool_contract.DIALECT,
            "tools": [
                {
                    "name": "sensor.read",
                    "parameters": {"type": "object"} if params is None else params,
                }
            ],
        }
    ).encode()
    return tool_signature.check(
        catalogue,
        raw,
        arguments,
        **(
            {
                "expected_catalogue_sha256": digest(catalogue),
                "expected_source_sha256": digest(raw),
                "tool_name": "sensor.read",
                "qualname": which,
                "mode": mode,
            }
            | options
        ),
    )


def test_accepted_extra_property_cannot_bind_to_no_argument_bound_method():
    source = "\nclass Fixture:\n    def read(self):\n        raise RuntimeError('body must never execute')\n"
    bad = witness(source, b'{"extra":42}')
    assert (
        bad["schema_status"],
        bad["binding_status"],
        bad["status"],
        bad["mismatch"],
    ) == ("ACCEPTED", "UNBINDABLE", "MISMATCH", True)
    assert bad["binding"]["line"] == 3 and bad["binding"]["end_line"] == 4
    assert bad["binding"]["parameters"] == [
        {"name": "self", "kind": "POSITIONAL_OR_KEYWORD", "has_default": False}
    ]
    assert bad["arguments_sha256"] == digest(b'{"extra":42}') and bad[
        "source_sha256"
    ] == digest(source.encode())
    good = witness(source, b"{}")
    assert (
        good["status"] == "NO_MISMATCH_FOR_WITNESS"
        and good["handler_executed"] is False
    )


def test_schema_and_python_outcomes_remain_independent():
    s = "class Fixture:\n def read(self, *, value=0): pass"
    r = witness(
        s,
        b'{"value":"wrong type"}',
        params={"type": "object", "properties": {"value": {"type": "integer"}}},
    )
    assert (
        r["schema_status"] == "REJECTED"
        and r["binding_status"] == "BINDABLE"
        and r["mismatch"] is False
    )
    r = witness(s, b"[]", params={"type": "array"})
    assert (
        r["mismatch"] is True
        and r["binding"]["reason"] == "arguments_not_a_keyword_mapping"
    )


@pytest.mark.parametrize(
    ("src", "args", "result"),
    [
        ("def check(a, /): pass", '{"a":1}', "UNBINDABLE"),
        ("def check(a=1, /, **extra): pass", '{"a":2}', "BINDABLE"),
        ("def check(a, /, **extra): pass", '{"a":2}', "UNBINDABLE"),
        ("def check(a,b=4,*,choice): pass", '{"a":1}', "UNBINDABLE"),
        ("def check(a,b=4,*,choice): pass", '{"a":1,"choice":2}', "BINDABLE"),
        ("async def check(*args, x=3, **kw): pass", '{"arbitrary":3}', "BINDABLE"),
        ("def check(*args): pass", '{"args":[2]}', "UNBINDABLE"),
    ],
)
def test_top_level_function_signature_rules(src, args, result):
    assert (
        witness(src, args.encode(), which="check", mode="function")["binding_status"]
        == result
    )


@pytest.mark.parametrize(
    ("method", "arguments", "status"),
    [
        (
            "def read(self, /, *, x=2, **kw): pass",
            '{"self":"input","other":3}',
            "BINDABLE",
        ),
        ("def read(self, *, x=2, **kw): pass", '{"self":"input"}', "UNBINDABLE"),
        ("def read(): pass", "{}", "UNBINDABLE"),
        ("def read(*args, **kw): pass", '{"test":2}', "BINDABLE"),
        ("def read(self, *, __location): pass", '{"__location":3}', "UNBINDABLE"),
        ("def read(self, *, __location): pass", '{"_Fixture__location":3}', "BINDABLE"),
    ],
)
def test_bound_receiver_and_private_parameter_mangling(method, arguments, status):
    assert (
        witness("class Fixture:\n " + method, arguments.encode())["binding_status"]
        == status
    )


@pytest.mark.parametrize(
    "source",
    [
        "class Fixture(Base):\n def read(self): pass",
        "@changing\nclass Fixture:\n def read(self): pass",
        "class Fixture:\n @unknown\n def read(self): pass",
        "class Fixture:\n read = get_handler()",
        "class Fixture:\n def __getattribute__(self,k): pass\n def read(self): pass",
        "class Fixture:\n def read(self): pass\n read=wrapper(read)",
        "class Fixture:\n def read(self): pass\n def read(self,**kw): pass",
        "class Fixture:\n def read(self): pass\n def __init__(self): self.read=other",
        "class Fixture:\n def read(self): pass\n def set(self,k): setattr(self,k,other)",
        "class Fixture:\n def read(self): pass\nFixture.read=other",
        "class Fixture:\n def read(self,x): pass\nFixture.read.__defaults__=(5,)",
        "class Fixture:\n def read(self,x): pass\n read.__kwdefaults__={}",
        "class Fixture:\n def read(self): pass\nif renamed:\n class Fixture: pass",
        "class Fixture:\n def read(self): pass\nexec(from_elsewhere)",
        "class Fixture:\n def read(self",
        "# coding: custom-dynamic-codec\nclass Fixture:\n def read(self): pass",
    ],
)
def test_dynamic_bindings_or_unparseable_sources_stay_inconclusive(source):
    r = witness(source, b'{"any":"thing"}')
    assert (
        r["schema_status"] == "ACCEPTED"
        and r["mismatch"] is None
        and r["status"] == "INCONCLUSIVE"
    )


def test_annotations_defaults_module_dependencies_and_body_are_never_evaluated(
    tmp_path,
):
    mark = tmp_path / "side-effect"
    source = f"""
import this_is_not_an_available_dependency
open({str(mark)!r},"w").write("imported")
class Fixture:
    def read(self, x: MissingName = open({str(mark)!r},"w")) -> SomeAnnotation:
        open({str(mark)!r},"w").write("called")
    """
    r = witness(source, b"{}")
    assert r["binding_status"] == "BINDABLE" and not mark.exists()
    assert r["binding"]["parameters"][1]["has_default"] and "MissingName" not in str(r)


@pytest.mark.parametrize(
    ("patch", "schema", "binding"),
    [
        ({"expected_catalogue_sha256": "a" * 64}, "INCONCLUSIVE", "UNBINDABLE"),
        ({"expected_source_sha256": "b" * 64}, "ACCEPTED", "INCONCLUSIVE"),
        ({"tool_name": "absent"}, "INCONCLUSIVE", "UNBINDABLE"),
        ({"qualname": "Other.read"}, "ACCEPTED", "INCONCLUSIVE"),
    ],
)
def test_broken_selections_cannot_prove_a_mismatch(patch, schema, binding):
    r = witness("class Fixture:\n def read(self): pass", b'{"x":2}', **patch)
    assert (r["schema_status"], r["binding_status"], r["mismatch"]) == (
        schema,
        binding,
        None,
    )


@pytest.mark.parametrize("bad", [b'{"a":1,"a":2}', b'{"x":Infinity}', b"\xff"])
def test_invalid_raw_argument_never_becomes_a_binding_claim(bad):
    r = witness("class Fixture:\n def read(self): pass", bad)
    assert (
        r["schema_status"] == "REJECTED"
        and r["binding_status"] == "INCONCLUSIVE"
        and r["mismatch"] is None
    )
