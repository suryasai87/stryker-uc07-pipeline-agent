"""ONE redaction module applied at every exit: API responses, tool results fed to the model, persisted agent steps,
artifact contents and ticket evidence.

* Credentials are always masked (legacy scripts embed passwords, connection strings and tokens): never leave the server.
* Customer names are business-confidential: the ``viewer`` role sees an initial only, in structured fields (by
  column / key name) and in free text (exact names known to the estate are masked wherever they appear).
"""
from __future__ import annotations

import re
from typing import Any

SECRET_PATTERNS = [
    (re.compile(r"(?i)((?:export\s+)?\w*(?:PASS(?:WORD)?|PWD|SECRET|TOKEN|API_?KEY)\w*\s*[=:]\s*)(['\"]?)[^\s'\"]+\2"), r"\1\2[REDACTED]\2"),
    (re.compile(r"(?i)(-p\s+)(?!\$)\S+"), r"\1[REDACTED]"),
    (re.compile(r"([A-Za-z0-9_]+)/([^@\s/'\"]+)@([A-Za-z0-9_.:-]+)"), r"\1/[REDACTED]@\3"),
    (re.compile(r"\bdapi[0-9a-f]{20,}\b"), "[REDACTED_TOKEN]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}\b"), "[REDACTED_TOKEN]"),
]
NAME_KEYS = {"customer_name", "name1", "customer_name_legacy"}
_known_names: set[str] = set()


def register_customer_names(names: list[str]) -> None:
    for n in names:
        if n and len(n) > 3:
            _known_names.add(n)


def _mask_name(v: str) -> str:
    return (v[:1] + "***") if v else v


def redact_text(text: str, role: str = "viewer") -> str:
    out = text
    for pat, rep in SECRET_PATTERNS:
        out = pat.sub(rep, out)
    if role == "viewer" and _known_names:
        for n in sorted(_known_names, key=len, reverse=True):
            if n in out:
                out = out.replace(n, _mask_name(n))
            up = n.upper()
            if up in out:
                out = out.replace(up, _mask_name(up))
    return out


def redact(obj: Any, role: str = "viewer", _key: str | None = None) -> Any:
    if isinstance(obj, dict):
        return {k: redact(v, role, str(k).lower()) for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact(v, role, _key) for v in obj]
    if isinstance(obj, tuple):
        return [redact(v, role, _key) for v in obj]
    if isinstance(obj, str):
        if role == "viewer" and _key in NAME_KEYS:
            return _mask_name(obj)
        return redact_text(obj, role)
    return obj
