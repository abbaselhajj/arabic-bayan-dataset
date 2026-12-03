"""Targeted regression tests for Google Drive collaboration sync safety (`scripts/sync_drive.py`).

Uses pure local in-memory Drive mocks and monkeypatching — never invokes live `gdrive` CLI.
"""

from pathlib import Path
import sys
from typing import Dict, List, Optional

import pytest

from tests.conftest import REPO_ROOT

SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sync_drive  # noqa: E402


class MockDriveBackend:
    """Deterministic in-memory simulation of Google Drive folder/file hierarchy."""

    def __init__(self, root_id: str = "drive_root_001"):
        self.root_id = root_id
        self._next_seq = 100
        # parent_id -> list of Drive item dicts {"id", "name", "mimeType"}
        self.children: Dict[str, List[dict]] = {root_id: []}
        self.ls_calls: List[Optional[str]] = []
        self.trashed_ids: List[str] = []
        self.uploaded: List[tuple] = []
        self.updated: List[tuple] = []
        self.mkdir_calls: List[tuple] = []

    def add_folder(self, parent_id: str, name: str, folder_id: Optional[str] = None) -> str:
        fid = folder_id or self._alloc_id("dir")
        self.children.setdefault(parent_id, []).append(
            {"id": fid, "name": name, "mimeType": sync_drive.FOLDER_MIME}
        )
        self.children.setdefault(fid, [])
        return fid

    def add_file(self, parent_id: str, name: str, file_id: Optional[str] = None) -> str:
        fid = file_id or self._alloc_id("file")
        self.children.setdefault(parent_id, []).append(
            {"id": fid, "name": name, "mimeType": "text/plain"}
        )
        return fid

    def _alloc_id(self, prefix: str) -> str:
        self._next_seq += 1
        return f"{prefix}_{self._next_seq}"

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake_run_cmd(cmd, cwd=None, check=True):
            raise AssertionError(f"Unexpected subprocess command in unit test: {cmd}")

        def fake_ls(folder_id: Optional[str] = None) -> List[dict]:
            self.ls_calls.append(folder_id)
            if folder_id is None:
                return [
                    {
                        "id": self.root_id,
                        "name": sync_drive.ROOT_FOLDER_NAME,
                        "mimeType": sync_drive.FOLDER_MIME,
                    }
                ]
            return list(self.children.get(folder_id, []))

        def fake_url(file_id: str) -> str:
            return f"https://drive.google.com/drive/folders/{file_id}"

        def fake_mkdir(name: str, parent_id: Optional[str] = None) -> str:
            pid = parent_id or self.root_id
            fid = self.add_folder(pid, name)
            self.mkdir_calls.append((name, pid, fid))
            return fid

        def fake_upload(local_path: Path, parent_id: str, mime_type: Optional[str]) -> str:
            fid = self.add_file(parent_id, local_path.name)
            self.uploaded.append((local_path.name, parent_id, mime_type, fid))
            return fid

        def fake_update(file_id: str, local_path: Path, mime_type: Optional[str]) -> None:
            self.updated.append((file_id, local_path.name, mime_type))

        def fake_trash(file_id: str) -> None:
            self.trashed_ids.append(file_id)

        monkeypatch.setattr(sync_drive, "run_cmd", fake_run_cmd)
        monkeypatch.setattr(sync_drive, "gdrive_ls", fake_ls)
        monkeypatch.setattr(sync_drive, "gdrive_url", fake_url)
        monkeypatch.setattr(sync_drive, "gdrive_mkdir", fake_mkdir)
        monkeypatch.setattr(sync_drive, "gdrive_upload", fake_upload)
        monkeypatch.setattr(sync_drive, "gdrive_update", fake_update)
        monkeypatch.setattr(sync_drive, "gdrive_trash", fake_trash)


def test_is_protected_drive_path_exact_segments_and_descendants():
    assert sync_drive.PROTECTED_TOP_LEVEL_DIRS == (
        "_inbox_from_task",
        "_collaboration",
    )

    for protected_rel in (
        "_inbox_from_task",
        "_inbox_from_task/",
        "_inbox_from_task/BAYAN-003_TECHNICAL_INTEGRITY.md",
        "_inbox_from_task/batch04/sub/verdicts.md",
        "_collaboration",
        "_collaboration/",
        "_collaboration/BAYAN-001_PROJECT_STATE.md",
        "_collaboration/threads/2026-12/notes.md",
        "__DUP_DIR__/_collaboration/dup_999",
        "__DUP_DIR__/_inbox_from_task/nested/dup_888",
    ):
        assert sync_drive.is_protected_drive_path(protected_rel) is True, protected_rel

    for non_protected_rel in (
        "",
        "/",
        "README.md",
        "SYNC_STATUS.txt",
        "_collaboration_archive/old.md",
        "_inbox_from_task_backup/file.jsonl",
        "data/_collaboration/passages.jsonl",
        "docs/_inbox_from_task/notes.md",
    ):
        assert sync_drive.is_protected_drive_path(non_protected_rel) is False, non_protected_rel


