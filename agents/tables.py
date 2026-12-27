"""Bounded local CSV aggregation with optional exclusive publication."""

import csv
import io
import os
import tempfile
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

SPEC = [
    {
        "path": "Source CSV path",
        "group_by": "Category column",
        "value_column": "Numeric column or column to count",
        "operation": "sum, count, min, max or mean",
        "filter_column": "Column to filter for the requested subset, or * for all rows",
        "filter_value": "Exact value for filter_column, or * for all rows",
        "output": "Optional NEW CSV path. Omit for preview only.",
    },
    "Aggregate the entire CSV locally, optionally filter, sort by result descending and save with headers group_by and value_column. Prefer for large tables.",
    "approval",
    "source and matching row counts and saved bytes verified",
]


def query(
    path,
    group_by,
    value_column,
    operation,
    filter_column=None,
    filter_value=None,
    output=None,
    stopped=lambda: False,
    review=None,
):
    if filter_column == filter_value == "*":
        filter_column = filter_value = None
    source = Path(path).expanduser()
    if (
        not source.is_file()
        or source.suffix.lower() != ".csv"
        or source.stat().st_size > 32000000
    ):
        raise ValueError("Expected a local CSV up to 32 MB.")
    if (
        (filter_column is None) != (filter_value is None)
        or operation not in {"sum", "mean", "count", "min", "max"}
        or group_by == value_column
    ):
        raise ValueError("Check aggregation and filter parameters.")
    groups = {}
    total = matched = 0
    with source.open(encoding="utf-8-sig", newline="") as f, localcontext() as ctx:
        ctx.prec = 60
        data = csv.DictReader(f, strict=True)
        headers = data.fieldnames or []
        cols = {group_by, value_column}
        if filter_column is not None:
            cols.add(filter_column)
        if not cols.issubset(headers) or len(set(headers)) != len(headers):
            raise ValueError("Check column names against " + str(headers)[:250])
        for row in data:
            total += 1
            if (
                stopped()
                or total > 500000
                or len(groups) > 20000
                or None in row
                or None in row.values()
            ):
                raise ValueError("Cancelled, malformed or oversized table.")
            if filter_column and row[filter_column] != filter_value:
                continue
            key = row[group_by]
            try:
                v = Decimal(1) if operation == "count" else Decimal(row[value_column])
            except InvalidOperation as exc:
                raise ValueError(f"Non-numeric value at row {total}") from exc
            if (
                not v.is_finite()
                or abs(v.adjusted()) > 22
                or len(v.as_tuple().digits) > 24
            ):
                raise ValueError("Unsupported numeric precision.")
            count, val = groups.get(
                key, (0, v if operation in {"min", "max"} else Decimal(0))
            )
            groups[key] = (
                count + 1,
                min(val, v)
                if operation == "min"
                else max(val, v)
                if operation == "max"
                else val + v,
            )
            matched += 1
        rows = sorted(
            ((k, v / n if operation == "mean" else v) for k, (n, v) in groups.items()),
            key=lambda r: (-r[1], r[0]),
        )
        if not rows:
            raise ValueError("No matching rows. Check the exact filter.")
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([group_by, value_column])
        for k, v in rows:
            if output and any(
                s.lstrip().startswith(("=", "+", "-", "@"))
                for s in (k, group_by, value_column)
            ):
                raise ValueError("Potential spreadsheet formula in label.")
            writer.writerow([k, format(v, "f")])
    content = buf.getvalue()
    receipt = f"{operation} of {value_column} by {group_by}. Matched {matched}/{total} rows, {len(rows)} groups."
    if filter_column:
        receipt += f" Filter: {filter_column} equals {filter_value!r}."
    if output:
        if review:
            problem = review(receipt + "\n" + content[:500])
            if problem:
                raise ValueError("Output not saved. " + problem)
        dest = Path(output).expanduser()
        if dest.suffix.lower() != ".csv":
            raise ValueError("Choose a CSV destination.")
        with tempfile.NamedTemporaryFile(dir=dest.parent) as tmp:
            tmp.write(content.encode())
            tmp.flush()
            if stopped():
                raise ValueError("Cancelled.")
            os.link(tmp.name, dest)
            if dest.read_bytes() != content.encode():
                raise ValueError("Could not verify saved bytes.")
        receipt += f" Saved and verified {dest}."
    return receipt + "\n" + content[:2200]
