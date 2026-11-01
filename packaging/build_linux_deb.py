from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def build(binary: Path, output: Path, version: str, architecture: str) -> None:
    with tempfile.TemporaryDirectory(prefix="agent-switcher-deb-") as directory:
        package = Path(directory) / "agent-switcher"
        (package / "DEBIAN").mkdir(parents=True)
        app_dir = package / "opt" / "agent-switcher"
        bin_dir = package / "usr" / "bin"
        applications_dir = package / "usr" / "share" / "applications"
        icons_dir = package / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
        app_dir.mkdir(parents=True)
        bin_dir.mkdir(parents=True)
        applications_dir.mkdir(parents=True)
        icons_dir.mkdir(parents=True)

        installed_binary = app_dir / "agent-switcher"
        shutil.copy2(binary, installed_binary)
        installed_binary.chmod(0o755)
        (bin_dir / "agent-switcher").symlink_to("../../opt/agent-switcher/agent-switcher")
        shutil.copy2(
            ROOT / "packaging" / "linux" / "agent-switcher.desktop",
            applications_dir / "agent-switcher.desktop",
        )
        shutil.copy2(
            ROOT / "src" / "agent_switcher" / "gui" / "assets" / "agent-switcher.png",
            icons_dir / "agent-switcher.png",
        )
        (applications_dir / "agent-switcher.desktop").chmod(0o644)
        (icons_dir / "agent-switcher.png").chmod(0o644)
        control = (
            "Package: agent-switcher\n"
            f"Version: {version}\n"
            "Section: utils\n"
            "Priority: optional\n"
            f"Architecture: {architecture}\n"
            "Depends: libegl1\n"
            "Maintainer: Agent Switcher contributors\n"
            "Description: Switch and monitor multiple OpenAI Codex accounts.\n"
        )
        control_path = package / "DEBIAN" / "control"
        control_path.write_text(control, encoding="utf-8")
        control_path.chmod(0o644)
        package.chmod(0o755)
        for directory_path in package.rglob("*"):
            if directory_path.is_dir() and not directory_path.is_symlink():
                directory_path.chmod(0o755)
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["dpkg-deb", "--build", "--root-owner-group", str(package), str(output)],
            check=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--architecture", default="amd64")
    args = parser.parse_args()
    build(args.binary, args.output, args.version, args.architecture)


if __name__ == "__main__":
    main()
