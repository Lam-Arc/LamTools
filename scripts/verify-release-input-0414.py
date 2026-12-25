"""Validate the approved Windows 0.4.14 draft before it can become stable."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = "Lam-Arc/LamTools"
VERSION = "0.4.14"
PRIOR_VERSION = "0.4.13"
INSTALLER = f"Sunday_{VERSION}_x64-setup.exe"
PRIOR_INSTALLER = f"Sunday_{PRIOR_VERSION}_x64-setup.exe"
MANIFEST = "desktop-update.json"
CUDA_RUNTIME = "Sunday-TTS-Shared-CUDA-12.8-v1-windows-x64.zip"
BASE = f"repos/{REPO}/releases"
REDISTRIBUTION = {
    "Sunday-0.3.54-CrossDesk-dependencies.zip",
    "Sunday-0.3.54-CrossDesk-source.zip",
    "Sunday-0.3.54-Slint-crates.zip",
}


def check(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", path], timeout=120))


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked(row, name, expected):
    check(
        row["name"] == name
        and row["state"] == "uploaded"
        and row["size"] == expected["size"]
        and row["digest"] == "sha256:" + expected["sha256"],
        f"Release asset pin mismatch: {name}",
    )


def download(row, output, expected):
    checked(row, output.name, expected)
    with output.open("xb") as stream:
        subprocess.run(
            ["gh", "api", "--method", "GET", f"{BASE}/assets/{int(row['id'])}",
             "-H", "Accept: application/octet-stream"],
            stdout=stream,
            check=True,
            timeout=540,
        )
    check(
        output.stat().st_size == expected["size"] and sha256(output) == expected["sha256"],
        "Transferred bytes mismatch: " + output.name,
    )


def main():
    check(
        os.environ.get("GITHUB_REPOSITORY") == REPO
        and os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and os.environ.get("GITHUB_REF") == "refs/heads/sunday/windows-release-0.4.14"
        and re.fullmatch(r"[a-f0-9]{40}", os.environ.get("GITHUB_SHA", "")),
        "Repository, event, staging branch or revision mismatch",
    )
    pin_file = ROOT / "release-input-0414.json"
    check(pin_file.is_file(), "Approve the exact assembled 0.4.14 release asset pins first")
    expected = json.loads(pin_file.read_bytes())
    required = {INSTALLER, MANIFEST, CUDA_RUNTIME} | REDISTRIBUTION
    check(required == expected.keys(), "Missing Windows installer, manifest, or required notices")
    for name, row in expected.items():
        check(
            isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.\-_]+", name)
            and type(row["size"]) is int and row["size"] > 0
            and re.fullmatch("[a-f0-9]{64}", row["sha256"]),
            "Malformed pin: " + name,
        )

    output = Path(os.environ["RUNNER_TEMP"]) / "installer-0414"
    output.mkdir()
    releases = api(BASE + "?per_page=50")
    matching = [row for row in releases if row["tag_name"] == f"v{VERSION}"]
    check(len(matching) == 1 and matching[0]["draft"] and not matching[0]["prerelease"]
          and matching[0]["target_commitish"] == os.environ["GITHUB_SHA"],
          "The approved existing stable draft must still target the exact frozen product")
    rows = {row["name"]: row for row in matching[0]["assets"]}
    check(set(rows) == set(expected), "Draft asset set differs from approved pins")
    for name, pin in expected.items():
        checked(rows[name], name, pin)
    # All six draft entries are pinned above. This already-verified repeat gates only Windows native upgrade.
    for name in (INSTALLER, MANIFEST):
        download(rows[name], output / name, expected[name])

    manifest = json.loads((output / MANIFEST).read_bytes())
    check((manifest["version"], manifest["size"], manifest["sha256"])
          == (VERSION, expected[INSTALLER]["size"], expected[INSTALLER]["sha256"]),
          "Update manifest does not describe the tested installer")
    check(manifest["download_url"] == f"https://github.com/{REPO}/releases/download/v{VERSION}/{INSTALLER}",
          "Wrong Windows update URL")

    prior_pin = json.loads((ROOT / "release-input-0413.json").read_bytes())[PRIOR_INSTALLER]
    prior = api(BASE + f"/tags/v{PRIOR_VERSION}")
    row = [asset for asset in prior["assets"] if asset["name"] == PRIOR_INSTALLER]
    check(len(row) == 1 and not prior["draft"] and not prior["prerelease"]
          and prior["target_commitish"] == "43d8e0b8e601b1e057616fe60c01473a0524487b",
          "Public 0.4.13 installer must remain available for upgrade QA")
    download(row[0], output / PRIOR_INSTALLER, prior_pin)
    print("Verified the exact staged Windows package, CUDA asset, manifest and prior public installer.", flush=True)


if __name__ == "__main__":
    main()
