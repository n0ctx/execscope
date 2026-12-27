#!/usr/bin/env python3
"""Regenerate fixtures/version_ranges.in from each ecosystem's own range implementation.

    uv run --no-project --with packaging --with poetry-core tests/version_ranges.py

Needs `node` and the semver package bundled with npm (or SEMVER=/path/to/semver).
"""
import json
import os
from pathlib import Path
import random
import re
import subprocess

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from poetry.core.constraints.version import Version, parse_constraint

OUT = Path(__file__).parent / "fixtures" / "version_ranges.in"
# Requirements copied from widely used packages; the rest is generated.
REAL = {
    "npm": ["^20.19.0 || >=22.12.0", ">=18 <23", ">= 18", "^18 || ^20 || >= 21", "18.x || 20.x", "*", "", ">=0.10.0",
            "^18.18.0 || ^20.9.0 || >=21.1.0", "14 || >=16.14", "~22.1", "1.2 - 2.3.4", "1.2.3 - 2", "^0.0.3", "^0.1", "^0", "x"],
    "python": [">=3.9,<4.0", "~=3.10", "~=3.10.2", ">=3.9,!=3.9.7", "==3.12.*", "!=3.10.*", ">=2.7, !=3.0.*, !=3.1.*", ">3.9", "<=3.12"],
    "poetry": ["^3.11", "^3.8.1", "~3.10", "~3", ">=3.9,<4.0", "*", "3.12.*", "~2.7 || ^3.6", "^2.7 || >=3.8,<3.13", "3.11", ">=3.9 <3.13"],
}


def generated(rng, ecosystem):
    def number():
        return str(rng.choice([0, 0, 1, 2, 3]))

    def version():
        parts = [number() for _ in range(rng.randint(1, 3))]
        return ".".join(parts)

    def clause():
        operators = {"npm": ["", "=", ">=", "<=", ">", "<", "^", "~"], "python": ["==", "!=", ">=", "<=", ">", "<", "~="],
                     "poetry": ["", "==", "!=", ">=", "<=", ">", "<", "^", "~"]}[ecosystem]
        op, value = rng.choice(operators), version()
        if ecosystem == "npm" and rng.random() < .2:
            value += rng.choice([".x", ".*"]) if value.count(".") < 2 else ""
        elif op in ("==", "!=") and value.count(".") < 2 and rng.random() < .5:
            value += ".*"
        return op + rng.choice(["", "", " "]) * bool(op) + value

    def every():
        return (" " if ecosystem == "npm" else ",").join(clause() for _ in range(rng.choice([1, 1, 2, 3])))

    if ecosystem == "python":
        return every()
    if ecosystem == "npm" and rng.random() < .1:
        return f"{version()} - {version()}"
    return " || ".join(every() for _ in range(rng.choice([1, 1, 2])))


def npm(rows):
    root = os.environ.get("SEMVER") or Path(subprocess.check_output(["npm", "root", "-g"], text=True).strip()) / "npm/node_modules/semver"
    script = ("const s=require(process.argv[1]);const r=JSON.parse(require('fs').readFileSync(0));"
              "console.log(JSON.stringify(r.map(([v,q])=>s.validRange(q)===null?null:s.satisfies(v,q))))")
    return json.loads(subprocess.run(["node", "-e", script, str(root)], input=json.dumps(rows), capture_output=True, text=True, check=True).stdout)


def python(rows):
    def one(installed, range_):
        try:
            return SpecifierSet(range_).contains(installed)
        except InvalidSpecifier:
            return None
    return [one(*row) for row in rows]


def poetry(rows):
    def one(installed, range_):
        try:
            return parse_constraint(range_).allows(Version.parse(installed))
        except ValueError:
            return None
    return [one(*row) for row in rows]


def main():
    rng = random.Random(3)
    lines = ["&["]
    for ecosystem, oracle in (("npm", npm), ("python", python), ("poetry", poetry)):
        installed = {"npm": ["18.20.0", "20.9.0", "22.12.0", "26.13.0", "1.2.3", "2.3.4", "0.0.3"]}.get(
            ecosystem, ["2.7.18", "3.9.7", "3.10.0", "3.12.5", "3.15.2", "4.0.0"])
        rows = [(v, r) for r in REAL[ecosystem] for v in installed]
        if ecosystem != "python":  # Caret bounds move with the leading zeros.
            rows += [(v, r) for r in ("^0", "^0.0", "^0.1", "^0.0.1", "^0.1.1", "^1.0") for v in ("0.0.1", "0.0.2", "0.1.1", "0.1.2", "0.2.0", "1.0.0", "1.1.0", "2.0.0")]
        for _ in range(250):
            range_ = generated(rng, ecosystem)
            # Stay near a bound of the range: far-away versions cannot tell operators apart.
            near = [int(n) for n in rng.choice(re.findall(r"\d+(?:\.\d+)*", range_)).split(".")]
            near += [rng.choice([0, 1, 2]) for _ in range(3 - len(near))]
            near[rng.randrange(3)] += rng.choice([0, 1])
            rows.append((".".join(map(str, near)), range_))
        for (version, range_), result in zip(rows, oracle(rows), strict=True):
            expected = "None" if result is None else f"Some({json.dumps(result)})"
            lines.append(f"    ({json.dumps(ecosystem)}, {json.dumps(version)}, {json.dumps(range_)}, {expected}),")
    OUT.write_text("\n".join([*lines, "]", ""]), encoding="utf-8")
    print(f"Wrote {len(lines) - 1} rows to {OUT}")


if __name__ == "__main__":
    main()
