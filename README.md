# decman-microos

A [decman](https://github.com/kiviktnm/decman) plugin for managing packages on openSUSE MicroOS via `transactional-update`.

Packages are installed into a new btrfs snapshot using `transactional-update --continue pkg install/remove` and require a reboot to activate. The plugin only manages packages it has declared — base system packages are never touched.

## Installation

decman and this plugin are not available from PyPI. They are installed from Git into a persistent virtual environment.

On MicroOS the root filesystem is read-only. All installation must go through `transactional-update` so changes are applied atomically in a new btrfs snapshot.

### On a running MicroOS system

```bash
# Install Python and git into a new snapshot
transactional-update pkg install python3 python3-pip git-core
systemctl reboot

# Create a persistent venv and install decman + plugins (batched into one snapshot)
transactional-update run python3 -m venv /opt/decman
transactional-update --continue run /opt/decman/bin/pip install \
  git+https://github.com/kiviktnm/decman.git \
  "decman-systemd @ git+https://github.com/kiviktnm/decman.git#subdirectory=plugins/decman-systemd" \
  git+https://github.com/kiviktnm/decman-microos.git
transactional-update --continue run ln -sf /opt/decman/bin/decman /usr/local/bin/decman
systemctl reboot
```

The venv at `/opt/decman/` is part of the btrfs snapshot — it rolls back with the system if a rollback is performed.

### Via Combustion (VM first boot)

When deploying MicroOS VMs from a pre-built image, a [Combustion](https://en.opensuse.org/Portal:MicroOS/Combustion) script can bootstrap decman on first boot. During Combustion the filesystem is writable, so `zypper` and `pip` are used directly:

```bash
#!/bin/bash
# combustion: network

# Install Python
zypper --non-interactive install python3 python3-pip git-core

# Install decman into a persistent venv
python3 -m venv /opt/decman
/opt/decman/bin/pip install git+https://github.com/kiviktnm/decman.git
/opt/decman/bin/pip install \
  "decman-systemd @ git+https://github.com/kiviktnm/decman.git#subdirectory=plugins/decman-systemd" \
  git+https://github.com/kiviktnm/decman-microos.git
ln -sf /opt/decman/bin/decman /usr/local/bin/decman

# Optional: run initial decman apply
# /opt/decman/bin/decman apply /path/to/source.py
```

Place this script as `script` on a Combustion-configured disk (USB or cloud-init drive).

### Updating

To update decman or the plugins on a running system:

```bash
transactional-update run /opt/decman/bin/pip install --upgrade \
  git+https://github.com/kiviktnm/decman.git \
  "decman-systemd @ git+https://github.com/kiviktnm/decman.git#subdirectory=plugins/decman-systemd" \
  git+https://github.com/kiviktnm/decman-microos.git
systemctl reboot
```

## Usage

```python
import decman
from decman.plugins.microos import packages as microos_packages

class Firewall(decman.Module):
    def __init__(self):
        super().__init__("firewall")

    @microos_packages
    def pkgs(self) -> set[str]:
        return {"wireguard-tools", "nftables"}
```

The `@microos_packages` decorator marks a method as returning a set of package names. The plugin collects these from all modules and installs/removes them via `transactional-update`. After changes, a reboot is required to activate the new snapshot.
