#!/usr/bin/env python3
"""Look for known vulnerabilities in container images with grype.

  scan-images.py IMAGES   a file with one image per line

Fails on a problem that an update would fix and that is critical or already used
by attackers, unless security/accepted-vulnerabilities.toml accepts it for now.
"""
import collections, datetime, fnmatch, json, os, pathlib, re, subprocess, sys, tomllib

ROOT = pathlib.Path(__file__).resolve().parent.parent
TODAY = datetime.date.today()


def reference(image):
    """The full name, by digest when there is one."""
    first = image.split("/")[0]
    if "/" not in image or not ("." in first or ":" in first):
        image = "docker.io/" + image
    name, _, digest = image.partition("@")
    return re.sub(r":[^:/]+$", "", name) + "@" + digest if digest else name


def scan(image):
    for _ in range(3):
        result = subprocess.run(["grype", "-q", "-o", "json", "registry:" + image], capture_output=True, text=True, check=False)
        if result.returncode == 0:
            return json.loads(result.stdout)["matches"]
    raise RuntimeError(result.stderr.strip()[-300:])


def main():
    accepted = tomllib.loads((ROOT / "security/accepted-vulnerabilities.toml").read_text())["accept"]
    used, problems, broken, rows = set(), [], [], []
    for image in map(reference, pathlib.Path(sys.argv[1]).read_text().split()):
        name = re.sub(r"[@:][^/]*$", "", image)
        try:
            matches = scan(image)
        except RuntimeError as error:
            broken.append(f"{name}: {error}")
            continue
        found = {}
        for match in matches:
            v = match["vulnerability"]
            found[v["id"], match["artifact"]["name"]] = (v["severity"], v["fix"]["state"] == "fixed", bool(v.get("knownExploited")),
                                                         match["artifact"]["version"], ", ".join(v["fix"].get("versions") or []))
        count = collections.Counter(severity for severity, *_ in found.values())
        new = 0
        for (key, package), (severity, fixed, exploited, version, fix) in sorted(found.items()):
            if not fixed or not (exploited or severity == "Critical"):
                continue
            rule = next((i for i, a in enumerate(accepted) if a["until"] >= TODAY and fnmatch.fnmatch(name, a["image"])
                         and fnmatch.fnmatch(key, a["id"])), None)
            if rule is None:
                new += 1
                problems.append(f"{name}: {key} in {package} {version}, fixed in {fix}" + (", used by attackers" if exploited else ""))
            else:
                used.add(rule)
        rows.append(f"| {name} | {count['Critical']} | {count['High']} | {new} |")
    report = ["## Known vulnerabilities", "", "| Image | Critical | High | New, with a fix |", "|---|---:|---:|---:|", *rows, ""]
    report += [f"- **{p}**" for p in problems] + [f"- not scanned: {b}" for b in broken]
    report += [f"- no longer needed in accepted-vulnerabilities.toml: {a['image']} {a['id']}" for i, a in enumerate(accepted) if i not in used]
    print("\n".join(report))
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as file:
            file.write("\n".join(report) + "\n")
    sys.exit(bool(problems or broken))


if __name__ == "__main__":
    main()
