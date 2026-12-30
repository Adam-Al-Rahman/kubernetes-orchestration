#!/usr/bin/env python3
"""Check the project before it is committed. Changes nothing.

Finds manifests that do not build, are missing from their layer or are refused by
the cluster, images without a digest, broken scripts, and values from .secrets/
in files that Git would publish.
"""
import os, pathlib, re, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
KUBECTL = os.environ.get("KUBECTL", "kubectl")
CONFIG = os.environ.get("KLAB_CONFIG", "k0sctl.yaml")
CLUSTER = ROOT / "cluster"
# Made during the first start, because only the new cluster can encrypt them.
LATER = {"platform-system/bootstrap-secrets.yaml": "task seal-bootstrap", "gateway/ca.yaml": "task https-authority",
         "apps/postgres-ca.yaml": "task postgres-authority", "backends/postgres-ca.crt": "task postgres-authority"}


def run(*args, stdin=None):
    try:
        return subprocess.run([str(a) for a in args], input=stdin, text=True, capture_output=True, timeout=120, check=False, cwd=ROOT)
    except FileNotFoundError:
        return subprocess.CompletedProcess(args, 127, "", f"{args[0]} is not installed")


def error(result):
    return (result.stderr or result.stdout).strip()[-600:]


def project_files():
    """What Git tracks or would add."""
    listed = run("git", "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if listed.returncode:
        raise SystemExit(f"cannot list the project files: {error(listed)}")
    return [ROOT / name for name in listed.stdout.split("\0") if name and (ROOT / name).is_file()]


def check_config():
    if not (ROOT / ".secrets/encryption-config.yaml").exists():
        yield (".secrets/encryption-config.yaml is missing. New cluster: task security-material. "
               "Existing cluster: restore the file from a backup; a new key cannot read the old Secrets.")
        return
    result = run("klab", "--config", CONFIG, "cluster", "validate")
    if result.returncode:
        yield error(result)


def not_there_yet():
    """Matches complaints about what Flux installs before it applies the layer in question."""
    declared = {name for file in CLUSTER.rglob("*.yaml")
                for name in re.findall(r"^kind: Namespace\nmetadata:\n  name: (\S+)", file.read_text(), re.M)}
    versions = set(run(KUBECTL, "api-versions").stdout.split())

    def matches(line):
        if found := re.search(r'namespaces "([^"]+)" not found', line):
            return found[1] in declared
        if found := re.search(r'no matches for kind "[^"]+" in version "([^"]+)"', line):
            return found[1] not in versions
        return "ensure CRDs are installed first" in line
    return matches


def check_layers():
    sync = (CLUSTER / "sync/kustomizations.yaml").read_text()
    layers = {(ROOT / path).resolve() for path in re.findall(r"^  path: (\S+)", sync, re.M)}
    folders = {file.parent for file in CLUSTER.glob("*/kustomization.yaml")}
    for folder in sorted(layers ^ folders):
        yield f"{folder.relative_to(ROOT)}: a layer needs both a kustomization.yaml and an entry in cluster/sync"
    online = run(KUBECTL, "get", "--raw", "/readyz").returncode == 0
    missing = {(CLUSTER / file).parent: task for file, task in LATER.items() if not (CLUSTER / file).exists()}
    for folder, task in missing.items():
        print(f"  note  {folder.relative_to(ROOT)} is not checked before: {task}")
    expected, waiting = not_there_yet(), []
    for folder in sorted((layers & folders - missing.keys()) | {CLUSTER}):
        built = run(KUBECTL, "kustomize", folder)
        if built.returncode:
            yield f"{folder.relative_to(ROOT)}: {error(built)}"
        elif online:
            checked = run(KUBECTL, "apply", "--server-side", "--dry-run=server", "--force-conflicts",
                          "--field-manager=validate", "-f", "-", stdin=built.stdout)
            if checked.returncode:
                problems = [line for line in checked.stderr.splitlines() if line.strip() and not expected(line)]
                if problems or not checked.stderr.strip():
                    yield f"{folder.relative_to(ROOT)}: " + "\n".join(problems)[-600:]
                else:
                    waiting.append(folder.name)
    if waiting:
        print(f"  note  only partly checked, because Flux has not installed what they need yet: {', '.join(waiting)}")
    if not online:
        print("  note  the cluster does not answer, so it did not check the manifests")


def check_images():
    for file in CLUSTER.rglob("*.yaml"):
        for image in re.findall(r"^\s*(?:- )?(?:image|imageName): (?:&\S+ )?([^\s*]\S*)$", file.read_text(), re.M):
            if "@sha256:" not in image:
                yield f"{file.relative_to(ROOT)}: {image} has no digest"


def check_scripts():
    shell = sorted([*(ROOT / "scripts").glob("*.sh"), *(ROOT / "tests").glob("*.sh")])
    for script in shell:
        result = run("bash", "-n", script)
        if result.returncode:
            yield error(result)
    if shutil.which("shellcheck"):
        result = run("shellcheck", "-S", "warning", *shell)
        if result.returncode:
            yield result.stdout.strip()
    for script in sorted([*(ROOT / "scripts").glob("*.py"), *(ROOT / "tests").glob("*.py")]):
        try:
            compile(script.read_text(), script.name, "exec")
        except SyntaxError as problem:
            yield str(problem)


def secret_values():
    for file in (ROOT / ".secrets").rglob("*"):
        if file.is_file():
            for word in re.split(r"[\s=:\"',]+", file.read_text(errors="ignore")):
                # Generated values mix digits and letters. API versions such as example.io/v1 do too.
                if len(word) >= 16 and re.search(r"\d", word) and re.search(r"[A-Za-z]", word) \
                        and not re.fullmatch(r"[a-z0-9.-]+\.[a-z]+/v\d\w*", word):
                    yield word


def check_secrets():
    values = set(secret_values())
    for file in project_files():
        if ".secrets" in file.parts or ".klab" in file.parts:
            yield f"{file.relative_to(ROOT)} must not be in Git"
            continue
        text = file.read_text(errors="ignore")
        if any(value in text for value in values) or re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text):
            yield f"{file.relative_to(ROOT)} contains a secret"


def main():
    failed = False
    for name, check in (("klab accepts the configuration", check_config),
                        ("every layer builds and is accepted", check_layers), ("images in the manifests have a digest", check_images),
                        ("scripts have no errors", check_scripts), ("no secret would be published", check_secrets)):
        problems = list(check())
        failed = failed or bool(problems)
        print(f"  {'FAIL' if problems else 'PASS'}  {name}")
        for problem in problems:
            print("        " + problem.replace("\n", "\n        "))
    sys.exit(failed)


if __name__ == "__main__":
    main()
