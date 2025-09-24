#!/usr/bin/env python3
"""
container2lxc - Convert Docker containers to LXC templates for Proxmox

This script extracts Docker container filesystems and creates LXC templates
compatible with Proxmox VE.
"""

import argparse
import configparser
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Dict, Optional, Tuple


class Container2LXC:
    """Main class for converting Docker containers to LXC templates."""

    def __init__(self, output_dir: str = "/tmp", proxmox_host: Optional[str] = None, force_local: bool = False):
        self.output_dir = Path(output_dir)
        self.proxmox_host = proxmox_host
        self.force_local = force_local  # Flag to force local storage even with default Proxmox
        self.config = self._load_config()
        self.logger = self._setup_logging()

    def _load_config(self) -> Dict:
        """Load configuration from ~/.container2lxc file."""
        config_path = Path.home() / ".container2lxc"
        config = {
            "default_proxmox_host": None,
            "default_output_dir": "/tmp",
            "default_template_format": "proxmox"
        }

        if config_path.exists():
            try:
                parser = configparser.ConfigParser()
                parser.read(config_path)

                if "DEFAULT" in parser:
                    section = parser["DEFAULT"]
                    config["default_proxmox_host"] = section.get("proxmox_host")
                    config["default_output_dir"] = section.get("output_dir", "/tmp")
                    config["default_template_format"] = section.get("template_format", "proxmox")

            except Exception as e:
                # If config file is malformed, use defaults and log warning
                pass

        return config

    def _setup_logging(self) -> logging.Logger:
        """Setup logging configuration."""
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(levelname)s - %(message)s'
        )
        return logging.getLogger(__name__)

    def _create_default_config(self, proxmox_host: str) -> None:
        """Create a default configuration file."""
        config_path = Path.home() / ".container2lxc"

        config = configparser.ConfigParser()
        config["DEFAULT"] = {
            "proxmox_host": proxmox_host,
            "output_dir": "/tmp",
            "template_format": "proxmox"
        }

        with open(config_path, 'w') as f:
            config.write(f)

        self.logger.info(f"Created config file: {config_path}")

    def get_effective_proxmox_host(self) -> Optional[str]:
        """Get the effective Proxmox host (explicit or from config)."""
        if self.force_local:
            return None
        return self.proxmox_host or self.config.get("default_proxmox_host")

    def get_effective_output_dir(self) -> str:
        """Get the effective output directory."""
        # If we have a proxmox host (explicit or default), use temp directory
        if self.get_effective_proxmox_host():
            return "/tmp"
        return str(self.output_dir)

    def _run_command(self, cmd: list, capture_output: bool = True) -> subprocess.CompletedProcess:
        """Run a shell command and return the result."""
        self.logger.debug(f"Running command: {' '.join(cmd)}")
        try:
            result = subprocess.run(
                cmd,
                capture_output=capture_output,
                text=True,
                check=True
            )
            return result
        except subprocess.CalledProcessError as e:
            self.logger.error(f"Command failed: {' '.join(cmd)}")
            self.logger.error(f"Error output: {e.stderr}")
            raise

    def _check_docker_available(self) -> bool:
        """Check if Docker is available and running."""
        try:
            self._run_command(["docker", "version"])
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False

    def _check_scp_available(self) -> bool:
        """Check if SCP is available for Proxmox upload."""
        try:
            self._run_command(["which", "scp"])
            return True
        except (subprocess.CalledProcessError, FileNotFoundError):
            return False

    def _is_registry_url(self, container_spec: str) -> bool:
        """Check if the container specification is a registry URL."""
        # Match registry URLs like: registry.com/image:tag, docker.io/library/nginx:latest, nginx:alpine
        registry_patterns = [
            r'^[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}/',  # Contains domain with TLD
            r'^[a-zA-Z0-9.-]+:[0-9]+/',        # Contains port number
            r'^[a-zA-Z0-9._-]+:[a-zA-Z0-9._-]+$',  # Simple image:tag format
            r'^[a-zA-Z0-9._-]+$'               # Just image name (uses latest)
        ]
        return any(re.match(pattern, container_spec) for pattern in registry_patterns)

    def _pull_container_from_registry(self, image_url: str) -> str:
        """Pull container from registry and return container ID."""
        self.logger.info(f"Pulling image from registry: {image_url}")

        # Pull the image with explicit amd64 platform to avoid ARM architecture issues
        try:
            self._run_command(["docker", "pull", "--platform", "linux/amd64", image_url])
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Failed to pull image {image_url}: {e}")

        # Create a temporary container from the image with explicit amd64 platform
        self.logger.info(f"Creating temporary container from {image_url}")
        result = self._run_command(["docker", "create", "--platform", "linux/amd64", image_url])
        container_id = result.stdout.strip()

        self.logger.info(f"Created temporary container: {container_id}")
        return container_id

    def _cleanup_temporary_container(self, container_id: str) -> None:
        """Clean up temporary container created from registry image."""
        try:
            self.logger.debug(f"Cleaning up temporary container: {container_id}")
            self._run_command(["docker", "rm", container_id])
        except subprocess.CalledProcessError:
            self.logger.warning(f"Failed to clean up container {container_id}")

    def _upload_to_proxmox(self, template_path: Path, template_name: str) -> None:
        """Upload template to Proxmox server via SCP."""
        if not self._check_scp_available():
            raise RuntimeError("SCP is not available. Cannot upload to Proxmox server.")

        proxmox_path = f"/var/lib/vz/template/cache/{template_name}.tar.gz"
        scp_target = f"{self.proxmox_host}:{proxmox_path}"

        self.logger.info(f"Uploading template to Proxmox server: {scp_target}")

        try:
            self._run_command(["scp", str(template_path), scp_target], capture_output=False)
            self.logger.info(f"Template uploaded successfully to {scp_target}")
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Failed to upload template to Proxmox: {e}")

    def _get_ssh_public_keys(self) -> Optional[str]:
        """Get SSH public keys from user's .ssh directory."""
        ssh_dir = Path.home() / ".ssh"

        if not ssh_dir.exists():
            self.logger.debug("No ~/.ssh directory found")
            return None

        # First try authorized_keys
        authorized_keys = ssh_dir / "authorized_keys"
        if authorized_keys.exists():
            try:
                keys_content = authorized_keys.read_text().strip()
                if keys_content:
                    self.logger.info("Found authorized_keys file for SSH access")
                    return keys_content
            except Exception as e:
                self.logger.debug(f"Could not read authorized_keys: {e}")

        # If no authorized_keys, collect all public keys
        pub_keys = list(ssh_dir.glob("*.pub"))
        if pub_keys:
            try:
                all_keys = []
                for pub_key in pub_keys:
                    key_content = pub_key.read_text().strip()
                    if key_content:
                        all_keys.append(key_content)

                if all_keys:
                    combined_keys = "\n".join(all_keys)
                    self.logger.info(f"Found {len(all_keys)} SSH public keys")
                    return combined_keys
            except Exception as e:
                self.logger.debug(f"Could not read public keys: {e}")

        self.logger.debug("No SSH public keys found")
        return None

    def _create_lxc_container(self, template_name: str, lxc_name: str, lxc_id: Optional[int] = None,
                             memory: int = 1024, cores: int = 1, storage: str = "local-lvm",
                             container_info: Optional[Dict] = None) -> int:
        """Create LXC container on Proxmox server via SSH."""
        if not self.get_effective_proxmox_host():
            raise RuntimeError("No Proxmox host configured for LXC creation")

        host = self.get_effective_proxmox_host()

        # If no LXC ID specified, find next available ID
        if lxc_id is None:
            try:
                result = self._run_command(["ssh", host, "pvesh get /cluster/nextid"])
                lxc_id = int(result.stdout.strip())
            except (subprocess.CalledProcessError, ValueError) as e:
                self.logger.warning(f"Could not get next ID, using 999: {e}")
                lxc_id = 999

        # Create LXC container command
        template_path = f"local:vztmpl/{template_name}.tar.gz"

        pct_cmd = [
            "ssh", host,
            "pct", "create", str(lxc_id),
            template_path,
            f"--hostname={lxc_name}",
            f"--memory={memory}",
            f"--cores={cores}",
            f"--rootfs={storage}:8",
            "--net0=name=eth0,bridge=vmbr0,ip=dhcp",
            "--unprivileged=0",
            "--onboot=0"
        ]

        # Add SSH public keys if available
        ssh_keys = self._get_ssh_public_keys()
        ssh_keys_remote = None
        if ssh_keys:
            # Create a temporary file with the SSH keys for Proxmox
            import tempfile
            with tempfile.NamedTemporaryFile(mode='w', delete=False, suffix='.pub') as f:
                f.write(ssh_keys)
                ssh_keys_file = f.name

            try:
                # Copy the SSH keys file to Proxmox host and use it
                ssh_keys_remote = f"/tmp/ssh_keys_{lxc_id}.pub"
                self._run_command(["scp", ssh_keys_file, f"{host}:{ssh_keys_remote}"])
                pct_cmd.append(f"--ssh-public-keys={ssh_keys_remote}")
                self.logger.info(f"Added SSH public keys to LXC container {lxc_id}")
            except Exception as e:
                self.logger.warning(f"Failed to copy SSH keys to Proxmox: {e}")
                ssh_keys_remote = None  # Don't try to clean up if copy failed
            finally:
                # Clean up local temp file
                try:
                    import os
                    os.unlink(ssh_keys_file)
                except:
                    pass

        self.logger.info(f"Creating LXC container {lxc_id} ({lxc_name}) from template {template_name}")
        try:
            result = self._run_command(pct_cmd, capture_output=False)
            self.logger.info(f"LXC container {lxc_id} ({lxc_name}) created successfully")

            # Install proper LXC init system
            if container_info and not self._install_lxc_init(host, lxc_id, container_info):
                self.logger.warning("Failed to install LXC init system, container may not start properly")
            elif not container_info:
                self.logger.warning("No container info available, skipping LXC init system installation")

            return lxc_id
        except subprocess.CalledProcessError as e:
            raise RuntimeError(f"Failed to create LXC container: {e}")
        finally:
            # Clean up remote SSH keys file
            if ssh_keys_remote:
                try:
                    self._run_command(["ssh", host, "rm", "-f", ssh_keys_remote])
                    self.logger.debug(f"Cleaned up remote SSH keys file: {ssh_keys_remote}")
                except:
                    pass


    def _start_lxc_container(self, lxc_id: int) -> bool:
        """Start LXC container on Proxmox server via SSH.

        Returns:
            bool: True if container started successfully, False otherwise
        """
        if not self.get_effective_proxmox_host():
            raise RuntimeError("No Proxmox host configured for LXC operations")

        host = self.get_effective_proxmox_host()

        self.logger.info(f"Starting LXC container {lxc_id}")

        try:
            self._run_command(["ssh", host, "pct", "start", str(lxc_id)], capture_output=False)
            self.logger.info(f"LXC container {lxc_id} started successfully")
            return True
        except subprocess.CalledProcessError as e:
            self.logger.error(f"Failed to start LXC container {lxc_id}: {e}")
            self.logger.info(f"Container {lxc_id} was created but failed to start. You can:")
            self.logger.info(f"1. Try starting it manually: ssh {host} 'pct start {lxc_id}'")
            self.logger.info(f"2. Check container config: ssh {host} 'pct config {lxc_id}'")
            self.logger.info(f"3. Check container logs: ssh {host} 'journalctl -u pve-container@{lxc_id}'")
            return False

    def _get_container_info(self, container_id: str) -> Dict:
        """Get container information from Docker."""
        result = self._run_command(["docker", "inspect", container_id])
        container_info = json.loads(result.stdout)[0]
        return container_info

    def _export_container_filesystem(self, container_id: str, output_path: Path) -> None:
        """Export container filesystem as tar archive."""
        self.logger.info(f"Exporting container {container_id} filesystem...")

        with open(output_path, 'wb') as f:
            process = subprocess.Popen(
                ["docker", "export", container_id],
                stdout=f,
                stderr=subprocess.PIPE
            )
            _, stderr = process.communicate()

            if process.returncode != 0:
                raise subprocess.CalledProcessError(
                    process.returncode,
                    ["docker", "export", container_id],
                    stderr=stderr.decode()
                )

    def _create_lxc_config(self, container_info: Dict, template_name: str) -> str:
        """Create LXC configuration content."""
        config = container_info.get("Config", {})
        network_settings = container_info.get("NetworkSettings", {})

        lxc_config = f"""# LXC template configuration for {template_name}
# Generated by container2lxc

lxc.include = /usr/share/lxc/config/common.conf
lxc.include = /usr/share/lxc/config/userns.conf

# Container identification
lxc.uts.name = {template_name}
lxc.arch = linux64

# Network configuration
lxc.net.0.type = veth
lxc.net.0.link = lxcbr0
lxc.net.0.flags = up
lxc.net.0.hwaddr = 00:16:3e:xx:xx:xx

# Filesystem
lxc.rootfs.path = dir:/var/lib/lxc/{template_name}/rootfs
lxc.rootfs.options = nodev,relatime

# Security
lxc.cap.drop = sys_module mac_admin mac_override sys_time

# Resource limits
lxc.cgroup2.memory.max = 1G
lxc.cgroup2.cpu.max = 100000 100000

# Console
lxc.console.size = 1024000
lxc.console.logfile = /var/lib/lxc/{template_name}/console.log
"""

        # Add environment variables if present
        env_vars = config.get("Env", [])
        if env_vars:
            lxc_config += "\n# Environment variables\n"
            for env_var in env_vars:
                if "=" in env_var:
                    key, value = env_var.split("=", 1)
                    lxc_config += f"lxc.environment = {key}={value}\n"

        # Add working directory if present
        working_dir = config.get("WorkingDir")
        if working_dir:
            lxc_config += f"\n# Working directory\nlxc.init.cwd = {working_dir}\n"

        return lxc_config

    def _create_proxmox_template_config(self, container_info: Dict, template_name: str) -> str:
        """Create Proxmox-compatible template configuration."""
        config = container_info.get("Config", {})

        # Extract relevant information
        architecture = "amd64"  # Default, could be enhanced to detect actual arch
        description = f"LXC template converted from Docker container"
        os_type = "unmanaged"  # Since we're converting from Docker

        # Create template configuration
        template_config = {
            "arch": architecture,
            "cmode": "tty",
            "console": 1,
            "cores": 1,
            "cpulimit": 1,
            "cpuunits": 1024,
            "description": description,
            "features": "nesting=1",
            "hostname": template_name,
            "memory": 1024,
            "mp0": f"/var/lib/lxc/{template_name}/rootfs,mp=/",
            "net0": "name=eth0,bridge=vmbr0,hwaddr=auto,type=veth",
            "ostype": os_type,
            "rootfs": f"local:vztmpl/{template_name}.tar.gz",
            "swap": 512,
            "template": 1,
            "unprivileged": 1
        }

        # Convert to Proxmox format
        config_lines = []
        for key, value in template_config.items():
            config_lines.append(f"{key}: {value}")

        return "\n".join(config_lines)

    def _extract_docker_command(self, container_info: Dict) -> str:
        """Extract Docker Entrypoint and CMD to create proper init command."""
        config = container_info.get("Config", {})

        entrypoint = config.get("Entrypoint", []) or []
        cmd = config.get("Cmd", []) or []

        # Build the complete command
        full_command = []

        if entrypoint:
            full_command.extend(entrypoint)

        if cmd:
            full_command.extend(cmd)

        if not full_command:
            self.logger.info("No Entrypoint or CMD found, using sleep infinity as fallback")
            return "exec sleep infinity"

        # For multi-line bash script embedding, we don't need to pre-escape individual parts
        # The parts will be properly joined and executed within the bash script context
        command_str = " ".join(full_command)
        self.logger.info(f"Docker command: {full_command} -> {command_str}")

        # For containers with CMD/Entrypoint, run the command and ensure container stays running
        # This ensures the container stays running even if the main process exits
        self.logger.info("Adding forever sleep to keep container running after Docker command")
        return f"""{{
    # Start the Docker command in background
    ( {command_str} ) &
    DOCKER_PID=$!

    # Function to clean up on exit
    cleanup() {{
        echo "Cleaning up processes..."
        kill $DOCKER_PID 2>/dev/null || true
        exit 0
    }}

    # Set up signal handlers
    trap cleanup TERM INT

    # Keep container alive with sleep infinity
    sleep infinity &
    SLEEP_PID=$!

    # Wait for either process to exit
    wait
}}"""

    def _install_lxc_init(self, host: str, lxc_id: int, container_info: Dict) -> bool:
        """Install appropriate init system based on container type."""
        try:
            self.logger.info(f"Installing init system in container {lxc_id}")

            # Extract Docker command first
            docker_command = self._extract_docker_command(container_info)

            # Mount the container
            mount_cmd = ["ssh", host, "pct", "mount", str(lxc_id)]
            self._run_command(mount_cmd)

            # Detect if this is a RHEL/UBI system first
            config = container_info.get("Config", {})
            image = config.get("Image", "")
            is_rhel = False

            # Check image name first
            if "ubi" in image.lower() or "rhel" in image.lower() or "registry.access.redhat.com" in image.lower():
                is_rhel = True
            else:
                # Check /etc/os-release in the mounted container
                os_release_check = [
                    "ssh", host,
                    f"test -f /var/lib/lxc/{lxc_id}/rootfs/etc/os-release && grep -q 'ID=rhel' /var/lib/lxc/{lxc_id}/rootfs/etc/os-release"
                ]
                try:
                    self._run_command(os_release_check)
                    is_rhel = True
                except subprocess.CalledProcessError:
                    pass

            # Detect if this is a busybox-based system (like Alpine)
            busybox_check = [
                "ssh", host,
                f"test -f /var/lib/lxc/{lxc_id}/rootfs/bin/busybox"
            ]

            try:
                self._run_command(busybox_check)
                use_busybox = True
                self.logger.info("Detected busybox system, using busybox init")
            except subprocess.CalledProcessError:
                use_busybox = False
                # Check for systemd in RHEL systems
                has_systemd = False
                if is_rhel:
                    systemd_check = [
                        "ssh", host,
                        f"test -f /var/lib/lxc/{lxc_id}/rootfs/usr/lib/systemd/systemd"
                    ]
                    try:
                        self._run_command(systemd_check)
                        has_systemd = True
                        self.logger.info("RHEL/UBI system with systemd detected, preserving systemd")
                    except subprocess.CalledProcessError:
                        self.logger.info("RHEL/UBI system detected, using ubi-init")
                else:
                    self.logger.info("Standard Linux system detected, using dumb-init")

            if use_busybox:
                # Fix broken symlinks in busybox systems
                fix_symlinks_cmd = [
                    "ssh", host,
                    f"cd /var/lib/lxc/{lxc_id}/rootfs/bin && "
                    f"for link in $(find . -type l -exec readlink {{}} \\; | grep '^\\./' | head -10); do "
                    f"target=$(basename ${{link}}); "
                    f"for file in $(find . -lname '*${{target}}'); do "
                    f"ln -sf busybox ${{file}}; done; done"
                ]
                self._run_command(fix_symlinks_cmd)

                # Set up busybox init
                setup_busybox_init = [
                    "ssh", host,
                    f"rm -f /var/lib/lxc/{lxc_id}/rootfs/sbin/init && "
                    f"ln -s /bin/busybox /var/lib/lxc/{lxc_id}/rootfs/sbin/init"
                ]
                self._run_command(setup_busybox_init)

                # Create inittab for busybox init
                inittab_cmd = [
                    "ssh", host,
                    f"""cat > /var/lib/lxc/{lxc_id}/rootfs/etc/inittab << 'EOF'
# Busybox inittab for container

# Create essential directories
::sysinit:/bin/mkdir -p /run /var/run /tmp /var/log /dev/pts /dev/shm

# Execute Docker command as respawn service
::respawn:{' '.join(container_info.get('Config', {}).get('Entrypoint', []) + container_info.get('Config', {}).get('Cmd', []))}

# Keep container alive
::respawn:/bin/sleep 30
EOF"""
                ]
                self._run_command(inittab_cmd)

            else:
                if has_systemd:
                    # For systemd-based containers, don't replace the init system
                    self.logger.info("Preserving systemd init system, no custom init script needed")
                    # systemd should already be set up correctly from the template
                elif is_rhel:
                    # Create init script that uses ubi-init (already installed in template)
                    init_script_cmd = [
                        "ssh", host,
                        f"""cat > /var/lib/lxc/{lxc_id}/rootfs/sbin/init << 'EOF'
#!/bin/bash
# Init script using ubi-init for RHEL/UBI containers

# Create essential directories
mkdir -p /run /var/run /tmp /var/tmp /var/log /dev/shm

# Use ubi-init if available, otherwise run directly
if [ -f /usr/bin/ubi-init ] && [ -x /usr/bin/ubi-init ]; then
    exec /usr/bin/ubi-init -- /bin/bash -c '{docker_command}'
else
    # Fallback: run without ubi-init
    exec /bin/bash -c '{docker_command}'
fi
EOF"""
                    ]
                    self._run_command(init_script_cmd)
                else:
                    # Install dumb-init for other non-busybox systems
                    check_dumb_init = [
                        "ssh", host,
                        f"test -f /var/lib/lxc/{lxc_id}/rootfs/usr/bin/dumb-init || ("
                        f"wget -O /var/lib/lxc/{lxc_id}/rootfs/usr/bin/dumb-init https://github.com/Yelp/dumb-init/releases/download/v1.2.5/dumb-init_1.2.5_x86_64 && "
                        f"chmod +x /var/lib/lxc/{lxc_id}/rootfs/usr/bin/dumb-init)"
                    ]
                    self._run_command(check_dumb_init)

                    # Create init script that uses dumb-init
                    init_script_cmd = [
                        "ssh", host,
                        f"""cat > /var/lib/lxc/{lxc_id}/rootfs/sbin/init << 'EOF'
#!/bin/bash
# Init script using dumb-init for proper signal handling

# Create essential directories
mkdir -p /run /var/run /tmp /var/tmp /var/log /dev/shm

# Use dumb-init to handle signals and run Docker command
exec /usr/bin/dumb-init -- /bin/bash -c '{docker_command}'
EOF"""
                    ]
                    self._run_command(init_script_cmd)

                # Make init script executable
                chmod_init_cmd = [
                    "ssh", host,
                    f"chmod +x /var/lib/lxc/{lxc_id}/rootfs/sbin/init"
                ]
                self._run_command(chmod_init_cmd)

            # Unmount the container
            unmount_cmd = ["ssh", host, "pct", "unmount", str(lxc_id)]
            self._run_command(unmount_cmd)

            if use_busybox:
                init_type = "busybox init"
            elif has_systemd:
                init_type = "systemd"
            elif is_rhel:
                init_type = "ubi-init"
            else:
                init_type = "dumb-init"
            self.logger.info(f"{init_type} system installed successfully in container {lxc_id}")
            return True

        except Exception as e:
            self.logger.error(f"Failed to install init system: {e}")
            return False

    def _preserve_security_context(self, container_info: Dict) -> Dict:
        """Extract and preserve security context from Docker container."""
        security_context = {}

        # Extract security-related settings from Docker container
        host_config = container_info.get("HostConfig", {})
        config = container_info.get("Config", {})

        # Preserve user and group settings
        user = config.get("User", "")
        if user:
            security_context["user"] = user

        # Preserve capabilities
        cap_add = host_config.get("CapAdd", [])
        cap_drop = host_config.get("CapDrop", [])
        if cap_add:
            security_context["cap_add"] = cap_add
        if cap_drop:
            security_context["cap_drop"] = cap_drop

        # Preserve security options
        security_opt = host_config.get("SecurityOpt", [])
        if security_opt:
            security_context["security_opt"] = security_opt

        # Preserve privileged mode
        privileged = host_config.get("Privileged", False)
        security_context["privileged"] = privileged

        # Preserve AppArmor profile
        apparmor_profile = container_info.get("AppArmorProfile", "")
        if apparmor_profile:
            security_context["apparmor_profile"] = apparmor_profile

        # Preserve SELinux context
        mount_label = container_info.get("MountLabel", "")
        process_label = container_info.get("ProcessLabel", "")
        if mount_label:
            security_context["mount_label"] = mount_label
        if process_label:
            security_context["process_label"] = process_label

        self.logger.info(f"Preserved security context: {security_context}")
        return security_context

    def _ensure_essential_files(self, rootfs_dir: Path, container_info: Dict, template_name: str) -> None:
        """Ensure essential files are present for LXC container startup."""
        self.logger.info("Ensuring essential files for LXC container...")

        # Ensure /etc/os-release exists
        etc_dir = rootfs_dir / "etc"
        etc_dir.mkdir(exist_ok=True)

        os_release_path = etc_dir / "os-release"

        # Always check and ensure /etc/os-release has proper content
        needs_os_release = True
        # Initialize variables outside the conditional block
        os_id = "ubuntu"  # Default
        os_name = "Ubuntu"
        version_id = "20.04.6 LTS (Focal Fossa)"
        version_codename = "focal"

        if os_release_path.exists():
            try:
                existing_content = os_release_path.read_text()
                # Check if it has the essential fields for LXC
                if 'ID=' in existing_content and 'VERSION_ID=' in existing_content:
                    self.logger.info("Found existing /etc/os-release file")
                    needs_os_release = False
                    # Extract OS ID from existing file for symlink fixing
                    for line in existing_content.split('\n'):
                        if line.startswith('ID='):
                            os_id = line.split('=', 1)[1].strip('"\'')
                            break
                else:
                    self.logger.info("Existing /etc/os-release file is incomplete, replacing")
            except Exception:
                self.logger.info("Could not read existing /etc/os-release, creating new one")

        if needs_os_release:
            self.logger.info("Creating/updating /etc/os-release file")
            # Try to detect OS from container config or use defaults
            config = container_info.get("Config", {})
            image = config.get("Image", "")

            # Try to determine OS from image name
            os_id = "ubuntu"  # Default
            os_name = "Ubuntu"
            version_id = "20.04.6 LTS (Focal Fossa)"
            version_codename = "focal"

            if "ubuntu" in image.lower():
                os_id = "ubuntu"
                os_name = "Ubuntu"
                version_codename = "focal"
                if "20.04" in image:
                    version_id = "20.04.6 LTS (Focal Fossa)"
                elif "18.04" in image:
                    version_id = "18.04.6 LTS (Bionic Beaver)"
                    version_codename = "bionic"
                elif "22.04" in image:
                    version_id = "22.04.3 LTS (Jammy Jellyfish)"
                    version_codename = "jammy"
            elif "debian" in image.lower():
                os_id = "debian"
                os_name = "Debian GNU/Linux"
                version_id = "11"
                version_codename = "bullseye"
            elif "centos" in image.lower():
                os_id = "centos"
                os_name = "CentOS Linux"
                version_id = "8"
                version_codename = "centos"
            elif "alpine" in image.lower():
                os_id = "alpine"
                os_name = "Alpine Linux"
                version_id = "3.16"
                version_codename = "alpine"
            elif "ubi" in image.lower() or "rhel" in image.lower() or "registry.access.redhat.com" in image.lower():
                os_id = "rhel"
                os_name = "Red Hat Enterprise Linux"
                version_id = "9.0"
                version_codename = "rhel"
                if "ubi9" in image.lower() or "rhel9" in image.lower():
                    version_id = "9.0"
                elif "ubi8" in image.lower() or "rhel8" in image.lower():
                    version_id = "8.0"

            # Set ID_LIKE and other OS-specific fields
            if os_id == "rhel":
                id_like = "fedora"
                home_url = "https://www.redhat.com/"
                support_url = "https://access.redhat.com/"
                bug_report_url = "https://bugzilla.redhat.com/"
                privacy_url = "https://www.redhat.com/legal/privacy-statement"
                ubuntu_codename = ""
            elif os_id in ["centos"]:
                id_like = "rhel fedora"
                home_url = f"https://www.{os_id}.org/"
                support_url = f"https://help.{os_id}.org/"
                bug_report_url = f"https://bugs.{os_id}.org/"
                privacy_url = f"https://www.{os_id}.org/legal/privacy-statement"
                ubuntu_codename = ""
            elif os_id == "alpine":
                id_like = ""
                home_url = f"https://www.alpinelinux.org/"
                support_url = f"https://alpinelinux.org/support/"
                bug_report_url = f"https://bugs.alpinelinux.org/"
                privacy_url = f"https://alpinelinux.org/legal/privacy-statement"
                ubuntu_codename = ""
            else:
                # Default for Ubuntu/Debian-like systems
                id_like = "debian"
                home_url = f"https://www.{os_id}.com/"
                support_url = f"https://help.{os_id}.com/"
                bug_report_url = f"https://bugs.launchpad.net/{os_id}/"
                privacy_url = f"https://www.{os_id}.com/legal/terms-and-policies/privacy-policy"
                ubuntu_codename = f"UBUNTU_CODENAME={version_codename}"

            os_release_content = f"""NAME="{os_name}"
VERSION="{version_id}"
ID={os_id}
{f'ID_LIKE={id_like}' if id_like else ''}
PRETTY_NAME="{os_name} {version_id}"
VERSION_ID="{version_id.split()[0]}"
HOME_URL="{home_url}"
SUPPORT_URL="{support_url}"
BUG_REPORT_URL="{bug_report_url}"
PRIVACY_POLICY_URL="{privacy_url}"
VERSION_CODENAME={version_codename}
{ubuntu_codename}
"""
            os_release_path.write_text(os_release_content)
            # Ensure the file has proper permissions
            os_release_path.chmod(0o644)

        # Ensure /etc/hostname exists
        hostname_path = etc_dir / "hostname"
        if not hostname_path.exists():
            hostname = container_info.get("Config", {}).get("Hostname", "container")
            hostname_path.write_text(f"{hostname}\n")
            hostname_path.chmod(0o644)
            self.logger.info(f"Created /etc/hostname with: {hostname}")

        # Ensure /etc/hosts exists
        hosts_path = etc_dir / "hosts"
        if not hosts_path.exists():
            hostname = container_info.get("Config", {}).get("Hostname", "container")
            hosts_content = f"""127.0.0.1	localhost
127.0.1.1	{hostname}

# The following lines are desirable for IPv6 capable hosts
::1     ip6-localhost ip6-loopback
fe00::0 ip6-localnet
ff00::0 ip6-mcastprefix
ff02::1 ip6-allnodes
ff02::2 ip6-allrouters
"""
            hosts_path.write_text(hosts_content)
            hosts_path.chmod(0o644)
            self.logger.info("Created /etc/hosts")

        # Ensure /etc/resolv.conf exists
        resolv_path = etc_dir / "resolv.conf"
        if not resolv_path.exists():
            resolv_content = """nameserver 8.8.8.8
nameserver 8.8.4.4
"""
            resolv_path.write_text(resolv_content)
            resolv_path.chmod(0o644)
            self.logger.info("Created /etc/resolv.conf")

        # Ensure init system compatibility - create systemd directory structure
        lib_dir = rootfs_dir / "lib"
        lib_dir.mkdir(exist_ok=True)
        systemd_dir = lib_dir / "systemd"
        systemd_dir.mkdir(exist_ok=True)

        # Create systemd service directory
        system_dir = systemd_dir / "system"
        system_dir.mkdir(exist_ok=True)

        # Create systemd network directory (required for Proxmox networking setup)
        systemd_network_dir = systemd_dir / "network"
        systemd_network_dir.mkdir(exist_ok=True)

        # Create /etc/systemd directory structure
        etc_systemd_dir = etc_dir / "systemd"
        etc_systemd_dir.mkdir(exist_ok=True)
        etc_systemd_network_dir = etc_systemd_dir / "network"
        etc_systemd_network_dir.mkdir(exist_ok=True)

        # Create /run/systemd directory (needed for runtime systemd operations)
        run_dir = rootfs_dir / "run"
        run_dir.mkdir(exist_ok=True)
        run_systemd_dir = run_dir / "systemd"
        run_systemd_dir.mkdir(exist_ok=True)

        # Create network configuration directory for Proxmox (especially needed for Debian/Ubuntu)
        network_dir = etc_dir / "network"
        network_dir.mkdir(exist_ok=True)

        # Create basic network interfaces file for Proxmox compatibility
        interfaces_path = network_dir / "interfaces"
        if not interfaces_path.exists():
            interfaces_content = """# network interface settings; autogenerated
# Please do NOT modify this file directly, unless you know what
# you're doing.
#
# If you want to manage parts of the network configuration manually,
# please utilize the 'source' or 'source-directory' directives to do
# so.
# PVE will preserve these directives, but will NOT read its network
# configuration from sourced files, so do not attempt to move any of
# the PVE managed interfaces into external files!

auto lo
iface lo inet loopback

auto eth0
iface eth0 inet dhcp
"""
            interfaces_path.write_text(interfaces_content)
            self.logger.info("Created /etc/network/interfaces for Proxmox compatibility")

        # Create additional files that Proxmox might expect
        lsb_release_path = etc_dir / "lsb-release"
        if not lsb_release_path.exists():
            # Create a basic lsb-release file based on detected OS
            config = container_info.get("Config", {})
            image = config.get("Image", "")

            # Try to determine distribution info
            if "ubuntu" in image.lower():
                lsb_content = """DISTRIB_ID=Ubuntu
DISTRIB_RELEASE=20.04
DISTRIB_CODENAME=focal
DISTRIB_DESCRIPTION="Ubuntu 20.04 LTS"
"""
            elif "debian" in image.lower():
                lsb_content = """DISTRIB_ID=Debian
DISTRIB_RELEASE=11
DISTRIB_CODENAME=bullseye
DISTRIB_DESCRIPTION="Debian GNU/Linux 11 (bullseye)"
"""
            elif "ubi" in image.lower() or "rhel" in image.lower() or "registry.access.redhat.com" in image.lower():
                if "ubi9" in image.lower() or "rhel9" in image.lower():
                    lsb_content = """DISTRIB_ID=RHEL
DISTRIB_RELEASE=9.0
DISTRIB_CODENAME=rhel9
DISTRIB_DESCRIPTION="Red Hat Enterprise Linux 9.0 (UBI)"
"""
                elif "ubi8" in image.lower() or "rhel8" in image.lower():
                    lsb_content = """DISTRIB_ID=RHEL
DISTRIB_RELEASE=8.0
DISTRIB_CODENAME=rhel8
DISTRIB_DESCRIPTION="Red Hat Enterprise Linux 8.0 (UBI)"
"""
                else:
                    lsb_content = """DISTRIB_ID=RHEL
DISTRIB_RELEASE=9.0
DISTRIB_CODENAME=rhel9
DISTRIB_DESCRIPTION="Red Hat Enterprise Linux 9.0 (UBI)"
"""
            elif "alpine" in image.lower() or "busybox" in image.lower():
                lsb_content = """DISTRIB_ID=Ubuntu
DISTRIB_RELEASE=20.04
DISTRIB_CODENAME=focal
DISTRIB_DESCRIPTION="Ubuntu 20.04 LTS (Container)"
"""
            else:
                # Generic fallback - use Ubuntu as it's widely supported
                lsb_content = """DISTRIB_ID=Ubuntu
DISTRIB_RELEASE=20.04
DISTRIB_CODENAME=focal
DISTRIB_DESCRIPTION="Ubuntu 20.04 LTS (Container)"
"""

            lsb_release_path.write_text(lsb_content)
            self.logger.info("Created /etc/lsb-release for Proxmox compatibility")

        # Ensure /var directories exist
        var_dir = rootfs_dir / "var"
        var_dir.mkdir(exist_ok=True)
        for subdir in ["log", "tmp", "lib", "cache"]:
            (var_dir / subdir).mkdir(exist_ok=True)

        # Ensure /run and /tmp directories exist with proper permissions
        for dirname in ["run", "tmp"]:
            dir_path = rootfs_dir / dirname
            dir_path.mkdir(exist_ok=True)
            # Set sticky bit for /tmp
            if dirname == "tmp":
                dir_path.chmod(0o1777)

        # Create a minimal init script for the container
        sbin_dir = rootfs_dir / "sbin"
        sbin_dir.mkdir(exist_ok=True)

        # Always setup the init system for containers
        self.logger.info("Installing LXC init system")
        self._setup_init_system_in_template(rootfs_dir, container_info)

        # Ensure bash exists and is executable
        bin_dir = rootfs_dir / "bin"
        bash_path = bin_dir / "bash"
        if bash_path.exists():
            bash_path.chmod(0o755)

        # Create /dev directory if it doesn't exist
        dev_dir = rootfs_dir / "dev"
        dev_dir.mkdir(exist_ok=True)

        # Ensure /proc and /sys directories exist
        for dirname in ["proc", "sys"]:
            dir_path = rootfs_dir / dirname
            dir_path.mkdir(exist_ok=True)

        # Fix common broken symlinks in RHEL/UBI containers
        if os_id == "rhel":
            self._fix_rhel_symlinks(rootfs_dir)

        self.logger.info("Essential files and directories created successfully")

    def _fix_broken_symlinks(self, rootfs_dir: Path) -> None:
        """Fix broken symlinks commonly found in containers after tar extraction."""
        try:
            bin_dir = rootfs_dir / "bin"
            if not bin_dir.exists():
                # Still try Ubuntu symlink fixes even if /bin doesn't exist
                ubuntu_fixed = self._fix_ubuntu_symlinks(rootfs_dir)
                if ubuntu_fixed > 0:
                    self.logger.info(f"Fixed {ubuntu_fixed} broken symlinks")
                return

            # Initialize counter
            fixed_count = 0

            # Check if this is a busybox system and fix busybox-specific symlinks
            busybox_path = bin_dir / "busybox"
            if busybox_path.exists():
                self.logger.info("Fixing broken symlinks in busybox system")

                # Fix all symlinks in /bin directory
                for item in bin_dir.iterdir():
                    if item.is_symlink():
                        try:
                            link_target = str(item.readlink())

                            # Check if symlink is broken and points to busybox variations
                            if ('./bin/busybox' in link_target or
                                link_target.startswith('./bin/') or
                                link_target == './busybox' or
                                'busybox' in link_target and not item.resolve().exists()):

                                # Remove the broken symlink
                                item.unlink()

                                # Create correct symlink to busybox
                                item.symlink_to('busybox')
                                fixed_count += 1
                                self.logger.debug(f"Fixed symlink: {item.name} -> busybox (was: {link_target})")

                        except (OSError, RuntimeError) as e:
                            # Skip symlinks we can't process
                            self.logger.debug(f"Skipping symlink {item.name}: {e}")
                            continue

            # Also check other common directories for broken symlinks
            for dir_name in ["sbin", "usr/bin", "usr/sbin"]:
                dir_path = rootfs_dir / dir_name
                if dir_path.exists():
                    for item in dir_path.iterdir():
                        if item.is_symlink():
                            try:
                                link_target = str(item.readlink())
                                if ('./bin/busybox' in link_target or
                                    link_target.startswith('../bin/busybox') or
                                    'bin/busybox' in link_target):

                                    item.unlink()
                                    # Create relative path to busybox from this location
                                    if dir_name == "sbin":
                                        item.symlink_to('../bin/busybox')
                                    elif "usr/" in dir_name:
                                        item.symlink_to('../../bin/busybox')
                                    else:
                                        item.symlink_to('/bin/busybox')
                                    fixed_count += 1

                            except (OSError, RuntimeError):
                                continue

            # Fix Ubuntu/Debian dynamic linker and other system symlinks
            ubuntu_fixed = self._fix_ubuntu_symlinks(rootfs_dir)
            fixed_count += ubuntu_fixed

            if fixed_count > 0:
                self.logger.info(f"Fixed {fixed_count} broken symlinks")
            else:
                self.logger.debug("No broken symlinks found to fix")

        except Exception as e:
            self.logger.error(f"Failed to fix broken symlinks: {e}")

    def _fix_ownership(self, rootfs_dir: Path) -> None:
        """Fix file ownership for unprivileged LXC containers.

        Docker containers extracted with tar often have high UIDs (like 100000)
        which don't work in unprivileged LXC containers. This method recursively
        changes ownership to root:root (0:0) to ensure proper execution.
        """
        try:
            import os
            self.logger.info("Fixing file ownership for unprivileged LXC containers...")

            fixed_count = 0
            # Walk through all files and directories
            for root, dirs, files in os.walk(rootfs_dir):
                # Fix directory ownership
                for dir_name in dirs:
                    dir_path = os.path.join(root, dir_name)
                    try:
                        current_stat = os.stat(dir_path)
                        if current_stat.st_uid != 0 or current_stat.st_gid != 0:
                            os.chown(dir_path, 0, 0)
                            fixed_count += 1
                    except (OSError, PermissionError) as e:
                        self.logger.debug(f"Could not fix ownership for directory {dir_path}: {e}")

                # Fix file ownership
                for file_name in files:
                    file_path = os.path.join(root, file_name)
                    try:
                        current_stat = os.lstat(file_path)  # Use lstat to handle symlinks
                        if current_stat.st_uid != 0 or current_stat.st_gid != 0:
                            os.lchown(file_path, 0, 0)  # Use lchown for symlinks
                            fixed_count += 1
                    except (OSError, PermissionError) as e:
                        self.logger.debug(f"Could not fix ownership for file {file_path}: {e}")

            if fixed_count > 0:
                self.logger.info(f"Fixed ownership for {fixed_count} files and directories")
            else:
                self.logger.debug("No ownership fixes needed")

        except Exception as e:
            self.logger.error(f"Failed to fix file ownership: {e}")

    def _fix_ubuntu_symlinks(self, rootfs_dir: Path) -> int:
        """Fix Ubuntu/Debian specific broken symlinks, especially dynamic linker.

        Ubuntu containers often have broken symlinks for the dynamic linker
        (/lib64/ld-linux-x86-64.so.2) and other system libraries that prevent
        execution of binaries. This method fixes these common issues.
        """
        fixed_count = 0
        try:
            # Fix broken dynamic linker symlink (critical for binary execution)
            lib64_dir = rootfs_dir / "lib64"
            if lib64_dir.exists():
                ld_symlink = lib64_dir / "ld-linux-x86-64.so.2"
                if ld_symlink.is_symlink():
                    try:
                        link_target = str(ld_symlink.readlink())
                        # Check if it's a broken relative symlink starting with "./"
                        if link_target.startswith('./'):
                            # Convert relative path to absolute path from root
                            # "./lib/x86_64-linux-gnu/ld-2.31.so" becomes "/lib/x86_64-linux-gnu/ld-2.31.so"
                            # "./lib/x86_64-linux-gnu/ld-linux-x86-64.so.2" becomes "/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2"
                            new_target = link_target[1:]  # Remove leading '.' -> "/lib/x86_64-linux-gnu/..."
                            target_file = rootfs_dir / new_target.lstrip('/')

                            # Only fix if target actually exists
                            if target_file.exists():
                                ld_symlink.unlink()
                                ld_symlink.symlink_to(new_target)
                                fixed_count += 1
                                self.logger.info(f"Fixed dynamic linker symlink: /lib64/ld-linux-x86-64.so.2 -> {new_target}")

                        # Also handle case where symlink doesn't resolve (exists but broken)
                        elif not ld_symlink.resolve().exists():
                            # Try common locations for the dynamic linker
                            possible_targets = [
                                "/lib/x86_64-linux-gnu/ld-2.31.so",
                                "/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2",  # nginx:latest pattern
                                "/lib64/ld-2.31.so",
                                "/usr/lib/x86_64-linux-gnu/ld-2.31.so"
                            ]
                            for possible_target in possible_targets:
                                target_file = rootfs_dir / possible_target.lstrip('/')
                                if target_file.exists():
                                    ld_symlink.unlink()
                                    ld_symlink.symlink_to(possible_target)
                                    fixed_count += 1
                                    self.logger.info(f"Fixed broken dynamic linker symlink: /lib64/ld-linux-x86-64.so.2 -> {possible_target}")
                                    break
                    except (OSError, RuntimeError) as e:
                        self.logger.debug(f"Could not fix dynamic linker symlink: {e}")

            # Fix other common broken symlinks in Ubuntu systems
            common_broken_symlinks = [
                # Check /var/run -> ./run (creates circular reference)
                ("var", "run", "./run", "/run"),
                # Other common patterns
                ("usr/lib64", "ld-linux-x86-64.so.2", "./", "../lib/x86_64-linux-gnu/ld-2.31.so"),
                ("lib", "cpp", "./", "/usr/bin/cpp"),
                ("usr/lib", "cpp", "./", "../../bin/cpp"),
            ]

            for dir_name, symlink_name, pattern, suggested_target in common_broken_symlinks:
                dir_path = rootfs_dir / dir_name
                if dir_path.exists():
                    symlink_path = dir_path / symlink_name
                    if symlink_path.is_symlink():
                        try:
                            link_target = str(symlink_path.readlink())
                            # Fix if it matches pattern OR creates circular reference
                            is_circular = False
                            try:
                                # Check if symlink creates circular reference
                                symlink_path.resolve()
                            except (OSError, RuntimeError):
                                is_circular = True

                            if (link_target.startswith(pattern) or is_circular):
                                # Try to fix with suggested target if it exists
                                suggested_path = rootfs_dir / suggested_target.lstrip('/')
                                if suggested_path.exists():
                                    symlink_path.unlink()
                                    symlink_path.symlink_to(suggested_target)
                                    fixed_count += 1
                                    self.logger.info(f"Fixed broken symlink: {dir_name}/{symlink_name} -> {suggested_target}")
                        except (OSError, RuntimeError) as e:
                            self.logger.debug(f"Could not fix symlink {dir_name}/{symlink_name}: {e}")

        except Exception as e:
            self.logger.debug(f"Error in Ubuntu symlink fixing: {e}")

        return fixed_count

    def _fix_rhel_symlinks(self, rootfs_dir: Path) -> None:
        """Fix common broken symlinks in RHEL/UBI containers."""
        try:
            fixed_count = 0
            self.logger.info("Fixing RHEL/UBI broken symlinks...")

            # Debug: List what's actually in the filesystem
            python_site_packages = rootfs_dir / "usr/lib/python3.9/site-packages"
            self.logger.info(f"Python site-packages directory exists: {python_site_packages.exists()}")
            if python_site_packages.exists():
                urllib3_dir = python_site_packages / "urllib3"
                self.logger.info(f"urllib3 directory exists: {urllib3_dir.exists()}")
                if urllib3_dir.exists():
                    packages_dir = urllib3_dir / "packages"
                    self.logger.info(f"urllib3/packages directory exists: {packages_dir.exists()}")
                    if packages_dir.exists():
                        # List all files in the packages directory
                        package_files = list(packages_dir.iterdir())
                        self.logger.info(f"Files in urllib3/packages: {[f.name for f in package_files]}")
                        six_file = packages_dir / "six.py"
                        six_exists = six_file.exists()
                        six_is_symlink = six_file.is_symlink()  # This should work regardless of exists()
                        self.logger.info(f"six.py exists: {six_exists}, is_symlink: {six_is_symlink}")
                        if six_is_symlink:
                            try:
                                link_target = str(six_file.readlink())
                                self.logger.info(f"six.py symlink target: {link_target}")
                            except Exception as e:
                                self.logger.info(f"Error reading six.py symlink: {e}")

            # Fix urllib3.packages.six symlink
            urllib3_six_path = rootfs_dir / "usr/lib/python3.9/site-packages/urllib3/packages/six.py"
            self.logger.debug(f"Checking urllib3.packages.six symlink at: {urllib3_six_path}")
            if urllib3_six_path.is_symlink():
                link_target = str(urllib3_six_path.readlink())
                self.logger.debug(f"Found symlink target: {link_target}")
                # Check for malformed paths without leading / or with ./
                if not link_target.startswith("/") or link_target.startswith("./"):
                    # Fix malformed relative path
                    if link_target.startswith("./"):
                        correct_target = "/" + link_target[2:]  # Remove ./ and add /
                    else:
                        correct_target = "/" + link_target  # Add missing /
                    urllib3_six_path.unlink()
                    urllib3_six_path.symlink_to(correct_target)
                    fixed_count += 1
                    self.logger.info(f"Fixed urllib3.packages.six symlink: {link_target} -> {correct_target}")
                else:
                    self.logger.info(f"urllib3.packages.six symlink target is correct: {link_target}")
            elif urllib3_six_path.exists():
                self.logger.debug("urllib3.packages.six exists but is not a symlink")
            else:
                self.logger.debug("urllib3.packages.six symlink not found")

            # Fix crypto-policies symlinks
            crypto_policies_dir = rootfs_dir / "etc/crypto-policies/back-ends"
            self.logger.debug(f"Checking crypto-policies directory: {crypto_policies_dir}")
            if crypto_policies_dir.exists():
                config_files = list(crypto_policies_dir.glob("*.config"))
                self.logger.debug(f"Found {len(config_files)} crypto-policy config files")
                for config_file in config_files:
                    if config_file.is_symlink():
                        link_target = str(config_file.readlink())
                        self.logger.debug(f"Crypto-policy {config_file.name} target: {link_target}")
                        # Check for malformed paths without leading / or with ./
                        if not link_target.startswith("/") or link_target.startswith("./"):
                            # Fix malformed relative path
                            if link_target.startswith("./"):
                                correct_target = "/" + link_target[2:]  # Remove ./ and add /
                            else:
                                correct_target = "/" + link_target  # Add missing /
                            config_file.unlink()
                            config_file.symlink_to(correct_target)
                            fixed_count += 1
                            self.logger.info(f"Fixed crypto-policies symlink: {config_file.name} -> {correct_target}")
                        else:
                            self.logger.debug(f"Crypto-policy {config_file.name} target is correct")
            else:
                self.logger.debug("Crypto-policies directory not found")

            # Fix CA certificate bundle symlink
            ca_bundle_path = rootfs_dir / "etc/pki/tls/certs/ca-bundle.crt"
            self.logger.debug(f"Checking CA bundle symlink at: {ca_bundle_path}")
            if ca_bundle_path.is_symlink():
                link_target = str(ca_bundle_path.readlink())
                self.logger.debug(f"CA bundle symlink target: {link_target}")
                # Check for malformed paths without leading / or with ./
                if not link_target.startswith("/") or link_target.startswith("./"):
                    # Fix malformed relative path
                    if link_target.startswith("./"):
                        correct_target = "/" + link_target[2:]  # Remove ./ and add /
                    else:
                        correct_target = "/" + link_target  # Add missing /
                    ca_bundle_path.unlink()
                    ca_bundle_path.symlink_to(correct_target)
                    fixed_count += 1
                    self.logger.info(f"Fixed CA bundle symlink: {link_target} -> {correct_target}")
                else:
                    self.logger.debug(f"CA bundle symlink target is correct: {link_target}")
            elif ca_bundle_path.exists():
                self.logger.debug("CA bundle exists but is not a symlink")
            else:
                self.logger.debug("CA bundle symlink not found")

            # Add first-boot SSH key generation service for systemd systems
            systemd_dir = rootfs_dir / "etc/systemd/system"
            if systemd_dir.exists():
                self._create_ssh_keygen_service(rootfs_dir)

            if fixed_count > 0:
                self.logger.info(f"Fixed {fixed_count} RHEL/UBI symlinks")
            else:
                self.logger.info("No RHEL/UBI symlinks needed fixing")

        except Exception as e:
            self.logger.error(f"Failed to fix RHEL/UBI symlinks: {e}")

    def _create_ssh_keygen_service(self, rootfs_dir: Path) -> None:
        """Create systemd service to generate SSH host keys on first boot."""
        try:
            self.logger.info("Creating SSH host key generation service")

            # Create systemd service file
            systemd_dir = rootfs_dir / "etc/systemd/system"
            service_file = systemd_dir / "ssh-keygen-firstboot.service"

            service_content = """[Unit]
Description=Generate SSH host keys on first boot
After=multi-user.target
ConditionPathExists=!/etc/ssh/ssh_host_rsa_key

[Service]
Type=oneshot
ExecStart=/usr/bin/ssh-keygen -A
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
"""

            service_file.write_text(service_content)
            self.logger.info("Created SSH host key generation service")

            # Enable the service
            multi_user_wants = systemd_dir / "multi-user.target.wants"
            multi_user_wants.mkdir(exist_ok=True)
            service_symlink = multi_user_wants / "ssh-keygen-firstboot.service"
            service_symlink.symlink_to("../ssh-keygen-firstboot.service")
            self.logger.info("Enabled SSH host key generation service")

        except Exception as e:
            self.logger.error(f"Failed to create SSH key generation service: {e}")

    def _install_ubi_init_in_template(self, rootfs_dir: Path) -> None:
        """Install ubi-init in RHEL/UBI template during creation."""
        try:
            self.logger.info("Installing ubi-init in RHEL/UBI template")

            # Check if microdnf is available in the container
            microdnf_path = rootfs_dir / "usr" / "bin" / "microdnf"
            if not microdnf_path.exists():
                self.logger.warning("microdnf not found in container, cannot install ubi-init")
                return

            # Use chroot to install ubi-init in the extracted filesystem
            import subprocess
            import tempfile

            # Create a temporary script to run the installation
            with tempfile.NamedTemporaryFile(mode='w', suffix='.sh', delete=False) as f:
                install_script = f"""#!/bin/bash
set -e

# Mount essential filesystems for chroot
mount -t proc proc {rootfs_dir}/proc 2>/dev/null || true
mount -t sysfs sysfs {rootfs_dir}/sys 2>/dev/null || true
mount --bind /dev {rootfs_dir}/dev 2>/dev/null || true

# Function to cleanup mounts
cleanup() {{
    umount {rootfs_dir}/dev 2>/dev/null || true
    umount {rootfs_dir}/sys 2>/dev/null || true
    umount {rootfs_dir}/proc 2>/dev/null || true
}}

# Set up cleanup trap
trap cleanup EXIT

# Try to install ubi-init using microdnf in chroot environment
chroot {rootfs_dir} /usr/bin/microdnf install -y ubi-init 2>/dev/null || {{
    echo "Failed to install ubi-init via microdnf, trying to download manually"

    # If microdnf fails, try to download ubi-init manually
    # First check if we have curl or wget in the container
    if chroot {rootfs_dir} command -v curl >/dev/null 2>&1; then
        # Try to download from EPEL or other sources (this is a fallback)
        echo "ubi-init package not available, using fallback approach"
    fi
}}

# Cleanup will run automatically due to trap
"""
                f.write(install_script)
                f.flush()
                script_path = f.name

            # Make script executable and run it
            import os
            os.chmod(script_path, 0o755)

            try:
                result = subprocess.run(['/bin/bash', script_path],
                                      capture_output=True, text=True, timeout=60)
                if result.returncode == 0:
                    self.logger.info("ubi-init installed successfully in template")

                    # Verify installation
                    ubi_init_path = rootfs_dir / "usr" / "bin" / "ubi-init"
                    if ubi_init_path.exists():
                        self.logger.info("Confirmed ubi-init binary is present")
                    else:
                        self.logger.warning("ubi-init installation may have failed")
                else:
                    self.logger.warning(f"ubi-init installation failed: {result.stderr}")
            except subprocess.TimeoutExpired:
                self.logger.warning("ubi-init installation timed out")
            except Exception as e:
                self.logger.warning(f"Error during ubi-init installation: {e}")
            finally:
                # Clean up temp script
                try:
                    os.unlink(script_path)
                except:
                    pass

        except Exception as e:
            self.logger.error(f"Failed to install ubi-init in template: {e}")

    def _setup_init_system_in_template(self, rootfs_dir: Path, container_info: Dict) -> None:
        """Setup appropriate init system during template creation."""
        try:
            # Extract Docker command first
            docker_command = self._extract_docker_command(container_info)

            # Detect if this is a busybox-based system (like Alpine)
            busybox_path = rootfs_dir / "bin" / "busybox"
            bin_dir = rootfs_dir / "bin"

            if busybox_path.exists():
                self.logger.info("Detected busybox system, setting up busybox init")

                # Set up busybox init
                init_path = rootfs_dir / "sbin" / "init"
                init_path.unlink(missing_ok=True)
                init_path.symlink_to('/bin/busybox')

                # Create inittab for busybox init (replace any existing one)
                etc_dir = rootfs_dir / "etc"
                etc_dir.mkdir(exist_ok=True)
                inittab_path = etc_dir / "inittab"

                # Back up existing inittab if it exists
                if inittab_path.exists():
                    backup_path = etc_dir / "inittab.original"
                    inittab_path.rename(backup_path)
                    self.logger.debug("Backed up existing inittab to inittab.original")

                entrypoint = container_info.get('Config', {}).get('Entrypoint', []) or []
                cmd = container_info.get('Config', {}).get('Cmd', []) or []
                full_command = entrypoint + cmd

                if full_command:
                    command_str = ' '.join(f'"{part}"' if ' ' in part else part for part in full_command)
                else:
                    command_str = 'sleep infinity'

                inittab_content = f"""# Busybox inittab for container

# Create essential directories
::sysinit:/bin/mkdir -p /run /var/run /tmp /var/log /dev/pts /dev/shm

# Execute Docker command as respawn service
::respawn:/bin/sh -c '{command_str} & sleep infinity'

# Keep container alive with additional sleep process
::respawn:/bin/sleep 30
"""
                inittab_path.write_text(inittab_content)
                self.logger.info("Created inittab for busybox init (replaced existing)")

            else:
                # Detect if this is a RHEL/UBI system
                config = container_info.get("Config", {})
                image = config.get("Image", "")
                os_release_path = rootfs_dir / "etc" / "os-release"
                is_rhel = False

                # Check image name first
                if "ubi" in image.lower() or "rhel" in image.lower() or "registry.access.redhat.com" in image.lower():
                    is_rhel = True
                # Check /etc/os-release if it exists
                elif os_release_path.exists():
                    try:
                        os_release_content = os_release_path.read_text()
                        if 'ID="rhel"' in os_release_content or 'ID=rhel' in os_release_content:
                            is_rhel = True
                    except:
                        pass

                if is_rhel:
                    self.logger.info("RHEL/UBI system detected, setting up ubi-init")
                else:
                    self.logger.info("Standard Linux system detected, setting up dumb-init")

                # Create init script that uses appropriate init system
                init_path = rootfs_dir / "sbin" / "init"

                # Determine shell to use
                shell_path = "/bin/bash"
                if not (rootfs_dir / "bin" / "bash").exists():
                    if (rootfs_dir / "bin" / "sh").exists():
                        shell_path = "/bin/sh"

                if is_rhel:
                    # Check if systemd is available in RHEL/UBI containers
                    systemd_path = rootfs_dir / "usr" / "lib" / "systemd" / "systemd"
                    has_systemd = systemd_path.exists()

                    if has_systemd:
                        self.logger.info("RHEL/UBI system with systemd detected, preserving systemd init")
                        # Don't overwrite /sbin/init if systemd is present - keep the original symlink
                        # Just ensure essential directories exist

                        # Create essential directories that systemd might need
                        for essential_dir in ["/run", "/var/run", "/tmp", "/var/tmp", "/var/log", "/dev/shm", "/var/cache"]:
                            dir_path = rootfs_dir / essential_dir.lstrip('/')
                            dir_path.mkdir(parents=True, exist_ok=True)

                        self.logger.info("Preserved systemd init system for RHEL container")
                        # Don't create a custom init script - let systemd handle it
                        return  # Skip custom init script creation
                    else:
                        # Install ubi-init for non-systemd RHEL containers
                        self._install_ubi_init_in_template(rootfs_dir)

                        # Create init script for RHEL/UBI containers using ubi-init
                        init_content = f"""#!/bin/sh
# Init script for RHEL/UBI containers with ubi-init

# Create essential directories
mkdir -p /run /var/run /tmp /var/tmp /var/log /dev/shm /var/cache

# Set up environment
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export HOME="/root"

# Use ubi-init if available, otherwise run directly
if [ -f /usr/bin/ubi-init ] && [ -x /usr/bin/ubi-init ]; then
    exec /usr/bin/ubi-init -- {shell_path} -c '
{docker_command}
'
else
    # Fallback: run without ubi-init
    exec {shell_path} -c '
{docker_command}
'
fi
"""
                        self.logger.info("Created ubi-init based init script")
                else:
                    # Create init script for other systems using dumb-init
                    init_content = f"""#!/bin/sh
# Init script for Debian/Ubuntu containers with fallback

# Create essential directories
mkdir -p /run /var/run /tmp /var/tmp /var/log /dev/shm /var/cache

# Set up environment
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export HOME="/root"

# Docker command function - avoids quoting issues by embedding directly
run_docker_command() {{
    # Try to download dumb-init if available (with timeout)
    if [ ! -f /usr/bin/dumb-init ] && command -v wget >/dev/null 2>&1; then
        mkdir -p /usr/bin
        timeout 10 wget -O /usr/bin/dumb-init https://github.com/Yelp/dumb-init/releases/download/v1.2.5/dumb-init_1.2.5_x86_64 2>/dev/null && chmod +x /usr/bin/dumb-init
    fi

    # Use dumb-init if available, otherwise run directly
    if [ -f /usr/bin/dumb-init ] && [ -x /usr/bin/dumb-init ]; then
        exec /usr/bin/dumb-init -- {shell_path} -c '
{docker_command}
'
    else
        # Fallback: run without dumb-init
        exec {shell_path} -c '
{docker_command}
'
    fi
}}

# Run the Docker command
run_docker_command
"""
                    self.logger.info("Created dumb-init based init script")

                init_path.write_text(init_content)
                init_path.chmod(0o755)

        except Exception as e:
            self.logger.error(f"Failed to setup init system in template: {e}")
            # Create a fallback simple init
            init_path = rootfs_dir / "sbin" / "init"
            fallback_content = """#!/bin/sh
# Fallback init script
mkdir -p /run /var/run /tmp /var/log
exec sleep infinity
"""
            init_path.write_text(fallback_content)
            init_path.chmod(0o755)
            self.logger.info("Created fallback init script")

    def _create_appliance_info(self, rootfs_dir: Path, container_info: Dict, template_name: str) -> None:
        """Create Proxmox appliance.info file for proper OS detection."""
        self.logger.info("Creating /etc/appliance.info file for Proxmox")

        config = container_info.get("Config", {})
        image = config.get("Image", "")

        # Determine OS info based on image
        if "ubuntu" in image.lower():
            if "20.04" in image:
                os_name = "ubuntu-20"
                description = "Ubuntu 20.04 LTS (Focal Fossa) (Docker converted)"
                version = "20.04-1"
            elif "18.04" in image:
                os_name = "ubuntu-18"
                description = "Ubuntu 18.04 LTS (Bionic Beaver) (Docker converted)"
                version = "18.04-1"
            elif "22.04" in image:
                os_name = "ubuntu-22"
                description = "Ubuntu 22.04 LTS (Jammy Jellyfish) (Docker converted)"
                version = "22.04-1"
            else:
                os_name = "ubuntu-20"
                description = "Ubuntu (Docker converted)"
                version = "20.04-1"
        elif "debian" in image.lower():
            os_name = "debian-12"
            description = "Debian (Docker converted)"
            version = "12.0-1"
        elif "centos" in image.lower():
            os_name = "centos-8"
            description = "CentOS (Docker converted)"
            version = "8.0-1"
        elif "alpine" in image.lower():
            os_name = "alpine-3"
            description = "Alpine Linux (Docker converted)"
            version = "3.16-1"
        elif "ubi" in image.lower() or "rhel" in image.lower() or "registry.access.redhat.com" in image.lower():
            if "ubi9" in image.lower() or "rhel9" in image.lower():
                os_name = "rhel-9"
                description = "Red Hat Enterprise Linux 9 (UBI) (Docker converted)"
                version = "9.0-1"
            elif "ubi8" in image.lower() or "rhel8" in image.lower():
                os_name = "rhel-8"
                description = "Red Hat Enterprise Linux 8 (UBI) (Docker converted)"
                version = "8.0-1"
            else:
                os_name = "rhel-9"
                description = "Red Hat Enterprise Linux (UBI) (Docker converted)"
                version = "9.0-1"
        else:
            # Default to Ubuntu for unknown images
            os_name = "ubuntu-20"
            description = "Ubuntu 20.04 LTS (Docker converted)"
            version = "20.04-1"

        etc_dir = rootfs_dir / "etc"
        etc_dir.mkdir(exist_ok=True)

        appliance_info_path = etc_dir / "appliance.info"
        appliance_content = f"""Name: {template_name}
Version: {version}
Type: lxc
OS: {os_name}
Section: system
Maintainer: Container2LXC <container2lxc@converted.local>
Architecture: amd64
Installed-Size: 100
Infopage: https://github.com/container2lxc
Description: {description}
 LXC template automatically converted from Docker container image.
"""

        appliance_info_path.write_text(appliance_content)
        appliance_info_path.chmod(0o644)
        self.logger.info(f"Created /etc/appliance.info for OS: {os_name}")

    def _create_template_metadata(self, container_info: Dict, template_name: str) -> Dict:
        """Create template metadata for Proxmox."""
        config = container_info.get("Config", {})

        metadata = {
            "template": template_name,
            "version": "1.0",
            "description": f"LXC template converted from Docker container",
            "os": "linux",
            "architecture": "amd64",
            "creation_date": container_info.get("Created", ""),
            "docker_image": config.get("Image", ""),
            "docker_cmd": config.get("Cmd", []),
            "docker_entrypoint": config.get("Entrypoint", []),
            "docker_env": config.get("Env", []),
            "docker_working_dir": config.get("WorkingDir", ""),
            "docker_user": config.get("User", "")
        }

        return metadata

    def convert_container(self, container_spec: str, template_name: Optional[str] = None,
                         create_lxc: Optional[str] = None, lxc_id: Optional[int] = None,
                         lxc_memory: int = 1024, lxc_cores: int = 1, lxc_storage: str = "local-lvm",
                         start_lxc: bool = False) -> Tuple[Path, bool]:
        """
        Convert a Docker container to an LXC template and optionally create LXC container.

        Args:
            container_spec: Docker container ID/name or registry URL
            template_name: Name for the LXC template (defaults to container name)
            create_lxc: Name for LXC container to create (optional)
            lxc_id: LXC container ID (auto-assigned if not specified)
            lxc_memory: Memory for LXC container in MB (default: 1024)
            lxc_cores: CPU cores for LXC container (default: 1)
            lxc_storage: Storage backend for LXC container (default: local-lvm)
            start_lxc: Whether to start the LXC container after creation (default: False)

        Returns:
            Tuple of (Path to the created template archive, bool indicating if LXC container started successfully)
        """
        if not self._check_docker_available():
            raise RuntimeError("Docker is not available or not running")

        # Handle registry URLs vs existing containers
        temporary_container = None
        if self._is_registry_url(container_spec):
            container_id = self._pull_container_from_registry(container_spec)
            temporary_container = container_id
        else:
            container_id = container_spec

        try:
            # Get container information
            container_info = self._get_container_info(container_id)

            # Preserve security context from Docker container
            security_context = self._preserve_security_context(container_info)

            # Determine template name
            if not template_name:
                if temporary_container:
                    # For registry images, use image name as template name
                    image_name = container_info.get("Config", {}).get("Image", "")
                    if image_name:
                        # Extract name from image (e.g., "nginx:alpine" -> "nginx-alpine")
                        template_name = image_name.replace(":", "-").replace("/", "-")
                    else:
                        template_name = container_id[:12]
                else:
                    template_name = container_info.get("Name", "").lstrip("/")
                    if not template_name:
                        template_name = container_id[:12]

            self.logger.info(f"Converting container {container_id} to template {template_name}")

            with tempfile.TemporaryDirectory() as temp_dir:
                temp_path = Path(temp_dir)

                # Export container filesystem
                export_path = temp_path / "container_export.tar"
                self._export_container_filesystem(container_id, export_path)

                # Create rootfs directory directly (no nested structure like official templates)
                rootfs_dir = temp_path / "rootfs"
                rootfs_dir.mkdir(parents=True)

                # Extract container filesystem
                self.logger.info("Extracting container filesystem...")
                with tarfile.open(export_path, 'r') as tar:
                    # Use extraction filter to handle permission issues and dangerous symlinks
                    def safe_extract(members):
                        for member in members:
                            # Skip problematic files or adjust permissions
                            if member.isfile() or member.isdir():
                                # Ensure we can write to the extracted file
                                if member.mode is not None:
                                    member.mode |= 0o600  # Add read/write for owner
                            # Handle symlinks - make relative links for absolute targets
                            elif member.issym() or member.islnk():
                                if member.linkname.startswith('/'):
                                    # Convert absolute symlinks to relative
                                    member.linkname = '.' + member.linkname
                            yield member

                    try:
                        # Use fully_trusted filter to allow all extractions for container conversion
                        tar.extractall(path=rootfs_dir, members=safe_extract(tar), filter='fully_trusted')
                    except (PermissionError, OSError, tarfile.ExtractError) as e:
                        self.logger.warning(f"Extraction issue: {e}")
                        self.logger.info("Attempting basic extraction...")
                        # Fallback: extract with fully_trusted filter, no member modification
                        try:
                            tar.extractall(path=rootfs_dir, filter='fully_trusted')
                        except Exception as fallback_e:
                            self.logger.error(f"Fallback extraction also failed: {fallback_e}")
                            raise RuntimeError(f"Failed to extract container filesystem: {fallback_e}")

                # Fix broken symlinks immediately after extraction (especially for Alpine/busybox systems)
                self._fix_broken_symlinks(rootfs_dir)

                # Fix file ownership for unprivileged LXC containers
                self._fix_ownership(rootfs_dir)

                # Ensure essential files for LXC container startup
                self._ensure_essential_files(rootfs_dir, container_info, template_name)

                # Create Proxmox appliance.info file (CRITICAL for Proxmox recognition)
                self._create_appliance_info(rootfs_dir, container_info, template_name)

                # Create template archive
                if self.proxmox_host:
                    # For Proxmox upload, create in temp directory first
                    output_path = temp_path / f"{template_name}.tar.gz"
                else:
                    # For local storage, use specified output directory
                    output_path = self.output_dir / f"{template_name}.tar.gz"

                self.logger.info(f"Creating template archive: {output_path}")

                # Create archive with filesystem at root level (like official Proxmox templates)
                def set_ownership_filter(tarinfo):
                    """Set ownership to root for all files in the archive."""
                    # For privileged containers, set ownership to root (0:0)
                    # For unprivileged containers, this would map to host UIDs
                    tarinfo.uid = 0
                    tarinfo.gid = 0
                    tarinfo.uname = "root"
                    tarinfo.gname = "root"
                    return tarinfo

                with tarfile.open(output_path, 'w:gz') as tar:
                    # Add all files from rootfs_dir to archive root (no subdirectories)
                    for item in rootfs_dir.iterdir():
                        # Add each item with relative path (remove leading '.')
                        arcname = f"./{item.name}"
                        tar.add(str(item), arcname=arcname, filter=set_ownership_filter)

                # Upload to Proxmox if specified (explicit or default)
                container_started = False
                effective_proxmox_host = self.get_effective_proxmox_host()
                if effective_proxmox_host:
                    # Use the effective host for upload
                    original_host = self.proxmox_host
                    self.proxmox_host = effective_proxmox_host
                    self._upload_to_proxmox(output_path, template_name)

                    # Create LXC container if requested
                    if create_lxc:
                        created_lxc_id = self._create_lxc_container(
                            template_name, create_lxc, lxc_id, lxc_memory, lxc_cores, lxc_storage, container_info
                        )

                        # Start LXC container if requested (must be done before SSH setup)
                        if start_lxc:
                            container_started = self._start_lxc_container(created_lxc_id)

                        # SSH keys are now injected during container creation via --ssh-public-keys

                    self.proxmox_host = original_host

                self.logger.info(f"Template created successfully: {output_path}")
                return output_path, container_started

        finally:
            # Clean up temporary container if created
            if temporary_container:
                self._cleanup_temporary_container(temporary_container)


