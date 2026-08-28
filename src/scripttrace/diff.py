from __future__ import annotations

import difflib
from typing import Literal

Op = Literal["equal", "delete", "insert"]


def iter_ops(original: str, revised: str) -> list[dict]:
    """Character-level opcodes compatible with training export."""
    matcher = difflib.SequenceMatcher(a=original, b=revised, autojunk=False)
    ops: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            ops.append({"op": "equal", "text": original[i1:i2]})
        elif tag == "delete":
            ops.append({"op": "delete", "text": original[i1:i2]})
        elif tag == "insert":
            ops.append({"op": "insert", "text": revised[j1:j2]})
        elif tag == "replace":
            if i1 != i2:
                ops.append({"op": "delete", "text": original[i1:i2]})
            if j1 != j2:
                ops.append({"op": "insert", "text": revised[j1:j2]})
    return ops


def changed(original: str, revised: str) -> bool:
    return original != revised
