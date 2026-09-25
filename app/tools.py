import hashlib
import os
import shutil
from pathlib import Path
from typing import Any, Dict, List

SANDBOX_DIR = Path(__file__).resolve().parent / "sandbox"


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

def list_directory(relative_path: str = "") -> Dict[str, Any]:
    ensure_sandbox()
    target = _safe_path(relative_path)
    if target is None:
        return {"error": "Autonomy violation: Path outside sandbox is forbidden."}

    if not target.exists():
        return {"error": f"Path '{relative_path}' does not exist."}
    if not target.is_dir():
        return {"error": f"Path '{relative_path}' is not a directory."}
    
    items = []
    for entry in sorted(target.iterdir(), key=lambda item: item.name.lower()):
        is_link = entry.is_symlink()
        items.append({
            "name": entry.name,
            "relative_path": entry.relative_to(SANDBOX_DIR).as_posix(),
            "type": "symlink" if is_link else ("directory" if entry.is_dir() else "file"),
            "is_dir": entry.is_dir() and not is_link,
            "size_bytes": entry.lstat().st_size if entry.is_file() and not is_link else 0,
        })
    return {"status": "success", "contents": items}


def organize_files() -> Dict[str, Any]:
    ensure_sandbox()
    moved_count = 0
    moved_files = []
    for file_path in sorted(SANDBOX_DIR.iterdir(), key=lambda item: item.name.lower()):
        if file_path.is_file() and not file_path.is_symlink():
            extension = file_path.suffix.lower().lstrip(".") or "misc"
            destination_dir = SANDBOX_DIR / extension
            destination_dir.mkdir(exist_ok=True)
            destination = destination_dir / file_path.name
            if destination.exists():
                return {"error": f"Cannot organize '{file_path.name}': destination exists."}
            shutil.move(str(file_path), str(destination))
            moved_count += 1
            moved_files.append(destination.relative_to(SANDBOX_DIR).as_posix())
    return {"status": "success", "files_moved": moved_count, "files": moved_files}


def organize_filesBy_extension() -> Dict[str, Any]:
    """Backward-compatible name for the original scaffold function."""
    return organize_files()

def detect_duplicates() -> Dict[str, Any]:
    #Finds duplicate files in sandbox using SHA-256 hashes
    ensure_sandbox()
    hashes: Dict[str, List[str]] = {}
    for root, _, files in os.walk(SANDBOX_DIR):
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
                os.path.relpath(filepath, SANDBOX_DIR).replace(os.sep, "/")
            )
    
    duplicates = {h: paths for h, paths in hashes.items() if len(paths) > 1}
    return {"status": "success", "duplicates": duplicates}


def delete_file(filepath: str) -> Dict[str, Any]:
    ensure_sandbox()
    target = _safe_path(filepath)
    if target is None:
        return {"error": "Autonomy violation: Path outside sandbox is forbidden."}
    if not target.exists():
        return {"error": f"File '{filepath}' does not exist."}
    if target.is_symlink() or not target.is_file():
        return {"error": "Only files may be deleted."}
    target.unlink()
    return {"status": "success", "deleted": target.relative_to(SANDBOX_DIR).as_posix()}

def execute_tool(tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    #Router for tool execution
    if tool_name == "list_directory":
        return list_directory(args.get("relative_path", ""))
    elif tool_name == "organize_files":
        return organize_files()
    elif tool_name == "detect_duplicates":
        return detect_duplicates()
    elif tool_name == "delete_file":
        return delete_file(args.get("filepath", ""))
    else:
        return {"error": f"Unknown tool: {tool_name}"}