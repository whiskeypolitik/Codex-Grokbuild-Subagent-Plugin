#!/usr/bin/env python3
import hashlib, re, stat, sys
from pathlib import Path
AUTHORITY = ("AGENTS.md", "docs/superpowers/specs/2026-07-11-grokbuild-acp-bridge-design.md", "docs/superpowers/plans/2026-07-11-grokbuild-acp-bridge.md", "plugins/grokbuild-subagent/README.md")
FINAL = AUTHORITY + ("README.md", "CONTRIBUTING.md", "SECURITY.md", "LICENSE")
SLUGS = ("AGENTS", "acp-design", "acp-plan", "plugin-readme", "root-readme", "contributing", "security", "license")
FINDING = re.compile(r"FINDING: severity=(CRITICAL|IMPORTANT|MINOR) path=\S+ line=[0-9]+ contract=\S+ remediation=.+")
def validate(round_root: Path, kind: str, repo_root: Path) -> int:
    documents = AUTHORITY if kind == "authority" else FINAL if kind == "final" else ()
    if not documents or stat.S_IMODE(round_root.stat().st_mode) != 0o700: return 2
    expected = {f"round-{kind}-sol-high-{slug}.md" for slug in SLUGS[:len(documents)]}
    expected.add(f"round-{kind}-sol-xhigh-interdoc.md")
    if {path.name for path in round_root.glob("*.md")} != expected: return 2
    rows = [line.split("\t") for line in (round_root / "input-manifest.tsv").read_text(encoding="utf-8").splitlines()]
    if any(len(row) != 3 for row in rows) or [row[0] for row in rows] != list(documents): return 2
    for relative, digest, mode in rows:
        path = repo_root / relative
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest: return 2
        if f"{stat.S_IMODE(path.stat().st_mode):04o}" != mode: return 2
    failed = False
    for name in sorted(expected):
        lines = (round_root / name).read_text(encoding="utf-8").splitlines()
        offset = 1 if name.endswith("interdoc.md") else 0
        if offset and (not lines or lines[0] != "SCOPE: INTER_DOCUMENT"): return 2
        if len(lines) < offset + 4 or not re.fullmatch(r"VERDICT: (READY|NOT_READY)", lines[offset]): return 2
        counts = {}
        for key, line in zip(("CRITICAL", "IMPORTANT", "MINOR"), lines[offset + 1:offset + 4], strict=True):
            match = re.fullmatch(fr"{key}: ([0-9]+)", line)
            if match is None: return 2
            counts[key] = int(match.group(1))
        observed = {key: 0 for key in counts}
        for line in lines[offset + 4:]:
            match = FINDING.fullmatch(line)
            if match is None: return 2
            observed[match.group(1)] += 1
        ready = counts["CRITICAL"] == counts["IMPORTANT"] == 0
        if observed != counts or lines[offset] != f"VERDICT: {'READY' if ready else 'NOT_READY'}": return 2
        failed |= not ready
    return 1 if failed else 0
def main() -> int:
    if len(sys.argv) != 4: return 2
    try:
        return validate(Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3]).resolve())
    except (OSError, UnicodeError, ValueError): return 2
if __name__ == "__main__":
    raise SystemExit(main())