def test_walk_drive_tree_skips_both_collaboration_dirs_and_descendants(monkeypatch):
    drive = MockDriveBackend()
    drive.install(monkeypatch)

    collab_id = drive.add_folder(drive.root_id, "_collaboration", "id_collab")
    collab_sub_id = drive.add_folder(collab_id, "reviews", "id_collab_reviews")
    drive.add_file(collab_id, "BAYAN-001_PROJECT_STATE.md", "id_bayan001")
    drive.add_file(collab_sub_id, "thread.md", "id_collab_thread")

    inbox_id = drive.add_folder(drive.root_id, "_inbox_from_task", "id_inbox")
    inbox_sub_id = drive.add_folder(inbox_id, "batch04", "id_inbox_b04")
    drive.add_file(inbox_id, "BAYAN-003_TECHNICAL_INTEGRITY.md", "id_bayan003")
    drive.add_file(inbox_sub_id, "gold_batch04_passages.jsonl", "id_b04_psg")

    data_id = drive.add_folder(drive.root_id, "data", "id_data")
    drive.add_file(data_id, "passages.jsonl", "id_data_psg")

    folders, files = sync_drive.walk_drive_tree(
        drive.root_id, exclude_top_level=set(sync_drive.PROTECTED_TOP_LEVEL_DIRS)
    )

    assert set(folders.keys()) == {"", "data"}
    assert set(files.keys()) == {"data/passages.jsonl"}
    # Neither protected folder nor its nested subfolders were listed via gdrive_ls
    assert collab_id not in drive.ls_calls
    assert collab_sub_id not in drive.ls_calls
    assert inbox_id not in drive.ls_calls
    assert inbox_sub_id not in drive.ls_calls


def test_sync_repo_to_drive_protects_collaboration_and_inbox_while_trashing_stale(
    tmp_path, monkeypatch
):
    (tmp_path / "README.md").write_text("# Bayan\n", encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "passages.jsonl").write_text("{}\n", encoding="utf-8")

    monkeypatch.setattr(sync_drive, "get_repo_root", lambda: tmp_path)
    monkeypatch.setattr(
        sync_drive,
        "get_git_tracked_files",
        lambda root: ["README.md", "data/passages.jsonl"],
    )
    monkeypatch.setattr(
        sync_drive,
        "get_git_metadata",
        lambda root: {
            "repo_name": "abbaselhajj/arabic-bayan-dataset",
            "remote_url": "https://github.com/abbaselhajj/arabic-bayan-dataset.git",
            "branch": "recovery/bayan-003-sync-safety",
            "commit_sha": "1ad0863368a33b8f5f08815d67ef7fcea7157631",
            "commit_msg": "test sync safety",
        },
    )

    drive = MockDriveBackend()
    drive.install(monkeypatch)

    # Protected collaboration hierarchies
    collab_id = drive.add_folder(drive.root_id, "_collaboration", "id_collab")
    collab_nested_id = drive.add_folder(collab_id, "audits", "id_collab_audits")
    b001_id = drive.add_file(collab_id, "BAYAN-001_PROJECT_STATE.md", "id_bayan001")
    b001_note_id = drive.add_file(collab_nested_id, "deep_note.md", "id_collab_deep")

    inbox_id = drive.add_folder(drive.root_id, "_inbox_from_task", "id_inbox")
    inbox_nested_id = drive.add_folder(inbox_id, "drafts", "id_inbox_drafts")
    b003_id = drive.add_file(inbox_id, "BAYAN-003_TECHNICAL_INTEGRITY.md", "id_bayan003")
    b04_id = drive.add_file(inbox_nested_id, "gold_batch04_passages.jsonl", "id_b04")

    # Tracked items & SYNC_STATUS
    drive.add_file(drive.root_id, "README.md", "id_readme")
    data_id = drive.add_folder(drive.root_id, "data", "id_data")
    drive.add_file(data_id, "passages.jsonl", "id_data_psg")
    drive.add_file(drive.root_id, "SYNC_STATUS.txt", "id_sync_status")

    # Genuine stale items (including near-miss prefix `_collaboration_old`)
    stale_root_file = drive.add_file(drive.root_id, "obsolete.txt", "id_stale_file")
    stale_dir = drive.add_folder(drive.root_id, "legacy_dir", "id_legacy_dir")
    stale_sub = drive.add_folder(stale_dir, "sub", "id_legacy_sub")
    stale_sub_file = drive.add_file(stale_sub, "old.jsonl", "id_legacy_old")
    near_miss_dir = drive.add_folder(drive.root_id, "_collaboration_old", "id_near_miss_dir")
    near_miss_file = drive.add_file(near_miss_dir, "old_report.md", "id_near_miss_file")

    protected_ids = {
        collab_id,
        collab_nested_id,
        b001_id,
        b001_note_id,
        inbox_id,
        inbox_nested_id,
        b003_id,
        b04_id,
    }

    # 1. Dry-run verification: zero Drive mutations at all
    dry_summary = sync_drive.sync_repo_to_drive(folder_id=drive.root_id, dry_run=True)
    assert drive.trashed_ids == []
    assert drive.mkdir_calls == []
    assert "_inbox_from_task/, _collaboration/" in dry_summary["sync_status"]

    # 2. Live mock execution: stale items trashed, protected items untouched
    summary = sync_drive.sync_repo_to_drive(folder_id=drive.root_id, dry_run=False)
    assert protected_ids.isdisjoint(set(drive.trashed_ids))
    assert set(drive.trashed_ids) == {
        stale_root_file,
        stale_sub_file,
        stale_sub,
        stale_dir,
        near_miss_file,
        near_miss_dir,
    }
    assert summary["trashed"] == 6
    assert "Protected Dirs : _inbox_from_task/, _collaboration/ (excluded from sync cleanup)" in summary["sync_status"]


