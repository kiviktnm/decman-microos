from typing import Any

import pytest

from decman.plugins import microos as microos_plugin


class FakeStore(dict):
    def ensure(self, key: str, default: Any) -> None:
        if key not in self:
            self[key] = default


class FakeModule:
    def __init__(self, name: str, packages: set[str]) -> None:
        self.name = name
        self._changed = False
        self._packages = packages


def test_process_modules_collects_packages_and_marks_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = microos_plugin.MicroOS()
    store = FakeStore()
    mod1 = FakeModule("mod1", {"pkg1", "pkg2"})
    mod2 = FakeModule("mod2", {"pkg3"})

    def fake_run_methods_with_attribute(mod: FakeModule, attr: str) -> list[set[str]]:
        assert attr == "__microos__packages__"
        return [mod._packages]

    monkeypatch.setattr(
        microos_plugin.plugins,
        "run_methods_with_attribute",
        fake_run_methods_with_attribute,
    )

    plugin.process_modules(store, [mod1, mod2])

    # packages collected
    assert plugin.packages == {"pkg1", "pkg2", "pkg3"}
    # stored mapping per module
    assert store["microos_packages_for_module"]["mod1"] == {"pkg1", "pkg2"}
    assert store["microos_packages_for_module"]["mod2"] == {"pkg3"}
    # modules marked changed (first run)
    assert mod1._changed is True
    assert mod2._changed is True


def test_process_modules_does_not_mark_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = microos_plugin.MicroOS()
    store = FakeStore()
    # Pre-populate store with same packages
    store["microos_packages_for_module"] = {"mod1": {"pkg1"}}
    mod1 = FakeModule("mod1", {"pkg1"})

    def fake_run_methods_with_attribute(mod: FakeModule, attr: str) -> list[set[str]]:
        return [mod._packages]

    monkeypatch.setattr(
        microos_plugin.plugins,
        "run_methods_with_attribute",
        fake_run_methods_with_attribute,
    )

    plugin.process_modules(store, [mod1])

    assert mod1._changed is False


def test_apply_dry_run_computes_sets_correctly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = microos_plugin.MicroOS()
    store = FakeStore()

    # Desired state
    plugin.packages = {"keep", "new-pkg"}

    # Previously declared by decman
    store["microos_packages"] = {"keep", "old-managed"}

    class FakeInterface:
        def __init__(self, commands) -> None:
            self.install_called_with: set[str] | None = None
            self.remove_called_with: set[str] | None = None

        def get_installed(self) -> set[str]:
            return {"keep", "old-managed", "base-system-pkg"}

        def install(self, pkgs: set[str]) -> None:
            self.install_called_with = pkgs

        def remove(self, pkgs: set[str]) -> None:
            self.remove_called_with = pkgs

    fake_iface = FakeInterface(None)

    def fake_iface_ctor(commands) -> FakeInterface:
        return fake_iface

    monkeypatch.setattr(microos_plugin, "MicroOSInterface", fake_iface_ctor)

    printed_lists: list[tuple[str, list[str]]] = []
    printed_summaries: list[str] = []

    def fake_print_list(title: str, items: list[str], **kwargs) -> None:
        printed_lists.append((title, items))

    def fake_print_summary(msg: str) -> None:
        printed_summaries.append(msg)

    monkeypatch.setattr(microos_plugin.output, "print_list", fake_print_list)
    monkeypatch.setattr(microos_plugin.output, "print_summary", fake_print_summary)

    ok = plugin.apply(store, dry_run=True)

    assert ok is True

    # to_remove = (previously_declared - declared) & installed
    #           = ({"keep", "old-managed"} - {"keep", "new-pkg"}) & {"keep", "old-managed", "base-system-pkg"}
    #           = {"old-managed"}
    remove_list = next(
        (items for title, items in printed_lists if "Removing" in title), None
    )
    assert remove_list == ["old-managed"]

    # to_install = declared - installed = {"keep", "new-pkg"} - {"keep", "old-managed", "base-system-pkg"}
    #            = {"new-pkg"}
    install_list = next(
        (items for title, items in printed_lists if "Installing" in title), None
    )
    assert install_list == ["new-pkg"]

    # No mutating calls in dry-run
    assert fake_iface.install_called_with is None
    assert fake_iface.remove_called_with is None

    # No reboot notice in dry-run
    assert not any("reboot" in s.lower() for s in printed_summaries)


