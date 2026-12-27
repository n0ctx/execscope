#!/usr/bin/env python3
"""Project layouts whose verdict was wrong once: preflight_verdicts.py BINARY

`{major}` is the installed major version, so the cases hold on any machine that has a
runnable node and python3.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

LOW, HIGH = "<1", ">=99"
MODERN = '[project]\nname="c"\nrequires-python=">=3"\n'
# name, tool, directory to inspect, files, expected state
CASES = [
    ("an unrelated parent setup.cfg does not govern", "python", "c/src", {"setup.cfg": f"[options]\npython_requires={LOW}", "c/pyproject.toml": MODERN}, "ready"),
    ("an unrelated parent pyproject does not govern", "python", "c", {"pyproject.toml": MODERN.replace(">=3", LOW), "c/setup.cfg": "[options]\npython_requires = >=3"}, "ready"),
    ("a tool-only setup.cfg does not hide the project", "python", "tests", {"setup.cfg": f"[metadata]\nname=a\n[options]\npython_requires={HIGH}", "tests/setup.cfg": "[flake8]\nmax-line-length=99"}, "blocked"),
    ("setup.cfg accepts a colon", "python", ".", {"setup.cfg": f"[options]\npython_requires: {HIGH}"}, "blocked"),
    ("setup.cfg keys ignore case, comments are skipped", "python", ".", {"setup.cfg": f"[options]\n# python_requires = >=3\nPython_Requires =\n  # why\n  {HIGH}"}, "blocked"),
    ("setup.cfg reads only [options]", "python", ".", {"setup.cfg": f"[options]\nzip_safe = no\n[other]\npython_requires = {HIGH}"}, "ready"),
    ("setup.cfg section and key may be indented", "python", ".", {"setup.cfg": f"  [options]\n  zip_safe = no\n  python_requires = {HIGH}"}, "blocked"),
    ("setup.cfg values continue after a blank line", "python", ".", {"setup.cfg": f"[options]\npython_requires = >=3\n\n    ,{LOW}"}, "blocked"),
    ("setup.cfg inherits [DEFAULT]", "python", ".", {"setup.cfg": f"[DEFAULT]\npython_requires={HIGH}\n[options]\nzip_safe=1"}, "blocked"),
    ("a devEngines that is not an object is not absence", "node", ".", {"package.json": {"name": "a", "devEngines": "node@1"}}, "unverified"),
    ("a misspelled devEngines field is not absence", "node", ".", {"package.json": {"name": "a", "devEngines": {"runtimes": {"name": "node", "version": "1"}}}}, "unverified"),
    ("another runtime does not make node ready", "node", ".", {"package.json": {"name": "a", "devEngines": {"runtime": {"name": "deno", "version": "2"}}}}, "unverified"),
    ("a devEngines string is not absence", "node", ".", {"package.json": {"name": "a", "devEngines": {"runtime": "node@1"}}}, "unverified"),
    ("a devEngines unknown name is not absence", "node", ".", {"package.json": {"name": "a", "devEngines": {"runtime": {"name": "Node", "version": "1"}}}}, "unverified"),
    ("devEngines onFail=warn is advice", "node", ".", {"package.json": {"name": "a", "devEngines": {"runtime": {"name": "node", "version": "1", "onFail": "warn"}}}}, "ready"),
    ("a comma is not npm syntax", "node", ".", {"package.json": {"name": "a", "engines": {"node": ">=1, <999"}}}, "unverified"),
    ("mise core: is the plain tool", "node", ".", {"mise.toml": '[tools]\n"core:node" = "1"'}, "blocked"),
    ("another mise backend is not understood", "node", ".", {"mise.toml": '[tools]\n"asdf:node" = "1"'}, "unverified"),
    ("a satisfied range is ready", "node", ".", {"package.json": {"name": "a", "engines": {"node": "^{major} || >=999"}}}, "ready"),
]


def item(binary, cwd, tool):
    out = subprocess.run([binary, "inspect", "--detail", "full", "--cwd", str(cwd), "--requires", tool], capture_output=True, text=True, timeout=20)
    return json.loads(out.stdout)["preflight"]["requirements"][0]


def main():
    binary, failed = str(Path(sys.argv[1]).resolve()), 0
    with tempfile.TemporaryDirectory() as tmp:
        empty = Path(tmp, "empty")
        empty.mkdir()
        plain = {tool: item(binary, empty, tool) for tool in ("node", "python")}
        for number, (name, tool, where, files, want) in enumerate(CASES):
            if plain[tool]["outcome"] != "ready":
                print(f"skip  {name}: {tool} is {plain[tool]['outcome']} without a project")
                continue
            root = Path(tmp, str(number))
            (root / where).mkdir(parents=True)
            (root / ".git").mkdir()
            major = str(plain[tool].get("verified_version") or "").split(".")[0]
            for file, text in files.items():
                (root / file).parent.mkdir(parents=True, exist_ok=True)
                text = text if isinstance(text, str) else json.dumps(text)
                (root / file).write_text(text.replace("{major}", major), encoding="utf-8")
            got = item(binary, root / where, tool)["outcome"]
            failed += got != want
            print(f"{'ok   ' if got == want else 'FAIL '} {name}: {got}" + ("" if got == want else f", expected {want}"))
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
