"""Compare the graphs codegraph builds of real code at a commit and in the working tree.

usage: uv run python .github/skills/validate-change/corpus_diff.py <commit> [<repository folder> ...]

Builds the standard library, the environment's site-packages and each repository folder given (its files as git lists
them) with the commit's codegraph (its `src` unpacked into a temporary folder, put on PYTHONPATH) and with the working
tree's, one after the other, and prints for each corpus how long each side's build took and, for each record kind,
how many records each side holds that the other does not, with a few of them. Every changed record is explained
before a change is called done; a build much slower than the commit's is looked at too (the Graphify reading of
0.2.13: past speed work was measured with one-off scripts). Each corpus is built with no configuration (`config`,
`installed`), so a change to what config.py reads moves no record here."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import sysconfig
import tarfile
import tempfile
from collections import Counter
from pathlib import Path

#: Each record kind; one a side's version does not write (`uses`, before 0.4.0) is read as none.
KINDS = ("files", "symbols", "imports", "inherits", "covers", "uses")
SHOWN = 3
#: Run in a child process, so each side imports its own codegraph: the corpora come on stdin, and out comes a line a
#: corpus, the seconds its build took (`to_json` left out) and its graph, so a slower build shows beside the records;
#: each graph is let go before the next build, which it slowed by 3.5% (the review of this script).
DUMP = (
    "import json, sys, time\nfrom codegraph import build\n"
    "for files in json.load(sys.stdin):\n"
    "    start = time.perf_counter()\n"
    "    graph = build(files, commit='corpus')\n"
    "    print(time.perf_counter() - start, graph.to_json())\n"
    "    del graph\n"
)


def python_files(root: Path, skip: str = "") -> dict[str, str]:
    """Every Python file under `root`, by its path relative to it, `skip` and caches left out."""
    found = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root).as_posix()
        skipped = bool(skip) and relative.startswith(skip)
        if path.suffix in (".py", ".pyi") and "__pycache__" not in path.parts and path.is_file() and not skipped:
            found[relative] = path.read_bytes().decode("utf-8", "replace")
    return found


def listed_files(root: Path) -> dict[str, str]:
    """A repository's files as git lists them, each read as text."""
    names = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=True).stdout
    found = {}
    for name in names.decode().split("\0"):
        if name and (root / name).is_file():
            found[name] = (root / name).read_bytes().decode("utf-8", "replace")
    return found


def graphs(corpora: list[dict[str, str]], pythonpath: str | None) -> list[tuple[float, dict]]:
    """Each corpus's build seconds, measured once (a hint of a slower build, never a benchmark), and its graph, as JSON
    read back, built by the codegraph on `pythonpath` (the working tree's if None)."""
    env = None if pythonpath is None else {**os.environ, "PYTHONPATH": pythonpath}
    done = subprocess.run(
        [sys.executable, "-c", DUMP], input=json.dumps(corpora), capture_output=True, text=True, env=env, check=True
    )
    lines = (line.partition(" ") for line in done.stdout.splitlines())
    return [(float(seconds), json.loads(graph)) for seconds, _, graph in lines]


def compared(before: dict, after: dict) -> list[str]:
    """For each record kind, the records only one side holds: counts, and a few of each."""
    lines = []
    for kind in KINDS:
        old = Counter(json.dumps(one, sort_keys=True) for one in before.get(kind, []))
        new = Counter(json.dumps(one, sort_keys=True) for one in after.get(kind, []))
        gone, came = old - new, new - old
        if gone or came:
            lines.append(f"  {kind}: -{sum(gone.values())} +{sum(came.values())}")
            lines += [f"    - {one}" for one in list(gone)[:SHOWN]] + [f"    + {one}" for one in list(came)[:SHOWN]]
    return lines or ["  no record changed"]


def main(commit: str, repositories: list[str]) -> None:
    corpora = {
        "stdlib": python_files(Path(sysconfig.get_paths()["stdlib"]), skip="site-packages/"),
        "site-packages": python_files(Path(sysconfig.get_paths()["purelib"])),
        **{Path(one).resolve().name: listed_files(Path(one)) for one in repositories},
    }
    archive = subprocess.run(["git", "archive", "--format=tar", commit, "src"], capture_output=True, check=True).stdout
    with tempfile.TemporaryDirectory() as folder:
        with tarfile.open(fileobj=io.BytesIO(archive)) as held:
            held.extractall(folder, filter="data")
        before = graphs(list(corpora.values()), str(Path(folder) / "src"))
    after = graphs(list(corpora.values()), None)
    for name, (then, old), (now, new) in zip(corpora, before, after, strict=True):
        print(f"{name} ({len(corpora[name]):,} files), {commit} -> working tree, build {then:.2f} s -> {now:.2f} s")
        print("\n".join(compared(old, new)))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2:])