def test_apply_only_removes_previously_managed_packages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Base system packages that were never declared by decman must not be removed."""
    plugin = microos_plugin.MicroOS()
    store = FakeStore()

    # Currently declaring nothing
    plugin.packages = set()

    # Previously declared only "managed-pkg"
    store["microos_packages"] = {"managed-pkg"}

    class FakeInterface:
        def __init__(self, commands) -> None:
            self.removed: set[str] | None = None

        def get_installed(self) -> set[str]:
            # Many base system packages plus our managed one
            return {"managed-pkg", "systemd", "glibc", "kernel-default"}

        def install(self, pkgs: set[str]) -> None:
            pass

        def remove(self, pkgs: set[str]) -> None:
            self.removed = pkgs

    fake_iface = FakeInterface(None)

    def fake_iface_ctor(commands) -> FakeInterface:
        return fake_iface

    monkeypatch.setattr(microos_plugin, "MicroOSInterface", fake_iface_ctor)

    printed_lists: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        microos_plugin.output,
        "print_list",
        lambda title, items, **kw: printed_lists.append((title, items)),
    )
    monkeypatch.setattr(microos_plugin.output, "print_summary", lambda *a, **kw: None)

    ok = plugin.apply(store, dry_run=False)

    assert ok is True

    # Only "managed-pkg" should be removed, not systemd/glibc/kernel-default
    assert fake_iface.removed == {"managed-pkg"}

    remove_list = next(
        (items for title, items in printed_lists if "Removing" in title), None
    )
    assert remove_list == ["managed-pkg"]


def test_apply_returns_false_on_command_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = microos_plugin.MicroOS()
    store = FakeStore()
    plugin.packages = set()

    class FailingInterface:
        def __init__(self, commands) -> None:
            pass

        def get_installed(self) -> set[str]:
            raise microos_plugin.errors.CommandFailedError(
                ["rpm", "-qa"], 1, "rpm query failed"
            )

    monkeypatch.setattr(microos_plugin, "MicroOSInterface", FailingInterface)

    errors_logged: list[str] = []
    continuations: list[str] = []
    traceback_called: list[bool] = []

    monkeypatch.setattr(
        microos_plugin.output, "print_error", lambda msg: errors_logged.append(msg)
    )
    monkeypatch.setattr(
        microos_plugin.output, "print_traceback", lambda: traceback_called.append(True)
    )
    monkeypatch.setattr(
        microos_plugin.output,
        "print_command_output",
        lambda msg: continuations.append(msg),
    )

    ok = plugin.apply(store, dry_run=False)

    assert ok is False
    assert any("transactional-update" in msg for msg in errors_logged)
    assert any("rpm query failed" in msg for msg in continuations)
    assert traceback_called


def test_ignored_packages_not_installed_or_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plugin = microos_plugin.MicroOS()
    store = FakeStore()

    # "ignored-installed" is installed but not desired -> would be removed if not ignored
    # "ignored-uninstalled" is desired but not installed -> would be installed if not ignored
    plugin.packages = {"already", "new", "ignored-uninstalled"}
    plugin.ignored_packages = {"ignored-installed", "ignored-uninstalled"}

    # Previously declared "ignored-installed" so it's a removal candidate
    store["microos_packages"] = {"already", "ignored-installed"}

    class FakeInterface:
        def __init__(self, commands) -> None:
            self.install_called_with: set[str] | None = None
            self.remove_called_with: set[str] | None = None

        def get_installed(self) -> set[str]:
            return {"already", "ignored-installed"}

        def install(self, pkgs: set[str]) -> None:
            self.install_called_with = pkgs

        def remove(self, pkgs: set[str]) -> None:
            self.remove_called_with = pkgs

    fake_iface = FakeInterface(None)

    def fake_iface_ctor(commands) -> FakeInterface:
        return fake_iface

    monkeypatch.setattr(microos_plugin, "MicroOSInterface", fake_iface_ctor)

    printed_lists: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(
        microos_plugin.output,
        "print_list",
        lambda title, items, **kw: printed_lists.append((title, items)),
    )
    monkeypatch.setattr(microos_plugin.output, "print_summary", lambda *a, **kw: None)

    ok = plugin.apply(store, dry_run=False)

    assert ok is True

    # ignored-installed must not be removed
    if fake_iface.remove_called_with is not None:
        assert "ignored-installed" not in fake_iface.remove_called_with

    # ignored-uninstalled must not be installed
    assert fake_iface.install_called_with is not None
    assert "ignored-uninstalled" not in fake_iface.install_called_with

    # "new" is the only package that should be installed
    install_list = next(
        (items for title, items in printed_lists if "Installing" in title), None
    )
    assert install_list == ["new"]


def test_commands_builder() -> None:
    cmds = microos_plugin.MicroOSCommands()

    assert cmds.list_installed() == ["rpm", "-qa", "--qf", "%{NAME}\n"]
    assert cmds.install({"b", "a"}) == [
        "transactional-update", "--continue", "pkg", "install", "a", "b"
    ]
    assert cmds.remove({"b", "a"}) == [
        "transactional-update", "--continue", "pkg", "remove", "a", "b"
    ]
