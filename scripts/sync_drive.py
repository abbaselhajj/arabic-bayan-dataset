#!/usr/bin/env python3
"""Deterministic one-way sync: GitHub (git ls-files) -> Google Drive mirror.

Keeps GitHub as the single source of truth:
- Enumerates ONLY Git-tracked files via `git ls-files`.
- Mirrors exact directory hierarchy and filenames under the root Drive folder
  `arabic-bayan-dataset` (or `--folder-id`).
- Uploads/updates text files (`.py`, `.md`, `.json`, `.jsonl`, `.toml`, `.txt`,
  `.gitignore`, etc.) with `--mime-type text/plain`.
- Updates existing Drive files in-place via `gdrive mutate update` (never creates
  duplicates).
- Moves stale Drive files/folders removed from `git ls-files` to trash via
  `gdrive mutate trash` (never calls `empty-trash`).
- Ensures `_inbox_from_task/` exists at the Drive root and protects both
  `_inbox_from_task/` and `_collaboration/` (and all descendants) from
  cleanup/trashing.
- Generates and uploads/updates `SYNC_STATUS.txt` at the Drive root.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Set, Tuple

FOLDER_MIME = "application/vnd.google-apps.folder"
ROOT_FOLDER_NAME = "arabic-bayan-dataset"
INBOX_FOLDER_NAME = "_inbox_from_task"
COLLABORATION_FOLDER_NAME = "_collaboration"
PROTECTED_TOP_LEVEL_DIRS: Tuple[str, ...] = (
    INBOX_FOLDER_NAME,
    COLLABORATION_FOLDER_NAME,
)
SYNC_STATUS_FILENAME = "SYNC_STATUS.txt"
CACHE_FILENAME = ".drive_sync_cache.json"

TEXT_EXTENSIONS: Set[str] = {
    ".py",
    ".md",
    ".json",
    ".jsonl",
    ".toml",
    ".txt",
    ".gitignore",
    ".yaml",
    ".yml",
    ".csv",
    ".sh",
}
TEXT_EXACT_NAMES: Set[str] = {".gitignore", ".gitattributes", "LICENSE", "README"}

ID_RE = re.compile(r"\(ID:\s*([A-Za-z0-9_-]+)\)")


def run_cmd(cmd: List[str], cwd: Optional[Path] = None, check: bool = True) -> str:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"stdout: {proc.stdout.strip()}\n"
            f"stderr: {proc.stderr.strip()}"
        )
    return proc.stdout.strip()


def get_repo_root() -> Path:
    out = run_cmd(["git", "rev-parse", "--show-toplevel"])
    return Path(out)


def get_git_tracked_files(repo_root: Path) -> List[str]:
    out = run_cmd(["git", "ls-files", "-z"], cwd=repo_root)
    files = [f for f in out.split("\x00") if f]
    # Keep deterministic sorted order and ensure file exists on disk
    return sorted(f for f in files if (repo_root / f).is_file())


def get_git_metadata(repo_root: Path) -> Dict[str, str]:
    remote_url = run_cmd(["git", "remote", "get-url", "origin"], cwd=repo_root, check=False)
    repo_name = ROOT_FOLDER_NAME
    if remote_url:
        m = re.search(r"[:/]([^/]+/[^/]+?)(?:\.git)?$", remote_url)
        if m:
            repo_name = m.group(1)

    branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_root)
    commit_sha = run_cmd(["git", "rev-parse", "HEAD"], cwd=repo_root)
    commit_msg = run_cmd(["git", "log", "-1", "--pretty=%B"], cwd=repo_root).strip()
    return {
        "repo_name": repo_name,
        "remote_url": remote_url,
        "branch": branch,
        "commit_sha": commit_sha,
        "commit_msg": commit_msg,
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def expected_mime_type(rel_path: str) -> Optional[str]:
    p = PurePosixPath(rel_path)
    if p.name in TEXT_EXACT_NAMES or p.suffix.lower() in TEXT_EXTENSIONS:
        return "text/plain"
    return None


def gdrive_ls(folder_id: Optional[str] = None) -> List[dict]:
    cmd = ["gdrive", "readonly", "ls"]
    if folder_id is not None:
        cmd.append(folder_id)
    cmd.append("--json")
    out = run_cmd(cmd)
    if not out:
        return []
    return json.loads(out)


def gdrive_url(file_id: str) -> str:
    return run_cmd(["gdrive", "readonly", "url", file_id])


def _extract_id(output: str) -> Optional[str]:
    if not output:
        return None
    try:
        data = json.loads(output)
        if isinstance(data, dict) and "id" in data:
            return str(data["id"])
    except json.JSONDecodeError:
        pass
    m = ID_RE.search(output)
    if m:
        return m.group(1)
    return None


def gdrive_mkdir(name: str, parent_id: Optional[str] = None) -> str:
    cmd = ["gdrive", "mutate", "mkdir", name]
    if parent_id is not None:
        cmd.extend(["--parent", parent_id])
    out = run_cmd(cmd)
    fid = _extract_id(out)
    if fid:
        return fid
    # Fallback lookup
    for item in gdrive_ls(parent_id):
        if item.get("name") == name and item.get("mimeType") == FOLDER_MIME:
            return item["id"]
    raise RuntimeError(f"Created folder '{name}' but could not determine its Drive ID: {out}")


def gdrive_upload(local_path: Path, parent_id: str, mime_type: Optional[str]) -> str:
    cmd = ["gdrive", "mutate", "upload", str(local_path), "--parent", parent_id]
    if mime_type:
        cmd.extend(["--mime-type", mime_type])
    out = run_cmd(cmd)
    fid = _extract_id(out)
    if fid:
        return fid
    for item in gdrive_ls(parent_id):
        if item.get("name") == local_path.name and item.get("mimeType") != FOLDER_MIME:
            return item["id"]
    raise RuntimeError(f"Uploaded '{local_path}' but could not determine its Drive ID: {out}")


def gdrive_update(file_id: str, local_path: Path, mime_type: Optional[str]) -> None:
    cmd = ["gdrive", "mutate", "update", file_id, str(local_path)]
    if mime_type:
        cmd.extend(["--mime-type", mime_type])
    run_cmd(cmd)


def gdrive_trash(file_id: str) -> None:
    run_cmd(["gdrive", "mutate", "trash", file_id])


def resolve_or_create_root_folder(folder_id: Optional[str]) -> str:
    if folder_id:
        return folder_id
    matches = [
        item
        for item in gdrive_ls(None)
        if item.get("name") == ROOT_FOLDER_NAME and item.get("mimeType") == FOLDER_MIME
    ]
    if matches:
        return matches[0]["id"]
    return gdrive_mkdir(ROOT_FOLDER_NAME)


def is_protected_drive_path(
    rel_path: str, protected_top_level: Optional[Set[str]] = None
) -> bool:
    """Return True if `rel_path` is a protected top-level collaboration folder or descendant."""
    protected = (
        protected_top_level
        if protected_top_level is not None
        else set(PROTECTED_TOP_LEVEL_DIRS)
    )
    if not protected:
        return False
    candidate = rel_path
    if candidate.startswith("__DUP_DIR__/"):
        candidate = candidate[len("__DUP_DIR__/") :]
    candidate = candidate.strip("/")
    if not candidate:
        return False
    parts = PurePosixPath(candidate).parts
    return bool(parts) and parts[0] in protected


def walk_drive_tree(
    folder_id: str,
    prefix: str = "",
    exclude_top_level: Optional[Set[str]] = None,
) -> Tuple[Dict[str, str], Dict[str, List[dict]]]:
    """Return (folder_map: rel_dir -> id, file_map: rel_path -> list[item_dict])."""
    folders: Dict[str, str] = {"": folder_id}
    files: Dict[str, List[dict]] = {}

    for item in gdrive_ls(folder_id):
        name = item["name"]
        rel = f"{prefix}/{name}" if prefix else name
        if exclude_top_level and is_protected_drive_path(rel, exclude_top_level):
            continue
        if item.get("mimeType") == FOLDER_MIME:
            if rel not in folders:
                folders[rel] = item["id"]
                sub_folders, sub_files = walk_drive_tree(
                    item["id"], prefix=rel, exclude_top_level=exclude_top_level
                )
                folders.update(sub_folders)
                files.update(sub_files)
            else:
                # Duplicate folder name at same path: keep first, mark extra via files? No, trash extra folder.
                files.setdefault(f"__DUP_DIR__/{rel}/{item['id']}", []).append(item)
        else:
            files.setdefault(rel, []).append(item)

    return folders, files


def load_cache(cache_path: Path) -> dict:
    if cache_path.is_file():
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_cache(cache_path: Path, data: dict) -> None:
    cache_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def sync_repo_to_drive(
    folder_id: Optional[str] = None,
    dry_run: bool = False,
    force: bool = False,
) -> dict:
    repo_root = get_repo_root()
    protected_dirs = set(PROTECTED_TOP_LEVEL_DIRS)
    tracked_files = [
        f
        for f in get_git_tracked_files(repo_root)
        if not is_protected_drive_path(f, protected_dirs)
    ]
    git_meta = get_git_metadata(repo_root)

    root_id = resolve_or_create_root_folder(folder_id)
    root_url = gdrive_url(root_id)

    cache_path = repo_root / CACHE_FILENAME
    cache = load_cache(cache_path)
    if cache.get("root_folder_id") != root_id:
        cached_files: Dict[str, dict] = {}
    else:
        cached_files = dict(cache.get("files", {}))

    # Inspect current Drive tree, excluding protected collaboration directories
    drive_folders, drive_files = walk_drive_tree(
        root_id, exclude_top_level=protected_dirs
    )

    # Ensure _inbox_from_task/ exists at root
    top_items = gdrive_ls(root_id)
    has_inbox = any(
        it.get("name") == INBOX_FOLDER_NAME and it.get("mimeType") == FOLDER_MIME
        for it in top_items
    )
    if not has_inbox and not dry_run:
        gdrive_mkdir(INBOX_FOLDER_NAME, parent_id=root_id)

    # Required directories from git ls-files
    required_dirs: Set[str] = {""}
    for rel in tracked_files:
        p = PurePosixPath(rel)
        for parent in p.parents:
            ps = "" if str(parent) == "." else str(parent)
            required_dirs.add(ps)

    # Create missing folders in top-down depth order
    for rel_dir in sorted(required_dirs, key=lambda d: (d.count("/"), d)):
        if not rel_dir or rel_dir in drive_folders:
            continue
        parent_posix = str(PurePosixPath(rel_dir).parent)
        parent_key = "" if parent_posix == "." else parent_posix
        parent_id = drive_folders[parent_key]
        dir_name = PurePosixPath(rel_dir).name
        if dry_run:
            print(f"[DRY-RUN] mkdir {rel_dir}/ (parent={parent_id})")
            drive_folders[rel_dir] = f"dry_{rel_dir}"
        else:
            new_id = gdrive_mkdir(dir_name, parent_id=parent_id)
            drive_folders[rel_dir] = new_id
            print(f"Created folder: {rel_dir}/ ({new_id})")

    uploaded_count = 0
    updated_count = 0
    unchanged_count = 0
    trashed_count = 0

    new_cache_files: Dict[str, dict] = {}

    for rel in tracked_files:
        local_path = repo_root / rel
        local_hash = sha256_file(local_path)
        mime_type = expected_mime_type(rel)
        parent_posix = str(PurePosixPath(rel).parent)
        parent_key = "" if parent_posix == "." else parent_posix
        parent_id = drive_folders[parent_key]

        existing_items = drive_files.get(rel, [])
        if existing_items:
            primary = existing_items[0]
            file_id = primary["id"]
            # Trash any accidental duplicate files at same path (never inside protected collaboration dirs)
            if not is_protected_drive_path(rel, protected_dirs):
                for dup in existing_items[1:]:
                    if dry_run:
                        print(f"[DRY-RUN] trash duplicate {rel} ({dup['id']})")
                    else:
                        gdrive_trash(dup["id"])
                        trashed_count += 1

            c_entry = cached_files.get(rel, {})
            if (
                not force
                and c_entry.get("file_id") == file_id
                and c_entry.get("sha256") == local_hash
                and c_entry.get("mime_type") == mime_type
            ):
                unchanged_count += 1
            else:
                if dry_run:
                    print(f"[DRY-RUN] update {rel} ({file_id})")
                else:
                    gdrive_update(file_id, local_path, mime_type=mime_type)
                    updated_count += 1
                    print(f"Updated: {rel} ({file_id})")

            new_cache_files[rel] = {
                "file_id": file_id,
                "sha256": local_hash,
                "mime_type": mime_type,
            }
        else:
            if dry_run:
                print(f"[DRY-RUN] upload {rel} (parent={parent_id})")
                file_id = f"dry_{rel}"
            else:
                file_id = gdrive_upload(local_path, parent_id=parent_id, mime_type=mime_type)
                uploaded_count += 1
                print(f"Uploaded: {rel} ({file_id})")
            new_cache_files[rel] = {
                "file_id": file_id,
                "sha256": local_hash,
                "mime_type": mime_type,
            }

    # Trash stale Drive files removed from git ls-files (excluding SYNC_STATUS.txt and protected collaboration dirs)
    tracked_set = set(tracked_files)
    for rel, items in sorted(drive_files.items()):
        if rel == SYNC_STATUS_FILENAME or is_protected_drive_path(rel, protected_dirs):
            continue
        if rel.startswith("__DUP_DIR__/") or rel not in tracked_set:
            for item in items:
                if dry_run:
                    print(f"[DRY-RUN] trash stale file {rel} ({item['id']})")
                else:
                    gdrive_trash(item["id"])
                    trashed_count += 1
                    print(f"Trashed stale: {rel} ({item['id']})")

    # Trash stale Drive folders that are no longer needed (deepest first, never protected collaboration dirs)
    stale_dirs = [
        d
        for d in drive_folders.keys()
        if d and d not in required_dirs and not is_protected_drive_path(d, protected_dirs)
    ]
    for rel_dir in sorted(stale_dirs, key=lambda d: (-d.count("/"), d)):
        dir_id = drive_folders[rel_dir]
        # Only trash top-most stale folder if its parent is still kept, or trash deepest-first safely
        if dry_run:
            print(f"[DRY-RUN] trash stale folder {rel_dir}/ ({dir_id})")
        else:
            gdrive_trash(dir_id)
            trashed_count += 1
            print(f"Trashed stale folder: {rel_dir}/ ({dir_id})")

    # Generate and upload/update SYNC_STATUS.txt at Drive root
    utc_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    protected_label = ", ".join(f"{d}/" for d in PROTECTED_TOP_LEVEL_DIRS)
    status_lines = [
        "=== arabic-bayan-dataset Google Drive Mirror Status ===",
        f"Repository     : {git_meta['repo_name']}",
        f"Active Branch  : {git_meta['branch']}",
        f"Commit SHA     : {git_meta['commit_sha']}",
        f"Commit Message : {git_meta['commit_msg']}",
        f"Synced At (UTC): {utc_now}",
        f"Drive Folder ID: {root_id}",
        f"Drive URL      : {root_url}",
        f"Protected Dirs : {protected_label} (excluded from sync cleanup)",
        f"Tracked Files  : {len(tracked_files)}",
        "",
        "--- Synced Files (git ls-files) ---",
        *tracked_files,
        "",
    ]
    status_content = "\n".join(status_lines)

    status_items = drive_files.get(SYNC_STATUS_FILENAME, [])
    if not dry_run:
        with tempfile.TemporaryDirectory() as tmpdir:
            status_path = Path(tmpdir) / SYNC_STATUS_FILENAME
            status_path.write_text(status_content, encoding="utf-8")
            if status_items:
                status_id = status_items[0]["id"]
                for dup in status_items[1:]:
                    gdrive_trash(dup["id"])
                    trashed_count += 1
                gdrive_update(status_id, status_path, mime_type="text/plain")
            else:
                status_id = gdrive_upload(status_path, parent_id=root_id, mime_type="text/plain")

        save_cache(
            cache_path,
            {
                "root_folder_id": root_id,
                "root_url": root_url,
                "commit_sha": git_meta["commit_sha"],
                "synced_at_utc": utc_now,
                "files": new_cache_files,
            },
        )
    else:
        print(f"[DRY-RUN] write {SYNC_STATUS_FILENAME}")

    summary = {
        "root_folder_id": root_id,
        "root_url": root_url,
        "commit_sha": git_meta["commit_sha"],
        "branch": git_meta["branch"],
        "tracked_count": len(tracked_files),
        "uploaded": uploaded_count,
        "updated": updated_count,
        "unchanged": unchanged_count,
        "trashed": trashed_count,
        "sync_status": status_content,
    }
    return summary


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="One-way deterministic sync from Git (git ls-files) to Google Drive."
    )
    parser.add_argument(
        "--folder-id",
        default=None,
        help="Target Google Drive root folder ID (auto-resolves 'arabic-bayan-dataset' if omitted).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned Drive operations without mutating Drive.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-upload/update all tracked files even if SHA-256 matches local cache.",
    )
    args = parser.parse_args(argv)

    summary = sync_repo_to_drive(
        folder_id=args.folder_id,
        dry_run=args.dry_run,
        force=args.force,
    )
    print(
        f"\nSync complete: uploaded={summary['uploaded']}, updated={summary['updated']}, "
        f"unchanged={summary['unchanged']}, trashed={summary['trashed']}\n"
        f"Drive URL: {summary['root_url']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
