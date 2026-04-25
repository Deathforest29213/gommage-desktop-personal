#!/usr/bin/env python3
"""
Generate Peewee models by introspecting a SQLite database.

Usage:
    python scripts/generate_models.py \
        --db-path ~/.local/share/gommage-desktop/insumos.db \
        --output db/generated_models.py
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from textwrap import indent
from typing import cast

from playhouse.sqlite_ext import SqliteExtDatabase

try:
    from playhouse.reflection import Introspector
except ImportError as exc:  # pragma: no cover - optional dependency
    raise SystemExit(
        "El módulo 'playhouse' no está instalado. Instala peewee con extras:\n"
        "  pip install peewee\n"
        "o bien agrega 'playhouse' a tu entorno antes de ejecutar este script."
    ) from exc

from utils import get_datadir


def parse_args() -> argparse.Namespace:
    default_db = Path(get_datadir()) / "insumos.db"
    parser = argparse.ArgumentParser(description="Generate Peewee models from a SQLite database.")
    parser.add_argument(
        "--db-path",
        default=str(default_db),
        help=f"Ruta a la base SQLite (default: {default_db})",
    )
    parser.add_argument(
        "--output",
        default="db/generated_models.py",
        help="Archivo donde se guardarán los modelos generados.",
    )
    parser.add_argument(
        "--schema",
        default=None,
        help="Nombre del esquema (para bases con múltiples schemas).",
    )
    parser.add_argument(
        "--tables",
        nargs="*",
        default=None,
        help="Lista de tablas a incluir. Si se omite, se introspectan todas.",
    )
    return parser.parse_args()


def generate_models(
    db_path: Path,
    output_path: Path,
    schema: str | None = None,
    tables: list[str] | None = None,
) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"No se encontró la base de datos: {db_path}")

    database = SqliteExtDatabase(str(db_path))
    introspector = Introspector.from_database(database, schema=schema)

    metadata = introspector.introspect(
        tables if tables else None,
        literal_column_names=False,
        include_views=False,
    )

    if not metadata.model_names:
        raise RuntimeError(
            "La base de datos no tiene tablas introspectables. ¿Sincronizaste el plan offline o apuntaste al archivo correcto?"
        )

    model_specs: list[str] = []
    imports: set[str] = {"Model"}
    extra_imports: defaultdict[str, set[str]] = defaultdict(set)
    ParamTuple = tuple[str, object, bool]
    needs_unknown_field = False

    def to_camel(name: str) -> str:
        parts = name.strip("_").split("_")
        return "".join(part.capitalize() or "_" for part in parts)

    def format_value(value: object, *, raw: bool = False) -> str:
        if raw:
            return str(value)
        return repr(value)

    def render_kwargs(pairs: list[ParamTuple]) -> str:
        if not pairs:
            return ""
        return ", ".join(f"{key}={format_value(val, raw=raw)}" for key, val, raw in pairs)

    pending: set[str] = set()
    rendered: dict[str, str] = {}

    def column_attr_name(table: str, column_name: str) -> str:
        column = metadata.columns[table][column_name]
        return cast(str, column.name)

    schema_value = getattr(metadata, "schema", None)

    def ensure_model(table: str) -> None:
        nonlocal needs_unknown_field
        if table in rendered:
            return

        pending.add(table)

        for fk in metadata.foreign_keys[table]:
            dest = fk.dest_table
            if dest == table or dest in rendered:
                continue
            if dest in pending:
                continue
            ensure_model(dest)

        columns = metadata.columns[table]
        primary_keys = metadata.primary_keys[table]

        meta_lines: list[str] = []
        fields_code: list[str] = []
        composite_pk = len(primary_keys) > 1

        if schema_value:
            meta_lines.append(f"schema = {schema_value!r}")
        meta_lines.append(f"table_name = {table!r}")

        if composite_pk:
            imports.add("CompositeKey")
            pk_fields = ", ".join(repr(columns[col].name) for col in primary_keys)
            meta_lines.append(f"primary_key = CompositeKey({pk_fields})")

        index_defs: list[str] = []
        for index in metadata.indexes[table]:
            cols = tuple(column_attr_name(table, col) for col in index.columns)
            index_defs.append(f"({cols!r}, {index.unique})")
        if index_defs:
            payload = "\n".join(f"    {item}," for item in index_defs)
            meta_lines.append("indexes = (\n" + payload + "\n)")

        for column_name, column in columns.items():
            field_cls = column.field_class
            field_class_name = field_cls.__name__
            module_name = field_cls.__module__

            if field_class_name == "UnknownField":
                raw_type = (column.raw_column_type or "").upper()
                if raw_type == "JSON":
                    field_class_name = "JSONField"
                    module_name = "playhouse.sqlite_ext"
                else:
                    needs_unknown_field = True

            if field_class_name != "UnknownField":
                if module_name.startswith("peewee"):
                    imports.add(field_class_name)
                else:
                    extra_imports[module_name].add(field_class_name)

            params: list[ParamTuple] = []

            if column.column_name != column.name:
                params.append(("column_name", column.column_name, False))

            if column.nullable and not column.primary_key:
                params.append(("null", True, True))

            if composite_pk and column.primary_key:
                if field_class_name == "AutoField":
                    imports.add("IntegerField")
                    field_class_name = "IntegerField"
                    params.append(("primary_key", False, True))
                else:
                    params.append(("primary_key", False, True))
            elif column.primary_key and not (
                field_class_name == "AutoField" and column.name == "id"
            ):
                params.append(("primary_key", True, True))

            if column.unique and not column.primary_key:
                params.append(("unique", True, True))
            elif column.index and not column.primary_key:
                params.append(("index", True, True))

            if column.is_foreign_key():
                fk_meta = column.foreign_key
                if fk_meta is None:
                    raise RuntimeError(f"Metadata incompleta para FK en {table}.{column_name}")
                dest_table = fk_meta.dest_table
                dest_column = fk_meta.dest_column
                if dest_table == table:
                    params.append(("model", "self", False))
                elif dest_table in rendered:
                    dest_model = rendered[dest_table]
                    params.append(("model", dest_model, True))
                else:
                    dest_model = to_camel(dest_table)
                    params.append(("model", dest_model, True))
                params.append(("backref", f"{table}_{column.column_name}_rel", False))
                params.append(
                    (
                        "field",
                        f"{to_camel(dest_table)}.{column_attr_name(dest_table, dest_column)}",
                        True,
                    )
                )

            if column.default is not None:
                imports.add("SQL")
                params.append(("constraints", f"[SQL('DEFAULT {column.default}')]", True))

            if column.extra_parameters:
                params.append(("extra_parameters", column.extra_parameters, False))

            field_definition = f"{column.name} = {field_class_name}({render_kwargs(params)})"
            fields_code.append(field_definition)

        meta_block = "    class Meta:\n" + indent("\n".join(meta_lines), " " * 8)
        model_name = metadata.model_names.get(table, to_camel(table))
        rendered[table] = model_name

        body = "\n".join(f"    {line}" for line in fields_code) if fields_code else "    pass"
        model_code = f"class {model_name}(BaseModel):\n{body}\n\n{meta_block}\n"
        model_specs.append(model_code)

        pending.remove(table)

    for table_name in sorted(metadata.model_names.keys()):
        ensure_model(table_name)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        fh.write("# -*- coding: utf-8 -*-\n")
        fh.write("# Auto-generado por scripts/generate_models.py\n")
        fh.write("# ¡No edites este archivo manualmente!\n\n")
        fh.write("from __future__ import annotations\n\n")

        if imports:
            fh.write(f"from peewee import {', '.join(sorted(imports))}\n")
        for module, names in sorted(extra_imports.items()):
            fh.write(f"from {module} import {', '.join(sorted(names))}\n")
        fh.write("from db import db\n\n")

        if needs_unknown_field:
            fh.write("class UnknownField(object):\n")
            fh.write("    def __init__(self, *_, **__):\n")
            fh.write(
                "        raise NotImplementedError('Campo no soportado por peewee-autogen')\n\n"
            )

        fh.write("class BaseModel(Model):\n")
        fh.write("    class Meta:\n")
        if schema:
            fh.write(f"        schema = {schema!r}\n")
        fh.write("        database = db\n\n")

        for block in model_specs:
            fh.write(block)
            fh.write("\n")

    print(f"[offline] Modelos generados en {output_path}")


def main() -> None:
    args = parse_args()
    db_path = Path(args.db_path).expanduser()
    output_path = Path(args.output)

    try:
        generate_models(db_path, output_path, schema=args.schema, tables=args.tables)
    except Exception as exc:  # pragma: no cover - CLI guard
        print(f"[offline] Error generando modelos: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
