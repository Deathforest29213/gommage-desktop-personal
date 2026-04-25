#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: $0 path/to/gui/ui.py [path/to/output/ui.pyi]" >&2
  exit 1
fi

IN="$1"
OUT="${2:-}"

if [[ ! -f "$IN" ]]; then
  echo "Error: '$IN' not found." >&2
  exit 1
fi

if [[ -z "$OUT" ]]; then
  OUT="${IN%.*}.pyi"
fi

python3 - "$IN" "$OUT" <<'PY'
import ast, sys, os, re

inp, outp = sys.argv[1], sys.argv[2]
with open(inp, "r", encoding="utf-8") as f:
    src = f.read()

mod = ast.parse(src, filename=inp)

# Find the Ui_* class
ui_cls = None
for node in mod.body:
    if isinstance(node, ast.ClassDef) and node.name.startswith("Ui_"):
        ui_cls = node
        break
if ui_cls is None:
    print("Error: no Ui_* class found in", inp, file=sys.stderr)
    sys.exit(2)

# Determine top-level 'Form' type from class name
if ui_cls.name.endswith("MainWindow"):
    form_type = "QMainWindow"
elif ui_cls.name.endswith("Dialog"):
    form_type = "QDialog"
else:
    form_type = "QWidget"

# Find setupUi
setup = None
for n in ui_cls.body:
    if isinstance(n, ast.FunctionDef) and n.name == "setupUi":
        setup = n
        break
if setup is None:
    print("Error: setupUi not found in", ui_cls.name, file=sys.stderr)
    sys.exit(3)

# Collect attributes assigned on self: self.name = ClassName(...)
attrs: dict[str, str] = {}
types: set[str] = set()

def type_from_value(v):
    # We infer the class name used on the RHS call: QWidget(...), QVBoxLayout(...), QSpacerItem(...)
    if isinstance(v, ast.Call):
        f = v.func
        if isinstance(f, ast.Name):
            return f.id
        if isinstance(f, ast.Attribute):
            return f.attr
    if isinstance(v, ast.Name):
        return v.id
    return None

for stmt in ast.walk(setup):
    if isinstance(stmt, ast.Assign):
        for tgt in stmt.targets:
            if isinstance(tgt, ast.Attribute) and isinstance(tgt.value, ast.Name) and tgt.value.id == "self":
                ty = type_from_value(stmt.value)
                if ty:
                    attrs[tgt.attr] = ty
                    types.add(ty)

# Ensure the 'Form' type is imported
types.add(form_type)

# Sort attributes by their first appearance order in the file for readability
order: list[str] = []
for m in re.finditer(r"self\.(\w+)\s*=", src):
    name = m.group(1)
    if name in attrs and name not in order:
        order.append(name)

# Build .pyi contents
lines: list[str] = []
lines.append("from __future__ import annotations")
lines.append("")
# Import everything from QtWidgets that we inferred as types
qt_types = sorted(types)
if qt_types:
    lines.append("from PySide6.QtWidgets import (")
    # wrap imports to reasonable width
    for i in range(0, len(qt_types), 8):
        lines.append("    " + ", ".join(qt_types[i:i+8]) + ",")
    lines.append(")")
    lines.append("")

lines.append(f"class {ui_cls.name}:")
if not order:
    lines.append("    pass")
else:
    for name in order:
        lines.append(f"    {name}: {attrs[name]}")
    lines.append("")
    lines.append(f"    def setupUi(self, Form: {form_type}) -> None: ...")
    lines.append(f"    def retranslateUi(self, Form: {form_type}) -> None: ...")

os.makedirs(os.path.dirname(outp) or ".", exist_ok=True)
with open(outp, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")

print(f"Wrote {outp}", file=sys.stderr)
PY
