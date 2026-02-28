import shutil

import decman.core.command as command
import decman.core.error as errors
import decman.core.module as module
import decman.core.output as output
import decman.core.store as _store
import decman.plugins as plugins


def packages(fn):
    """
    Annotate that this function returns a set of package names that should be installed on MicroOS.

    Return type of ``fn``: ``set[str]``
    """
    fn.__microos__packages__ = True
    return fn


class MicroOS(plugins.Plugin):
    """
    Plugin that manages packages on openSUSE MicroOS via ``transactional-update``.

    Packages are installed into a new btrfs snapshot and require a reboot to activate.
    The ``--continue`` flag is used to batch all operations into a single snapshot.

    Only packages previously declared by decman are candidates for removal. Base system
    packages are never touched.
    """

    NAME = "microos"

    def __init__(self) -> None:
        self.packages: set[str] = set()
        self.ignored_packages: set[str] = set()
        self.commands = MicroOSCommands()

    def available(self) -> bool:
        return shutil.which("transactional-update") is not None

    def process_modules(self, store: _store.Store, modules: list[module.Module]):
        store.ensure("microos_packages_for_module", {})

        for mod in modules:
            store["microos_packages_for_module"].setdefault(mod.name, set())

            mod_packages = set().union(
                *plugins.run_methods_with_attribute(mod, "__microos__packages__")
            )

            if store["microos_packages_for_module"][mod.name] != mod_packages:
                mod._changed = True
                output.print_debug(
                    f"Module '{mod.name}' set to changed due to modified microos packages."
                )

            self.packages |= mod_packages

            store["microos_packages_for_module"][mod.name] = mod_packages

    def apply(
        self, store: _store.Store, dry_run: bool = False, params: list[str] | None = None
    ) -> bool:
        try:
            interface = MicroOSInterface(self.commands)

            installed = interface.get_installed()

            store.ensure("microos_packages", set())
            previously_declared: set[str] = store["microos_packages"]

            to_install = self.packages - installed - self.ignored_packages
            to_remove = (previously_declared - self.packages) & installed - self.ignored_packages

            made_changes = False

            if to_remove:
                output.print_list("Removing MicroOS packages:", sorted(to_remove))
                if not dry_run:
                    interface.remove(to_remove)
                    made_changes = True

            if to_install:
                output.print_list("Installing MicroOS packages:", sorted(to_install))
                if not dry_run:
                    interface.install(to_install)
                    made_changes = True

            store["microos_packages"] = self.packages

            if made_changes:
                output.print_summary(
                    "MicroOS packages changed. A reboot is required to activate the new snapshot."
                )

        except errors.CommandFailedError as error:
            output.print_error(
                "transactional-update command exited with an unexpected return code. "
                "You may have cancelled an operation."
            )
            output.print_error(str(error))
            if error.output:
                output.print_command_output(error.output)
            output.print_traceback()
            return False
        return True


class MicroOSCommands:
    """
    Command builders for MicroOS package management. Separated for testability.
    """

    def list_installed(self) -> list[str]:
        """
        Running this command prints a newline separated list of installed package names.
        """
        return ["rpm", "-qa", "--qf", "%{NAME}\n"]

    def install(self, pkgs: set[str]) -> list[str]:
        """
        Running this command installs the given packages into a new btrfs snapshot.
        """
        return ["transactional-update", "--continue", "pkg", "install"] + sorted(pkgs)

    def remove(self, pkgs: set[str]) -> list[str]:
        """
        Running this command removes the given packages in a new btrfs snapshot.
        """
        return ["transactional-update", "--continue", "pkg", "remove"] + sorted(pkgs)


class MicroOSInterface:
    """
    High-level interface for running MicroOS package management commands.

    On failure, methods raise ``CommandFailedError``.
    """

    def __init__(self, commands: MicroOSCommands) -> None:
        self._commands = commands

    def get_installed(self) -> set[str]:
        """
        Returns a set of all installed package names.
        """
        cmd = self._commands.list_installed()
        result = command.prg(cmd, pty=False)
        return {line.strip() for line in result.strip().split("\n") if line.strip()}

    def install(self, packages: set[str]):
        """
        Installs the given packages via transactional-update.
        """
        if not packages:
            return

        cmd = self._commands.install(packages)
        command.prg(cmd)

    def remove(self, packages: set[str]):
        """
        Removes the given packages via transactional-update.
        """
        if not packages:
            return

        cmd = self._commands.remove(packages)
        command.prg(cmd)