def main():
    """Main entry point for the script."""
    parser = argparse.ArgumentParser(
        description="Convert Docker containers to LXC templates for Proxmox",
        epilog="Examples:\n"
               "  %(prog)s nginx:alpine -n web-server\n"
               "  %(prog)s my_container -o root@proxmox.local\n"
               "  %(prog)s registry.com/myapp:v1.0 -o /var/templates\n"
               "  %(prog)s nginx:alpine  # Uses default Proxmox from config",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "container",
        nargs='?',
        help="Docker container ID/name or registry URL (e.g., nginx:alpine, my_container)"
    )
    parser.add_argument(
        "lxc_name",
        nargs='?',
        help="LXC container name (if provided, will create and start LXC container automatically)"
    )
    parser.add_argument(
        "-n", "--name",
        help="Name for the LXC template (defaults to container/image name)"
    )
    parser.add_argument(
        "-o", "--output",
        help="Output directory or Proxmox hostname (e.g., /tmp, root@proxmox.local). "
             "If not specified, uses default from ~/.container2lxc config file."
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Enable verbose logging"
    )
    parser.add_argument(
        "--init-config",
        metavar="PROXMOX_HOST",
        help="Initialize configuration file with default Proxmox host"
    )

    # LXC creation options
    lxc_group = parser.add_argument_group('LXC Container Creation', 'Options for creating LXC containers from templates')
    lxc_group.add_argument(
        "--create-lxc",
        metavar="LXC_NAME",
        help="Create LXC container with this name after uploading template"
    )
    lxc_group.add_argument(
        "--lxc-id",
        type=int,
        metavar="ID",
        help="LXC container ID (auto-assigned if not specified)"
    )
    lxc_group.add_argument(
        "--lxc-memory",
        type=int,
        default=1024,
        metavar="MB",
        help="Memory for LXC container in MB (default: 1024)"
    )
    lxc_group.add_argument(
        "--lxc-cores",
        type=int,
        default=1,
        metavar="CORES",
        help="CPU cores for LXC container (default: 1)"
    )
    lxc_group.add_argument(
        "--lxc-storage",
        default="local-lvm",
        metavar="STORAGE",
        help="Storage backend for LXC container (default: local-lvm)"
    )
    lxc_group.add_argument(
        "--start-lxc",
        action="store_true",
        help="Start the LXC container after creation"
    )

    args = parser.parse_args()

    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)

    # Handle config initialization
    if args.init_config:
        converter = Container2LXC()
        converter._create_default_config(args.init_config)
        print(f"✅ Configuration file created with default Proxmox host: {args.init_config}")
        print(f"Config file location: {Path.home() / '.container2lxc'}")
        print("\nYou can now run the script without -o option to use the default server.")
        return

    # Validate that container is provided when not initializing config
    if not args.container:
        parser.error("container argument is required (unless using --init-config)")

    # If lxc_name is provided, automatically enable LXC creation and startup
    if args.lxc_name and not args.create_lxc:
        args.create_lxc = args.lxc_name
        args.start_lxc = True  # Always start when using simplified syntax

    # Create converter instance to access config
    temp_converter = Container2LXC()

    # Determine if output is a Proxmox hostname or local directory
    proxmox_host = None

    if args.output and "@" in args.output:  # Explicit SSH hostname format
        proxmox_host = args.output
        output_dir = "/tmp"  # Use temp dir when uploading to Proxmox
    elif args.output:  # Explicit local directory specified
        output_dir = args.output
        proxmox_host = None  # Don't use Proxmox when explicit output directory given
        force_local = True  # Force local storage
    elif temp_converter.config.get("default_proxmox_host"):
        # No output specified, but we have a default Proxmox host
        proxmox_host = None  # Will be handled by get_effective_proxmox_host()
        output_dir = "/tmp"
        force_local = False
    else:
        # No output specified and no default Proxmox
        output_dir = temp_converter.config.get("default_output_dir", "/tmp")
        force_local = False

    try:
        converter = Container2LXC(output_dir=output_dir, proxmox_host=proxmox_host, force_local=locals().get('force_local', False))
        template_path, lxc_started = converter.convert_container(
            args.container,
            args.name,
            create_lxc=args.create_lxc,
            lxc_id=args.lxc_id,
            lxc_memory=args.lxc_memory,
            lxc_cores=args.lxc_cores,
            lxc_storage=args.lxc_storage,
            start_lxc=args.start_lxc
        )

        effective_proxmox_host = converter.get_effective_proxmox_host()
        if effective_proxmox_host:
            if proxmox_host:
                print(f"✅ Template created and uploaded to Proxmox: {effective_proxmox_host}")
            else:
                print(f"✅ Template created and uploaded to default Proxmox server: {effective_proxmox_host}")

            if args.create_lxc:
                print(f"✅ LXC container '{args.create_lxc}' created from template")
                if args.start_lxc:
                    if lxc_started:
                        print(f"✅ LXC container '{args.create_lxc}' started")
                        print("\nYour LXC container is ready to use!")
                    else:
                        print(f"⚠️  LXC container '{args.create_lxc}' created but failed to start")
                        print(f"\nTo troubleshoot: ssh {effective_proxmox_host} 'pct start {args.lxc_id or 'ID'}'")
                else:
                    print(f"\nTo start the container: ssh {effective_proxmox_host} 'pct start {args.lxc_id or 'ID'}'")
                print(f"\nAccess via Proxmox web interface: Node → {args.create_lxc} → Console")
            else:
                print("\nThe template is now available in Proxmox:")
                print("1. Go to your Proxmox web interface")
                print("2. Navigate to Datacenter → Storage → local → CT Templates")
                print("3. The template will be available for LXC container creation")
        else:
            print(f"✅ Template created successfully: {template_path}")
            print("\nTo use in Proxmox:")
            print(f"1. Copy {template_path} to your Proxmox server")
            print("2. Place it in /var/lib/vz/template/cache/")
            print("3. The template will be available for LXC container creation")

    except Exception as e:
        print(f"❌ Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()