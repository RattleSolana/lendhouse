#!/usr/bin/env python3
"""Checks that each link between the current documents leads somewhere: a file, or a heading of one. An `archive` is left out."""
import pathlib
import re
import subprocess
import sys

REPO = pathlib.Path(__file__).resolve().parents[1]


def anchors(file):
    heads = re.findall(r"^#+ (.*)$", re.sub(r"^```.*?^```", "", file.read_text(), flags=re.M | re.S), re.M)
    plain = [re.sub(r"\[([^]]*)\]\([^)]*\)", r"\1", head).lower() for head in heads]
    return {re.sub(r"[^\w\- ]", "", head).strip().replace(" ", "-") for head in plain}


def main():
    listed = subprocess.run(["git", "ls-files", "*.md"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\n")
    files = [REPO / name for name in listed if name and not name.startswith("archive/") and (REPO / name).exists()]
    dead = []
    for file in files:
        text = re.sub(r"^```.*?^```", "", file.read_text(), flags=re.M | re.S)
        for link in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"\w+:", link):
                continue
            path, _, anchor = link.partition("#")
            target = (file.parent / path).resolve() if path else file
            if not target.exists() or anchor and target.suffix == ".md" and anchor not in anchors(target):
                dead.append(f"{file.relative_to(REPO)}: {link}")
    if dead:
        sys.exit("dead links:\n" + "\n".join(dead))
    print(f"The links of {len(files)} documents lead somewhere.")


main()