def test_sync_repo_to_drive_defense_in_depth_if_protected_paths_leak_into_maps_or_git(
    tmp_path, monkeypatch
):
    (tmp_path / "README.md").write_text("# Bayan\n", encoding="utf-8")
    (tmp_path / "_collaboration").mkdir()
    (tmp_path / "_collaboration" / "local_draft.md").write_text("draft\n", encoding="utf-8")
    (tmp_path / "_inbox_from_task").mkdir()
    (tmp_path / "_inbox_from_task" / "local_inbox.md").write_text("inbox\n", encoding="utf-8")

    monkeypatch.setattr(sync_drive, "get_repo_root", lambda: tmp_path)
    monkeypatch.setattr(
        sync_drive,
        "get_git_tracked_files",
        lambda root: [
            "README.md",
            "_collaboration/local_draft.md",
            "_inbox_from_task/local_inbox.md",
        ],
    )
    monkeypatch.setattr(
        sync_drive,
        "get_git_metadata",
        lambda root: {
            "repo_name": "abbaselhajj/arabic-bayan-dataset",
            "remote_url": "",
            "branch": "recovery/bayan-003-sync-safety",
            "commit_sha": "deadbeef",
            "commit_msg": "defense in depth",
        },
    )

    drive = MockDriveBackend()
    drive.install(monkeypatch)
    # _inbox_from_task intentionally absent initially so we also verify inbox bootstrap still works
    drive.add_folder(drive.root_id, "_collaboration", "id_collab")

    # Force leaked protected entries directly into walk_drive_tree return maps
    def leaked_walk(folder_id: str, prefix: str = "", exclude_top_level=None):
        return (
            {
                "": drive.root_id,
                "_collaboration": "id_collab",
                "_collaboration/nested": "id_collab_nested",
                "_inbox_from_task": "id_inbox",
                "stale_folder": "id_stale_folder",
            },
            {
                "README.md": [{"id": "id_readme", "name": "README.md", "mimeType": "text/plain"}],
                "_collaboration/BAYAN-001_PROJECT_STATE.md": [
                    {"id": "id_bayan001", "name": "BAYAN-001_PROJECT_STATE.md", "mimeType": "text/plain"}
                ],
                "_collaboration/nested/child.md": [
                    {"id": "id_collab_child", "name": "child.md", "mimeType": "text/plain"}
                ],
                "_inbox_from_task/BAYAN-003_TECHNICAL_INTEGRITY.md": [
                    {"id": "id_bayan003", "name": "BAYAN-003_TECHNICAL_INTEGRITY.md", "mimeType": "text/plain"}
                ],
                "__DUP_DIR__/_collaboration/id_collab_dup": [
                    {"id": "id_collab_dup", "name": "_collaboration", "mimeType": sync_drive.FOLDER_MIME}
                ],
                "stale_folder/remove_me.txt": [
                    {"id": "id_remove_me", "name": "remove_me.txt", "mimeType": "text/plain"}
                ],
            },
        )

    monkeypatch.setattr(sync_drive, "walk_drive_tree", leaked_walk)

    summary = sync_drive.sync_repo_to_drive(folder_id=drive.root_id, dry_run=False)

    # Only the genuinely stale file and folder are trashed; all leaked protected items survive
    assert set(drive.trashed_ids) == {"id_remove_me", "id_stale_folder"}
    # Protected paths accidentally returned by git ls-files were NOT mirrored or mkdir'd as duplicates
    assert summary["tracked_count"] == 1
    assert [m[0] for m in drive.mkdir_calls] == ["_inbox_from_task"]
    uploaded_names = [u[0] for u in drive.uploaded]
    assert "local_draft.md" not in uploaded_names
    assert "local_inbox.md" not in uploaded_names
