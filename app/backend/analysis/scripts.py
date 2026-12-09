"""Shell and Python batch-script analysis: what a legacy script runs, reads and writes.

* Shell (ksh/bash): ``pmcmd startworkflow`` calls (folder, workflow, parameter file, wait), ``sqlplus`` blocks and the
  procedures they ``EXEC``, file moves / archives, cron schedule comments and exported variables (secrets redacted).
* Python: ``ast`` walk for imports, constants (URLs, paths, DSNs), HTTP calls, files written, SQL strings passed
  to ``execute`` (analysed with sqlglot) and the functions defined.
"""
from __future__ import annotations

import ast
import re
import shlex

from backend.analysis import sqlscript

_SECRET_NAME = re.compile(r"(PASS|PWD|SECRET|TOKEN|KEY|CREDENTIAL)", re.IGNORECASE)


def analyze_shell(text: str, artifact_id: str = "") -> dict:
    lines = text.splitlines()
    steps, exports, files, cron = [], [], [], None
    i = 0
    joined: list[tuple[int, str]] = []
    buf, start = "", 0
    for n, line in enumerate(lines, 1):
        if not buf:
            start = n
        if line.rstrip().endswith("\\"):
            buf += line.rstrip()[:-1] + " "
            continue
        joined.append((start, buf + line))
        buf = ""
    while i < len(joined):
        n, line = joined[i]
        s = line.strip()
        if s.startswith("#"):
            m = re.match(r"#\s*((?:[\d*/,-]+\s+){4}[\d*/,-]+)\s+(\S+)", s)
            if m and cron is None:
                cron = {"expression": m.group(1), "command": m.group(2)}
            i += 1
            continue
        m = re.match(r"export\s+(\w+)=(.*)", s)
        if m:
            secret = bool(_SECRET_NAME.search(m.group(1))) or "@" in m.group(2) and "/" in m.group(2)
            exports.append({"name": m.group(1), "value": "[REDACTED]" if secret else m.group(2).strip("'\""), "secret": secret, "line": n})
            i += 1
            continue
        if s.startswith("pmcmd"):
            try:
                toks = shlex.split(s)
            except ValueError:
                toks = s.split()
            opts, k = {}, 1
            while k < len(toks):
                if toks[k].startswith("-") and k + 1 < len(toks) and not toks[k + 1].startswith("-"):
                    opts[toks[k]] = toks[k + 1]
                    k += 2
                else:
                    opts[toks[k]] = True
                    k += 1
            workflow = toks[-1] if toks and not toks[-1].startswith("-") else None
            steps.append({"line": n, "kind": "informatica_workflow", "command": toks[1] if len(toks) > 1 else "pmcmd",
                          "folder": opts.get("-f"), "workflow": workflow, "parameter_file": opts.get("-paramfile"),
                          "waits": "-wait" in opts, "service": opts.get("-sv")})
            i += 1
            continue
        if s.startswith("sqlplus"):
            block = []
            j = i + 1
            while j < len(joined) and joined[j][1].strip() != "SQL":
                block.append(joined[j][1].strip())
                j += 1
            procs = [re.sub(r"\(.*", "", b.split(None, 1)[1]).strip() for b in block if b.upper().startswith("EXEC")]
            steps.append({"line": n, "kind": "sqlplus", "procedures": procs, "statements": block})
            i = j + 1
            continue
        m = re.match(r"(mv|cp|gzip|rm|mkdir)\s+(.*)", s)
        if m:
            files.append({"line": n, "operation": m.group(1), "args": m.group(2)})
            steps.append({"line": n, "kind": "file", "operation": m.group(1), "args": m.group(2)})
        i += 1
    return {"artifact_id": artifact_id, "kind": "shell_script", "steps": steps, "exports": exports, "files": files, "cron": cron,
            "workflows": [s["workflow"] for s in steps if s["kind"] == "informatica_workflow"],
            "procedures": [p for s in steps if s["kind"] == "sqlplus" for p in s["procedures"]],
            "stats": {"steps": len(steps), "secrets_redacted": sum(1 for e in exports if e["secret"])}}


def analyze_python(text: str, artifact_id: str = "") -> dict:
    tree = ast.parse(text)
    imports, constants, http_calls, files_written, sql, functions = [], [], [], [], [], []
    doc = ast.get_docstring(tree) or ""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            imports.append(node.module or "")
        elif isinstance(node, ast.FunctionDef):
            functions.append({"name": node.name, "line": node.lineno, "doc": (ast.get_docstring(node) or "")[:160]})
        elif isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else fn.id if isinstance(fn, ast.Name) else ""
            owner = fn.value.id if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) else ""
            if owner == "requests" and name in ("get", "post", "put"):
                url = node.args[0].id if node.args and isinstance(node.args[0], ast.Name) else ast.unparse(node.args[0]) if node.args else ""
                http_calls.append({"line": node.lineno, "method": name.upper(), "url": url})
            if name == "open" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant) and "w" in str(node.args[1].value):
                files_written.append({"line": node.lineno, "path": ast.unparse(node.args[0])})
            if name == "execute" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                stmt = node.args[0].value
                sql.append({"line": node.lineno, "sql": stmt, "analysis": sqlscript.analyze_statement(stmt, "oracle")})
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            nm = node.targets[0].id
            if nm.isupper():
                secret = bool(_SECRET_NAME.search(nm))
                val = "[REDACTED]" if secret else ast.unparse(node.value)
                constants.append({"name": nm, "value": val, "secret": secret, "line": node.lineno})
    const = {c["name"]: c["value"] for c in constants}
    for h in http_calls:
        h["resolved_url"] = const.get(h["url"], h["url"]).strip("'\"")
    return {"artifact_id": artifact_id, "kind": "python_script", "docstring": doc, "imports": sorted(set(imports)),
            "constants": constants, "http_calls": http_calls, "files_written": files_written, "sql": sql, "functions": functions,
            "stats": {"functions": len(functions), "secrets_redacted": sum(1 for c in constants if c["secret"])}}
