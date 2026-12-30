#!/usr/bin/env python3
"""
Package the GPLv3 §6 / GPLv2 §3 Complete Corresponding Source (CCS) archive
for a plyfs-plugins-gpl Full-GPL release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parent.parent


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def git_archive_to_dir(repo_dir: Path, ref: str, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        ["git", "archive", "--format=tar", ref],
        cwd=str(repo_dir),
        stdout=subprocess.PIPE,
    )
    assert proc.stdout is not None
    with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
        tf.extractall(path=dest_dir)
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"git archive failed in {repo_dir} @ {ref} (rc={rc})")


def fetch_and_archive_upstream(url: str, commit: str, dest_dir: Path, existing_dir: Path | None = None) -> None:
    if existing_dir is not None and (existing_dir / ".git").exists():
        cur = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(existing_dir), text=True).strip()
        if cur == commit:
            git_archive_to_dir(existing_dir, commit, dest_dir)
            return
    with tempfile.TemporaryDirectory(prefix="plyfs-ccs-clone-") as tmp:
        clone_dir = Path(tmp) / "repo"
        subprocess.run(["git", "init", "-q", str(clone_dir)], check=True)
        subprocess.run(["git", "remote", "add", "origin", url], cwd=str(clone_dir), check=True)
        subprocess.run(["git", "fetch", "--depth=1", "origin", commit], cwd=str(clone_dir), check=True)
        git_archive_to_dir(clone_dir, commit, dest_dir)


def main() -> int:
    ap = argparse.ArgumentParser(description="Build GPL Complete Corresponding Source archive.")
    ap.add_argument("--version", required=True, help="Release version string (e.g. 0.7.0)")
    ap.add_argument("--out-dir", required=True, help="Output directory for .tar.gz and .sha256")
    ap.add_argument("--dwarfs-dir", default="", help="Optional existing upstream mhx/dwarfs checkout")
    ap.add_argument("--skip-upstream-fetch", action="store_true", help="Dry-run / local validation without network clones")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    reader_cfg = json.loads((ROOT / "src" / "dwarfs" / "prebuilt-reader.json").read_text(encoding="utf-8"))
    dwarfs_repo = reader_cfg.get("upstream_repo", "mhx/dwarfs")
    dwarfs_url = f"https://github.com/{dwarfs_repo}.git"
    dwarfs_commit = reader_cfg["upstream_commit"]

    sys.path.insert(0, str(ROOT / "scripts"))
    import fetch_third_party_full as ftpf

    plugins_commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT), text=True).strip()

    archive_stem = f"plyfs-full-gpl-{args.version}-corresponding-source"
    archive_path = out_dir / f"{archive_stem}.tar.gz"

    manifest = {
        "schema": "plyfs-ccs-v1",
        "version": args.version,
        "license_obligations": [
            "GPL-3.0-or-later",
            "GPL-3.0-only WITH WinFsp-FLOSS-exception",
            "GPL-2.0-or-later",
            "LGPL-3.0-or-later",
        ],
        "components": [
            {
                "name": "plyfs-plugins-gpl",
                "repo": "https://github.com/ply-labs/plyfs-plugins-gpl.git",
                "commit": plugins_commit,
                "path": "plyfs-plugins-gpl",
            },
            {
                "name": "ntfs-3g",
                "repo": ftpf.NTFS3G_SPEC["url"],
                "commit": ftpf.NTFS3G_SPEC["commit"],
                "patch": "plyfs-plugins-gpl/third_party/patches/ntfs-3g-mingw-gcc.patch",
                "path": "upstream/ntfs-3g",
            },
            {
                "name": "e2fsprogs",
                "repo": ftpf.E2FSPROGS_SPEC["url"],
                "commit": ftpf.E2FSPROGS_SPEC["commit"],
                "path": "upstream/e2fsprogs",
            },
            {
                "name": "dwarfs",
                "repo": dwarfs_url,
                "commit": dwarfs_commit,
                "path": "upstream/dwarfs",
            },
        ],
    }

    with tempfile.TemporaryDirectory(prefix="plyfs-ccs-stage-") as stage_tmp:
        stage_root = Path(stage_tmp) / archive_stem
        stage_root.mkdir(parents=True, exist_ok=True)

        print(f"[ccs] archiving plyfs-plugins-gpl @ {plugins_commit[:12]}")
        git_archive_to_dir(ROOT, "HEAD", stage_root / "plyfs-plugins-gpl")

        if not args.skip_upstream_fetch:
            print(f"[ccs] archiving ntfs-3g @ {ftpf.NTFS3G_SPEC['commit'][:12]}")
            fetch_and_archive_upstream(
                ftpf.NTFS3G_SPEC["url"],
                ftpf.NTFS3G_SPEC["commit"],
                stage_root / "upstream" / "ntfs-3g",
                existing_dir=ftpf.NTFS3G_SPEC["dir"],
            )
            print(f"[ccs] archiving e2fsprogs @ {ftpf.E2FSPROGS_SPEC['commit'][:12]}")
            fetch_and_archive_upstream(
                ftpf.E2FSPROGS_SPEC["url"],
                ftpf.E2FSPROGS_SPEC["commit"],
                stage_root / "upstream" / "e2fsprogs",
                existing_dir=ftpf.E2FSPROGS_SPEC["dir"],
            )
            print(f"[ccs] archiving dwarfs @ {dwarfs_commit[:12]}")
            dwarfs_existing = Path(args.dwarfs_dir) if args.dwarfs_dir else None
            fetch_and_archive_upstream(
                dwarfs_url,
                dwarfs_commit,
                stage_root / "upstream" / "dwarfs",
                existing_dir=dwarfs_existing,
            )
        else:
            manifest["note"] = "dry-run (--skip-upstream-fetch)"

        (stage_root / "CORRESPONDING_SOURCE_MANIFEST.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

        print(f"[ccs] writing {archive_path} ...")
        with tarfile.open(archive_path, "w:gz") as tf:
            tf.add(stage_root, arcname=archive_stem)

    digest = sha256_file(archive_path)
    sha_path = out_dir / f"{archive_path.name}.sha256"
    sha_path.write_text(f"{digest} *{archive_path.name}\n", encoding="utf-8")
    print(f"[ccs] OK: {archive_path.name} ({archive_path.stat().st_size} bytes) sha256={digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
