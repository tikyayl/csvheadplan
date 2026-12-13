"""Build a 1-based column selection for a positional CSV import."""

import argparse
import csv
import json
import re
import sys
from pathlib import Path


DELIMITERS = {"comma": ",", "semicolon": ";", "tab": "\t"}


def read_header(path: Path, delimiter: str = ",") -> list[str]:
    try:
        # TextIO can decode ahead into the body. Defer UTF-8 validation to
        # the fields actually consumed by the CSV reader.
        with path.open(encoding="utf-8-sig", errors="surrogateescape", newline="") as stream:
            header = next(csv.reader(stream, delimiter=delimiter, strict=True), [])
        if not header:
            raise ValueError("missing CSV header")
        for position, name in enumerate(header, start=1):
            if not name:
                raise ValueError(f"empty column name at position {position}")
            if "\x00" in name:
                raise ValueError(f"NUL in column name at position {position}")
            try:
                name.encode("utf-8")
            except UnicodeEncodeError:
                raise ValueError(f"invalid UTF-8 in column name at position {position}") from None
        return header
    except (OSError, csv.Error, ValueError) as error:
        message = error.strerror if isinstance(error, OSError) and error.strerror else str(error)
        raise ValueError(f"{path}: {message}") from None


def parse_pair(value: str) -> tuple[int, int]:
    if not re.fullmatch(r"[1-9][0-9]*=[1-9][0-9]*", value):
        raise argparse.ArgumentTypeError("use EXPECTED=INCOMING, such as 2=4")
    target, source = value.split("=")
    return int(target), int(source)


def positions_by_name(header: list[str]) -> dict[str, list[int]]:
    positions: dict[str, list[int]] = {}
    for column, name in enumerate(header, start=1):
        positions.setdefault(name, []).append(column)
    return positions


def plan_columns(
    expected: list[str], incoming: list[str], pairs: list[tuple[int, int]]
) -> dict:
    assigned: dict[int, int] = {}
    used: set[int] = set()
    for target, source in pairs:
        if not (1 <= target <= len(expected) and 1 <= source <= len(incoming)):
            raise ValueError(f"pair {target}={source} is outside the headers")
        if target in assigned or source in used:
            raise ValueError(f"pair {target}={source} reuses an assigned column")
        if expected[target - 1] != incoming[source - 1]:
            raise ValueError(f"pair {target}={source} connects different names")
        assigned[target] = source
        used.add(source)

    targets = positions_by_name(expected)
    sources = positions_by_name(incoming)
    differences = []
    for name in dict.fromkeys([*targets, *sources]):
        left = len(targets.get(name, []))
        right = len(sources.get(name, []))
        if left != right:
            differences.append({"name": name, "expected": left, "incoming": right})
    if differences:
        return {"status": "mismatch", "differences": differences}

    groups = []
    for name, positions in targets.items():
        remaining = [column for column in positions if column not in assigned]
        available = [column for column in sources[name] if column not in used]
        if len(remaining) == 1:
            assigned[remaining[0]] = available[0]
        elif remaining:
            groups.append({"name": name, "expected": remaining, "incoming": available})
    if groups:
        return {"status": "ambiguous", "groups": groups}
    return {"status": "ok", "columns": [assigned[i] for i in range(1, len(expected) + 1)]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", type=Path, help="CSV in the importer's expected order")
    parser.add_argument("incoming", type=Path, help="CSV whose columns will be selected")
    for side in ("expected", "incoming"):
        parser.add_argument(
            f"--{side}-delimiter", choices=DELIMITERS, default="comma",
            help=f"field separator in the {side} file (default: comma)",
        )
    parser.add_argument(
        "--pair", action="append", type=parse_pair, default=[], metavar="EXPECTED=INCOMING",
        help="match two equally named columns by their 1-based positions (repeatable)",
    )
    args = parser.parse_args()
    try:
        expected = read_header(args.expected, DELIMITERS[args.expected_delimiter])
        incoming = read_header(args.incoming, DELIMITERS[args.incoming_delimiter])
        result = plan_columns(expected, incoming, args.pair)
    except ValueError as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps(result))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
