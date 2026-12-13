# csvheadplan

Work out which columns to select from a CSV export when an importer expects a fixed column order. Give `csvheadplan` an example of the expected layout and an incoming file. It compares their headers and prints a JSON plan with one incoming column number for each expected column.

## Try it

Use Python 3.11 or later. Run the commands from the repository directory. The script uses only the Python standard library.

The example importer expects `item,amount,amount,currency`. Its first amount is net and its second is gross. The supplier sends `amount,currency,item,amount` and documents the **last** amount as net. Both headers spell the two amount columns identically.

```console
$ python -X utf8 csvheadplan.py examples/expected.csv examples/incoming.csv
{"status": "ambiguous", "groups": [{"name": "amount", "expected": [2, 3], "incoming": [1, 4]}]}
```

Use that documentation to pair expected column 2 (net) with incoming column 4. The remaining amount is then determined.

```console
$ python -X utf8 csvheadplan.py examples/expected.csv examples/incoming.csv --pair 2=4
{"status": "ok", "columns": [3, 4, 1, 2]}
```

Read the incoming row `17,EUR,coffee,12` in positions **3, 4, 1, 2** to get `coffee,12,17,EUR`. Every number is one-based. Unique names match automatically. Repeat `--pair EXPECTED=INCOMING` if several duplicates need a decision. Use a pair only when you know the meaning of those columns for this export layout.

## Use the plan in Python

```python
import csv
import json
import subprocess
import sys

incoming = "examples/incoming.csv"
output = subprocess.check_output([
    sys.executable, "-X", "utf8", "csvheadplan.py",
    "examples/expected.csv", incoming, "--pair", "2=4",
])
columns = json.loads(output)["columns"]
with open(incoming, encoding="utf-8-sig", newline="") as stream:
    rows = csv.reader(stream)
    next(rows)
    for row in rows:
        if len(row) != len(columns):
            raise ValueError(f"Unexpected row width at line {rows.line_num}")
        print([row[i - 1] for i in columns])
```

For the included export this prints `['coffee', '12', '17', 'EUR']`.

## Input and exit codes

Use UTF-8 files with an optional BOM. Both files use a comma by default. If the supplier exports `amount;id` and your importer expects `id,amount`, add `--incoming-delimiter semicolon` to get the plan `[2, 1]`. For a tab-separated importer layout, use `--expected-delimiter tab`. Each option accepts `comma`, `semicolon` or `tab`. When applying the plan in Python, use the incoming file's separator in `csv.reader`, for example `csv.reader(stream, delimiter=";")`.

The header is the first logical CSV record. Quotes can enclose the selected separator and line breaks. Names are case-sensitive and spaces are significant. Empty names and NUL characters are rejected. Header fields are subject to Python's CSV field size limit. Rows after the header are outside the comparison. The command opens both files read-only.

| Exit | Output | Meaning |
| --- | --- | --- |
| 0 | `ok` on stdout | `columns` gives the complete selection in expected order. |
| 1 | `mismatch` on stdout | `differences` lists names whose occurrence counts differ, with both counts. |
| 1 | `ambiguous` on stdout | `groups` lists the unresolved positions for each repeated name. |
| 2 | Diagnostic on stderr | A file, header or argument is invalid. Each pair must connect equal names in range, and each position can appear in only one pair on its side. |

## Tests

```sh
python -X utf8 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)
