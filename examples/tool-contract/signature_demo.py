"""Compare two witnesses to a fictional reader; no handler is imported or executed."""

import hashlib
import json

from simtrail.tool_signature import check

source = b"class Reader:\n    def read_status(self):\n        raise AssertionError('demo handler must never run')\n"
catalogue = json.dumps(
    {
        "schema": "simtrail.tool-catalogue/1",
        "dialect": "https://json-schema.org/draft/2020-12/schema",
        "tools": [
            {"name": "read_status", "parameters": {"type": "object", "properties": {}}}
        ],
    }
).encode()


def main():
    for arguments in (b"{}", b'{"display_units":"metric"}'):
        proof = check(
            catalogue,
            source,
            arguments,
            expected_catalogue_sha256=hashlib.sha256(catalogue).hexdigest(),
            expected_source_sha256=hashlib.sha256(source).hexdigest(),
            tool_name="read_status",
            qualname="Reader.read_status",
            mode="bound-method",
        )
        print(
            json.dumps(
                {
                    "arguments": json.loads(arguments),
                    "schema": proof["schema_status"],
                    "python_binding": proof["binding_status"],
                    "conclusion": proof["status"],
                }
            )
        )


if __name__ == "__main__":
    main()
