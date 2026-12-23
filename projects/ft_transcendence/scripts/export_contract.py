"""Export the implemented HTTP and Python contracts from a clean, fixed Git checkout."""

import argparse
import hashlib
import inspect
import json
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel
from pydantic.json_schema import models_json_schema


CAPTURE_NAMES = {"checks-in-progress", "wait-for-review", "new-review", "reapproval-required", "approval-reusable", "prepare"}


def export(checkout: Path, output: Path, captures: Path | None, release_tag: str | None = None):
    def git(*args):
        return subprocess.check_output(["git", "-C", checkout, *args], text=True).strip()

    if git("status", "--porcelain", "--untracked-files=all", "--", "src", "integration", "uv.lock", "pyproject.toml"):
        raise SystemExit("Commit source and dependency changes before exporting a versioned contract.")
    if output.exists() and any(output.iterdir()):
        raise SystemExit("Choose an empty destination for this contract version.")
    commit = git("rev-parse", "HEAD")
    if release_tag is not None:
        ref = f"refs/tags/{release_tag}"
        try:
            git("check-ref-format", ref)
            tagged_commit = git("rev-parse", "--verify", f"{ref}^{{commit}}")
        except subprocess.CalledProcessError:
            raise SystemExit("The requested release tag must exist in the selected checkout.") from None
        if tagged_commit != commit:
            raise SystemExit("The release tag points to a different commit.")
    sys.path.insert(0, str(checkout / "src"))
    from crewloom_core.api import app
    from crewloom_core.contracts import shared_schemas

    python_source = Path(shared_schemas.__file__).resolve()
    if not python_source.is_relative_to(checkout / "src"):
        raise SystemExit("The imported contracts did not come from the selected checkout.")
    classes = [
        item for _, item in inspect.getmembers(shared_schemas, inspect.isclass)
        if item.__module__ == shared_schemas.__name__ and issubclass(item, BaseModel)
        and item is not shared_schemas.ContractModel
    ]
    _, definitions = models_json_schema([(cls, "validation") for cls in classes])
    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", **definitions}
    openapi = app.openapi()
    methods = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}

    def encoded(value):
        return (json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    files = {
        "openapi.json": encoded(openapi),
        "shared_schemas.py": subprocess.check_output(
            ["git", "-C", checkout, "show", f"{commit}:{python_source.relative_to(checkout).as_posix()}"]
        ),
        "shared-models.schema.json": encoded(schema),
    }
    guide = checkout / "integration" / "README.md"
    if guide.is_file():
        files["integration.md"] = guide.read_text(encoding="utf-8").encode("utf-8")
    if captures is not None:
        responses = sorted(captures.glob("*.json"))
        if {p.stem for p in responses} != CAPTURE_NAMES:
            raise SystemExit("The capture directory must contain all six CF-08 responses.")
        for response in responses:
            content = response.read_bytes()
            if json.loads(content).get("commit") != commit:
                raise SystemExit(f"The source commit of {response.name} differs from the checkout.")
            files["cf08/" + response.name] = content
    # Older release checkouts predate the migration_scripts helper.
    migrations = sorted(path.name for path in (checkout / "src/crewloom_core/db/migrations").glob("*.sql"))
    files["manifest.json"] = encoded({
        "commit": commit,
        "tree": git("rev-parse", f"{commit}^{{tree}}"),
        "migration_version": int(migrations[-1].split("_", 1)[0]),
        "migrations": migrations,
        **({"release_tag": release_tag} if release_tag is not None else {}),
        "operations": sum(len(methods.intersection(path)) for path in openapi["paths"].values()),
        "sha256": {name: hashlib.sha256(content).hexdigest() for name, content in files.items()},
    })
    output.mkdir(exist_ok=True, parents=True)
    for name, content in files.items():
        target = output / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--captures", type=Path, help="Directory of CF-08 HTTP captures for this exact checkout")
    parser.add_argument("--release-tag", help="Existing Git release tag pointing at the selected checkout's HEAD")
    args = parser.parse_args()
    export(args.checkout.resolve(), args.output.resolve(), args.captures, args.release_tag)
