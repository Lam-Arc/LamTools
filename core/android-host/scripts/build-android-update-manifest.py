#!/usr/bin/env python3
"""Stage a mobile-only manifest from two APKs. No signing, network, or publishing."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile

PACKAGE = "com.lamtools.sunday.core"
SITE = "https://ainarit.com"
RELEASES = "https://github.com/Lam-Arc/LamTools/releases"
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){1,3}(?:[-+][0-9A-Za-z.-]+)?")
MAX_BYTES = 1024**3


def inspect_apk(apk, aapt2, apksigner):
    if not apk.is_file() or not 0 < apk.stat().st_size <= MAX_BYTES:
        raise ValueError("APK size is outside the update contract.")
    cmd = [str(aapt2), "dump", "badging", str(apk)]
    badging = subprocess.check_output(cmd, encoding="utf-8", errors="replace")
    hint = re.search(r"^package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'", badging, re.M)
    minimum = re.search(r"^(?:minSdkVersion|sdkVersion):'([0-9]+)'", badging, re.M)
    if not hint or not minimum or re.search(r"^application-debuggable\b", badging, re.M):
        raise ValueError("Expected a non-debuggable release APK with a minimum SDK.")
    package, code, name = hint.groups()
    code = int(code)
    min_sdk = int(minimum[1])
    if package != PACKAGE or not 0 < code <= 2_100_000_000 or not VERSION.fullmatch(name) or len(name) > 50:
        raise ValueError("Unexpected Android release identity.")
    with ZipFile(apk) as archive:
        abis = sorted({name.split("/")[1] for name in archive.namelist()
                      if name.startswith("lib/") and name.endswith(".so")})
    if not abis or not set(abis) <= {"arm64-v8a", "armeabi-v7a", "x86", "x86_64"}:
        raise ValueError("Unexpected APK architecture.")
    if sys.platform == "win32" and apksigner.suffix.lower() == ".bat":
        # The SDK wrapper is an existing, explicitly selected tool. No user text goes to the shell.
        if any(re.search(r'[%!&|^<>\n\r"]', str(p)) for p in (apk, apksigner)):
            raise ValueError("Unsupported characters in SDK/APK path.")
    signing = subprocess.check_output(
        [str(apksigner), "verify", "--verbose", "--print-certs", str(apk)], encoding="utf-8", errors="replace")
    signers = set(re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([a-fA-F0-9]{64})$", signing, re.M))
    if not signers or not re.search(r"^Verified using v(?:2|3|3\.1) scheme[^\n]*: true$", signing, re.M):
        raise ValueError("APK lacks a verified modern Android signature.")
    return dict(package_name=package, version=name, version_code=code, min_sdk=min_sdk, abis=abis), signers


def manifest(candidate, old, aapt2, apksigner, *, notes="", apk_origin="github"):
    target, target_signers = inspect_apk(candidate, aapt2, apksigner)
    before, old_signers = inspect_apk(old, aapt2, apksigner)
    if target_signers != old_signers:
        raise ValueError("The APK signer does not match the previous official release.")
    if target["version_code"] <= before["version_code"]:
        raise ValueError("New Android versionCode must be strictly greater than the previous release.")
    if not (26 <= target["min_sdk"] <= 100):
        raise ValueError("Unsupported Android release minimum SDK.")
    tag = f'android-v{target["version"]}-{target["version_code"]}'
    apk_url = (f"{RELEASES}/download/{tag}/Sunday-mobile-arm64.apk" if apk_origin == "github"
               else f'{SITE}/downloads/SundayM-android-{target["version_code"]}.apk')
    with candidate.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"schema": 1, "platform": "android", **target, "size": candidate.stat().st_size,
            "sha256": digest, "download_url": apk_url, "release_notes": notes[:800],
            "release_url": f"{RELEASES}/tag/{tag}"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apk", type=Path, required=True, help="new signed non-debuggable release APK")
    parser.add_argument("--previous", type=Path, required=True, help="actual previous official signed APK")
    parser.add_argument("--aapt2", type=Path, required=True)
    parser.add_argument("--apksigner", type=Path, required=True)
    parser.add_argument("--staging-dir", type=Path, required=True, help="new, empty staging directory")
    parser.add_argument("--release-notes", default="")
    parser.add_argument("--apk-origin", choices=("github", "website"), default="github")
    args = parser.parse_args()
    if args.staging_dir.exists() and any(args.staging_dir.iterdir()):
        raise ValueError("Refusing to change an existing nonempty staging directory.")
    result = manifest(args.apk.resolve(strict=True), args.previous.resolve(strict=True),
                      args.aapt2.resolve(strict=True), args.apksigner.resolve(strict=True),
                      notes=args.release_notes, apk_origin=args.apk_origin)
    args.staging_dir.mkdir(parents=True, exist_ok=True)
    basename = "Sunday-mobile-arm64.apk" if args.apk_origin == "github" else f'SundayM-android-{result["version_code"]}.apk'
    staged = args.staging_dir / basename
    with args.apk.open("rb") as source, staged.open("xb") as output:
        shutil.copyfileobj(source, output, 1024 * 1024)
    with staged.open("rb") as source:
        if staged.stat().st_size != result["size"] or hashlib.file_digest(source, "sha256").hexdigest() != result["sha256"]:
            raise ValueError("The APK changed during staging; no manifest written.")
    with (args.staging_dir / "mobile-update.json").open("x", encoding="utf-8", newline="\n") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(f'Android update staged: versionCode {result["version_code"]}, {result["size"]} bytes, SHA-256 {result["sha256"]}')


if __name__ == "__main__":
    main()
