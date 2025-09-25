# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a Python-based tool for converting containers to LXC (Linux Containers) format. The project name "container2lxc" suggests functionality for migrating or converting various container formats to LXC.

## Development Environment

The project uses Python 3.13.7 with a virtual environment setup.

### Common Commands

#### Environment Setup
```bash
# Activate virtual environment (required for development)
source venv/bin/activate

# Deactivate virtual environment
deactivate
```

#### Configuration
The tool uses a configuration file `~/.container2lxc` with the following default settings:

```ini
[DEFAULT]
proxmox_host = root@proxmox.local
output_dir = /tmp
template_format = proxmox
root_password = Secret!
```

**Security Note**: The `root_password` setting is used for RHEL/UBI containers to set the root password during template creation. Change this default password for production use.

#### Python Development
```bash
# Install dependencies (currently none required)
pip install -r requirements.txt

# Set up default Proxmox server (one-time setup)
./container2lxc.py --init-config root@proxmox.local

# Run the main application (uses default Proxmox)
./container2lxc.py <container_or_image>

# Convert from registry image
./container2lxc.py nginx:alpine -n web_template

# Convert to local directory instead of Proxmox
./container2lxc.py redis:6-alpine -o /var/templates

# Enable verbose logging
./container2lxc.py my_container -v
```

#### Testing and Quality
```bash
# Run tests (when test suite is implemented)
python -m pytest

# Run tests with coverage
python -m pytest --cov=container2lxc

# Run linting (when configured)
flake8 container2lxc/
# or
pylint container2lxc/

# Run type checking (when configured)
mypy container2lxc/

# Format code (when configured)
black container2lxc/
# or
autopep8 --in-place --recursive container2lxc/
```

## Architecture Notes

This is a new project repository with the following initial structure:
- Python virtual environment in `venv/` (excluded from git)
- Claude Code configuration in `.claude/settings.local.json` with Python execution permissions
- Git repository initialized but no initial commits yet

## Development Guidelines

Since this appears to be a container conversion tool, development should focus on:
- Container format parsing and analysis
- LXC configuration generation
- File system manipulation and conversion
- Error handling for various container formats
- CLI interface for user interaction

## Claude Code Permissions

The project has Claude Code configured with permissions to execute Python and shell source commands, enabling interactive development and testing.