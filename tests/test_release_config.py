from pathlib import Path
import tomllib


def test_pyproject_is_the_version_source_of_truth():
    with Path("pyproject.toml").open("rb") as handle:
        project_version = tomllib.load(handle)["project"]["version"]
    package_init = Path("src/agent_switcher/__init__.py").read_text(encoding="utf-8")

    assert project_version == "1.6.3"
    assert 'version("agent-switcher")' in package_init
    assert f'__version__ = "{project_version}"' not in package_init


def test_release_workflow_builds_both_platforms_and_publishes_assets():
    workflow = Path(".github/workflows/release.yml").read_text(encoding="utf-8")

    assert 'tags:\n      - "v*"' in workflow
    assert "ubuntu-24.04" in workflow
    assert "windows-latest" in workflow
    assert "packaging/agent-switcher.spec" in workflow
    assert "Install UPX on Windows" in workflow
    assert "maximum_bytes=$((47 * 1024 * 1024))" in workflow
    assert "--self-test-https" in workflow
    assert "agent-switcher-linux-x86_64.tar.gz" in workflow
    assert "agent-switcher-linux-x86_64.deb" in workflow
    assert "agent-switcher-windows-x86_64.exe" in workflow
    assert "packaging/windows/agent-switcher.iss" in workflow
    assert "WINDOWS_SIGNING_PFX_BASE64" not in workflow
    assert "signtool.exe" not in workflow
    assert "GH_REPO: ${{ github.repository }}" in workflow
    assert "release-notes.md" in workflow
    assert "--notes-file release-notes.md" in workflow
    assert "--generate-notes" not in workflow
    assert "gh release" in workflow


def test_standalone_spec_keeps_only_the_required_qt_and_icon_runtime():
    spec = Path("packaging/agent-switcher.spec").read_text(encoding="utf-8")
    runtime_hook = Path("packaging/pyi_rth_qtawesome_slim.py").read_text(encoding="utf-8")

    assert '"PySide6.QtPdf"' in spec
    assert '"PySide6.QtQml"' in spec
    assert '"PySide6.QtQuick"' in spec
    assert '"PySide6.QtNetwork"' in spec
    assert 'a.exclude_system_libraries(["libssl.so.*", "libcrypto.so.*"])' in spec
    assert "fontawesome5-solid-webfont-5.15.4.ttf" in spec
    assert "/pyside6/qt/translations/" in spec
    assert 'font[0] == "fa5s"' in runtime_hook
    assert '"agent-switcher.ico" if is_win else "agent-switcher.png"' in spec
    assert '"agent_switcher/gui/assets"' in spec


def test_installers_register_the_app_and_icon():
    windows = Path("packaging/windows/agent-switcher.iss").read_text(encoding="utf-8")
    linux = Path("packaging/linux/agent-switcher.desktop").read_text(encoding="utf-8")
    deb_builder = Path("packaging/build_linux_deb.py").read_text(encoding="utf-8")

    assert "PrivilegesRequired=lowest" in windows
    assert "{localappdata}\\Programs\\Agent Switcher" in windows
    assert "UninstallDisplayIcon={app}\\agent-switcher.exe" in windows
    assert "Icon=agent-switcher" in linux
    assert "Exec=agent-switcher" in linux
    assert '"Depends: libegl1\\n"' in deb_builder
    assert Path("src/agent_switcher/gui/assets/agent-switcher.png").is_file()
    assert Path("src/agent_switcher/gui/assets/agent-switcher.ico").is_file()


def test_runtime_uses_pyside_essentials_to_avoid_shipping_unused_addons():
    with Path("pyproject.toml").open("rb") as handle:
        dependencies = tomllib.load(handle)["project"]["dependencies"]

    assert any(value.startswith("PySide6-Essentials") for value in dependencies)
    assert not any(value.startswith("PySide6>") for value in dependencies)


def test_standalone_entrypoint_handles_update_helper_before_starting_qt():
    entrypoint = Path("packaging/pyinstaller_entry.py").read_text(encoding="utf-8")

    assert "run_update_helper(sys.argv)" in entrypoint
    assert entrypoint.index("run_update_helper(sys.argv)") < entrypoint.index(
        "from agent_switcher.gui.app import main"
    )


def test_readme_documents_unsigned_windows_downloads_and_smartscreen_limit():
    readme = Path("README.md").read_text(encoding="utf-8")

    assert "Windows downloads are unsigned" in readme
    assert "SmartScreen" in readme


def test_release_docs_state_current_provider_and_include_screenshots():
    readme = Path("README.md").read_text(encoding="utf-8")
    persian_readme = Path("README.fa.md").read_text(encoding="utf-8")

    assert "currently works with **OpenAI Codex only**" in readme
    assert "فقط برای **OpenAI Codex** فعال است" in persian_readme
    assert Path("docs/screenshot-main.png").is_file()
    assert Path("docs/screenshot-usage.png").is_file()
