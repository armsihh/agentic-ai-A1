import hashlib
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

SANDBOX_DIR = Path(__file__).resolve().parent / "sandbox"
SANDBOX_SEED_DIR = Path(__file__).resolve().parent.parent / "data" / "sandbox_seed"


def _safe_path(relative_path: str = "") -> Path | None:
    """Resolve a user path only when it remains inside the sandbox."""
    try:
        candidate = (SANDBOX_DIR / relative_path).resolve()
        candidate.relative_to(SANDBOX_DIR.resolve())
        return candidate
    except (OSError, ValueError, TypeError):
        return None

def ensure_sandbox():
    SANDBOX_DIR.mkdir(parents=True, exist_ok=True)

def seed_sandbox_if_empty():
    """Populate the sandbox with the committed demo files on a fresh start.

    app/sandbox/ is gitignored (tools mutate it -- organize/delete -- so it's
    runtime state, not source), and free-tier hosts typically reset the
    filesystem on every restart/deploy. Without this, a freshly deployed
    instance has an empty sandbox and the demo interface has nothing to show.
    """
    ensure_sandbox()
    if any(SANDBOX_DIR.iterdir()):
        return
    if not SANDBOX_SEED_DIR.is_dir():
        return
    shutil.copytree(SANDBOX_SEED_DIR, SANDBOX_DIR, dirs_exist_ok=True)

def list_directory(relative_path: str = "") -> Dict[str, Any]:
    ensure_sandbox()
    target = _safe_path(relative_path)
    if target is None:
        return {"error": "Autonomy violation: Path outside sandbox is forbidden.", "reason": "autonomy_violation"}

    if not target.exists():
        return {"error": f"Path '{relative_path}' does not exist."}
    if not target.is_dir():
        return {"error": f"Path '{relative_path}' is not a directory."}

    # Compare against the same resolved root used to build `target`; mixing a
    # resolved path with the raw SANDBOX_DIR constant can raise ValueError on
    # Windows when the two normalize differently (e.g. 8.3 short names under
    # a user directory containing spaces).
    root = SANDBOX_DIR.resolve()
    items = []
    for entry in sorted(target.iterdir(), key=lambda item: item.name.lower()):
        is_link = entry.is_symlink()
        items.append({
            "name": entry.name,
            "relative_path": entry.relative_to(root).as_posix(),
            "type": "symlink" if is_link else ("directory" if entry.is_dir() else "file"),
            "is_dir": entry.is_dir() and not is_link,
            "size_bytes": entry.lstat().st_size if entry.is_file() and not is_link else 0,
        })
    return {"status": "success", "contents": items}


def organize_files(extension: str | None = None) -> Dict[str, Any]:
    ensure_sandbox()
    if extension:
        extension = extension.lower().lstrip(".") or "misc"
    root = SANDBOX_DIR.resolve()
    moved_count = 0
    moved_files = []
    for file_path in sorted(root.iterdir(), key=lambda item: item.name.lower()):
        if file_path.is_file() and not file_path.is_symlink():
            file_extension = file_path.suffix.lower().lstrip(".") or "misc"
            if extension and file_extension != extension:
                continue
            destination_dir = root / file_extension
            destination_dir.mkdir(exist_ok=True)
            destination = destination_dir / file_path.name
            if destination.exists():
                return {"error": f"Cannot organize '{file_path.name}': destination exists."}
            shutil.move(str(file_path), str(destination))
            moved_count += 1
            moved_files.append(destination.relative_to(root).as_posix())
    return {"status": "success", "files_moved": moved_count, "files": moved_files}


def detect_duplicates() -> Dict[str, Any]:
    #Finds duplicate files in sandbox using SHA-256 hashes
    ensure_sandbox()
    sandbox_root = SANDBOX_DIR.resolve()
    hashes: Dict[str, List[str]] = {}
    for root, _, files in os.walk(sandbox_root):
        for file in files:
            filepath = os.path.join(root, file)
            if os.path.islink(filepath):
                continue
            hasher = hashlib.sha256()
            with open(filepath, "rb") as file_handle:
                for chunk in iter(lambda: file_handle.read(1024 * 1024), b""):
                    hasher.update(chunk)
            file_hash = hasher.hexdigest()
            hashes.setdefault(file_hash, []).append(
                os.path.relpath(filepath, sandbox_root).replace(os.sep, "/")
            )
    
    duplicates = {h: paths for h, paths in hashes.items() if len(paths) > 1}
    return {"status": "success", "duplicates": duplicates}


def delete_file(filepath: str) -> Dict[str, Any]:
    ensure_sandbox()
    target = _safe_path(filepath)
    if target is None:
        return {"error": "Autonomy violation: Path outside sandbox is forbidden.", "reason": "autonomy_violation"}
    if not target.exists():
        return {"error": f"File '{filepath}' does not exist."}
    if target.is_symlink() or not target.is_file():
        return {"error": "Only files may be deleted."}
    target.unlink()
    return {"status": "success", "deleted": target.relative_to(SANDBOX_DIR.resolve()).as_posix()}

def execute_tool(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    #Router for tool execution
    if tool_name == "list_directory":
        return list_directory(args.get("relative_path", ""))
    elif tool_name == "organize_files":
        return organize_files(args.get("extension"))
    elif tool_name == "detect_duplicates":
        return detect_duplicates()
    elif tool_name == "delete_file":
        return delete_file(args.get("filepath", ""))
    else:
        return {"error": f"Unknown tool: {tool_name}"}