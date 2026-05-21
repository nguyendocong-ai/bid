from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def find_poppler_bin_dir(required_binary: str = "pdfinfo") -> Path | None:
    env_dir = os.environ.get("TBMT_POPPLER_BIN") or os.environ.get("TBMT_POPPLER_PATH")
    if env_dir:
        candidate_dir = Path(env_dir)
        if _has_binary(candidate_dir, required_binary):
            return candidate_dir

    binary_path = shutil.which(required_binary)
    if binary_path:
        return Path(binary_path).parent

    for candidate_dir in _candidate_dirs():
        if _has_binary(candidate_dir, required_binary):
            return candidate_dir
    return None


def find_poppler_binary(binary_name: str) -> str:
    binary_path = shutil.which(binary_name)
    if binary_path:
        return binary_path

    bin_dir = find_poppler_bin_dir(binary_name)
    if bin_dir is not None:
        candidate = bin_dir / _platform_binary_name(binary_name)
        if candidate.exists():
            return str(candidate)
    return binary_name


def _candidate_dirs() -> tuple[Path, ...]:
    candidates = [
        Path(sys.prefix) / "Library" / "bin",
        Path(sys.prefix) / "bin",
    ]
    if os.name == "nt":
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            winget_packages = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
            if winget_packages.exists():
                for package_dir in winget_packages.glob("oschwartz10612.Poppler*"):
                    candidates.extend(package_dir.glob("poppler-*/Library/bin"))
        for env_name, fallback in (
            ("ProgramFiles", r"C:\Program Files"),
            ("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        ):
            base_dir = Path(os.environ.get(env_name) or fallback)
            candidates.extend(base_dir.glob("poppler*/Library/bin"))
            candidates.extend(base_dir.glob("Poppler*/Library/bin"))
    return tuple(candidates)


def _has_binary(bin_dir: Path, binary_name: str) -> bool:
    return (bin_dir / _platform_binary_name(binary_name)).exists()


def _platform_binary_name(binary_name: str) -> str:
    if os.name == "nt" and not binary_name.lower().endswith(".exe"):
        return f"{binary_name}.exe"
    return binary_name
