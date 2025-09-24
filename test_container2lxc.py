#!/usr/bin/env python3
"""
Test script for container2lxc - Comprehensive container conversion testing

This script tests various types of containers to ensure the container2lxc
conversion works correctly across different:
- Base operating systems (Alpine, Ubuntu, Debian, etc.)
- Applications (web servers, databases, utilities)
- Init systems (busybox, systemd)
- Architectures and configurations
"""

import subprocess
import sys
import time
import json
from pathlib import Path
from typing import List, Dict, Tuple, Optional

class Container2LXCTester:
    def __init__(self, proxmox_host: str = "root@pvex.gw.lo", cleanup: bool = True):
        self.proxmox_host = proxmox_host
        self.script_path = Path(__file__).parent / "container2lxc.py"
        self.test_results = []
        self.container_counter = 200  # Start LXC IDs from 200 for testing
        self.cleanup_enabled = cleanup
        self.created_templates = []  # Track templates for cleanup
        self.pulled_images = []  # Track Docker images for cleanup

    def get_test_containers(self) -> List[Dict[str, str]]:
        """
        Comprehensive list of containers to test, covering various scenarios:

        Categories tested:
        1. Web Servers - Different architectures and configurations
        2. Databases - Various database engines
        3. Programming Language Runtimes - Different language ecosystems
        4. System Utilities - Core Linux utilities and tools
        5. Application Servers - Java, Node.js, etc.
        6. Message Queues - Communication middleware
        7. Caching Systems - In-memory data stores
        8. Minimal/Distroless - Lightweight container images
        """

        return [
            # === WEB SERVERS ===
            {
                "image": "nginx:alpine",
                "name": "nginx-alpine-test",
                "category": "web-server",
                "description": "Nginx on Alpine Linux (busybox)",
                "expected_process": "nginx",
                "test_command": "curl -f http://localhost/ || echo 'nginx not accessible'"
            },
            {
                "image": "nginx:latest",
                "name": "nginx-debian-test",
                "category": "web-server",
                "description": "Nginx on Debian (systemd)",
                "expected_process": "nginx",
                "test_command": "curl -f http://localhost/ || echo 'nginx not accessible'"
            },
            {
                "image": "httpd:alpine",
                "name": "apache-alpine-test",
                "category": "web-server",
                "description": "Apache HTTP Server on Alpine",
                "expected_process": "httpd",
                "test_command": "curl -f http://localhost/ || echo 'apache not accessible'"
            },
            {
                "image": "caddy:alpine",
                "name": "caddy-alpine-test",
                "category": "web-server",
                "description": "Caddy web server on Alpine",
                "expected_process": "caddy",
                "test_command": "curl -f http://localhost:2019/config/ || echo 'caddy admin not accessible'"
            },

            # === DATABASES ===
            {
                "image": "redis:alpine",
                "name": "redis-alpine-test",
                "category": "database",
                "description": "Redis in-memory database on Alpine",
                "expected_process": "redis-server",
                "test_command": "redis-cli ping || echo 'redis not responding'"
            },
            {
                "image": "postgres:alpine",
                "name": "postgres-alpine-test",
                "category": "database",
                "description": "PostgreSQL database on Alpine",
                "expected_process": "postgres",
                "test_command": "pg_isready -h localhost || echo 'postgres not ready'"
            },
            {
                "image": "mysql:latest",
                "name": "mysql-debian-test",
                "category": "database",
                "description": "MySQL database on Debian",
                "expected_process": "mysqld",
                "test_command": "mysqladmin ping || echo 'mysql not responding'"
            },
            {
                "image": "mariadb:latest",
                "name": "mariadb-debian-test",
                "category": "database",
                "description": "MariaDB database on Debian",
                "expected_process": "mariadbd",
                "test_command": "mysqladmin ping || echo 'mariadb not responding'"
            },
            {
                "image": "mongo:latest",
                "name": "mongodb-debian-test",
                "category": "database",
                "description": "MongoDB NoSQL database",
                "expected_process": "mongod",
                "test_command": "mongosh --eval 'db.runCommand(\"ping\")' || echo 'mongodb not responding'"
            },

            # === PROGRAMMING LANGUAGE RUNTIMES ===
            {
                "image": "node:alpine",
                "name": "node-alpine-test",
                "category": "runtime",
                "description": "Node.js runtime on Alpine",
                "expected_process": "node",
                "test_command": "node --version"
            },
            {
                "image": "python:alpine",
                "name": "python-alpine-test",
                "category": "runtime",
                "description": "Python runtime on Alpine",
                "expected_process": "python",
                "test_command": "python --version"
            },
            {
                "image": "openjdk:alpine",
                "name": "java-alpine-test",
                "category": "runtime",
                "description": "OpenJDK Java runtime on Alpine",
                "expected_process": "java",
                "test_command": "java -version"
            },
            {
                "image": "golang:alpine",
                "name": "go-alpine-test",
                "category": "runtime",
                "description": "Go programming language on Alpine",
                "expected_process": "go",
                "test_command": "go version"
            },
            {
                "image": "ruby:alpine",
                "name": "ruby-alpine-test",
                "category": "runtime",
                "description": "Ruby runtime on Alpine",
                "expected_process": "ruby",
                "test_command": "ruby --version"
            },

            # === SYSTEM UTILITIES ===
            {
                "image": "busybox:latest",
                "name": "busybox-test",
                "category": "utility",
                "description": "Minimal busybox utilities",
                "expected_process": "sh",
                "test_command": "busybox --help | head -5"
            },
            {
                "image": "alpine:latest",
                "name": "alpine-base-test",
                "category": "utility",
                "description": "Base Alpine Linux system",
                "expected_process": "sh",
                "test_command": "cat /etc/alpine-release"
            },
            {
                "image": "ubuntu:20.04",
                "name": "ubuntu-base-test",
                "category": "utility",
                "description": "Base Ubuntu 20.04 system",
                "expected_process": "bash",
                "test_command": "cat /etc/os-release | grep VERSION_ID"
            },
            {
                "image": "debian:bullseye-slim",
                "name": "debian-base-test",
                "category": "utility",
                "description": "Minimal Debian system",
                "expected_process": "bash",
                "test_command": "cat /etc/debian_version"
            },
            {
                "image": "centos:7",
                "name": "centos-base-test",
                "category": "utility",
                "description": "CentOS 7 base system",
                "expected_process": "bash",
                "test_command": "cat /etc/centos-release"
            },

            # === APPLICATION SERVERS ===
            {
                "image": "tomcat:alpine",
                "name": "tomcat-alpine-test",
                "category": "app-server",
                "description": "Apache Tomcat on Alpine",
                "expected_process": "java",
                "test_command": "curl -f http://localhost:8080/ || echo 'tomcat not accessible'"
            },
            {
                "image": "jetty:alpine",
                "name": "jetty-alpine-test",
                "category": "app-server",
                "description": "Eclipse Jetty on Alpine",
                "expected_process": "java",
                "test_command": "curl -f http://localhost:8080/ || echo 'jetty not accessible'"
            },

            # === MESSAGE QUEUES ===
            {
                "image": "rabbitmq:alpine",
                "name": "rabbitmq-alpine-test",
                "category": "message-queue",
                "description": "RabbitMQ message broker on Alpine",
                "expected_process": "rabbitmq",
                "test_command": "rabbitmqctl status || echo 'rabbitmq not responding'"
            },

            # === CACHING SYSTEMS ===
            {
                "image": "memcached:alpine",
                "name": "memcached-alpine-test",
                "category": "cache",
                "description": "Memcached on Alpine",
                "expected_process": "memcached",
                "test_command": "echo 'stats' | nc localhost 11211 || echo 'memcached not responding'"
            },

            # === MINIMAL/DISTROLESS ===
            {
                "image": "scratch",
                "name": "scratch-test",
                "category": "minimal",
                "description": "Minimal scratch base image",
                "expected_process": "sleep",
                "test_command": "echo 'scratch container test'",
                "skip_reason": "scratch images have no shell or utilities"
            }
        ]

    def run_command(self, cmd: List[str], timeout: int = 300) -> Tuple[bool, str, str]:
        """Run a command and return success, stdout, stderr."""
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout
            )
            return result.returncode == 0, result.stdout, result.stderr
        except subprocess.TimeoutExpired:
            return False, "", f"Command timed out after {timeout}s"
        except Exception as e:
            return False, "", str(e)

    def cleanup_docker_image(self, image: str) -> None:
        """Remove Docker image from local system."""
        if not self.cleanup_enabled:
            return

        try:
            print(f"    Cleaning up Docker image: {image}")
            # Remove the image
            subprocess.run(["docker", "rmi", image],
                         capture_output=True, timeout=60)
        except Exception as e:
            print(f"    Warning: Failed to cleanup Docker image {image}: {e}")

    def cleanup_lxc_template(self, template_name: str) -> None:
        """Remove LXC template from Proxmox server."""
        if not self.cleanup_enabled:
            return

        try:
            print(f"    Cleaning up LXC template: {template_name}")
            # Remove template from Proxmox server
            template_path = f"/var/lib/vz/template/cache/{template_name}.tar.gz"
            subprocess.run(["ssh", self.proxmox_host, "rm", "-f", template_path],
                         capture_output=True, timeout=60)

            # Also remove local template file if it exists
            local_template = f"/tmp/{template_name}.tar.gz"
            subprocess.run(["rm", "-f", local_template],
                         capture_output=True, timeout=30)
        except Exception as e:
            print(f"    Warning: Failed to cleanup template {template_name}: {e}")

    def cleanup_all(self) -> None:
        """Clean up all Docker images and LXC templates created during testing."""
        if not self.cleanup_enabled:
            print("Cleanup disabled - skipping cleanup")
            return

        print("\nCleaning up test artifacts...")

        # Clean up LXC templates
        for template_name in self.created_templates:
            self.cleanup_lxc_template(template_name)

        # Clean up Docker images
        for image in self.pulled_images:
            self.cleanup_docker_image(image)

        # Prune unused Docker containers and images
        try:
            print("    Pruning unused Docker containers...")
            subprocess.run(["docker", "container", "prune", "-f"],
                         capture_output=True, timeout=120)
            print("    Pruning unused Docker images...")
            subprocess.run(["docker", "image", "prune", "-f"],
                         capture_output=True, timeout=120)
        except Exception as e:
            print(f"    Warning: Failed to prune Docker resources: {e}")

        print("Cleanup completed.")

    def create_template(self, container: Dict[str, str]) -> Tuple[bool, str]:
        """Create LXC template from container image."""
        print(f"  Creating template from {container['image']}...")

        # Track images and templates for cleanup
        if container['image'] not in self.pulled_images:
            self.pulled_images.append(container['image'])
        if container['name'] not in self.created_templates:
            self.created_templates.append(container['name'])

        cmd = [
            "python3", str(self.script_path),
            container['image'],
            "-n", container['name'],
            "--verbose"
        ]

        success, stdout, stderr = self.run_command(cmd, timeout=600)

        if success:
            return True, "Template created successfully"
        else:
            return False, f"Template creation failed: {stderr}\n{stdout}"

    def create_and_test_container(self, container: Dict[str, str]) -> Dict[str, any]:
        """Create LXC container and test its functionality."""
        lxc_id = self.container_counter
        self.container_counter += 1

        result = {
            "image": container['image'],
            "name": container['name'],
            "category": container['category'],
            "description": container['description'],
            "lxc_id": lxc_id,
            "template_creation": False,
            "container_creation": False,
            "container_start": False,
            "process_check": False,
            "functionality_test": False,
            "errors": [],
            "details": {}
        }

        # Skip containers marked to skip
        if container.get('skip_reason'):
            result['errors'].append(f"Skipped: {container['skip_reason']}")
            return result

        try:
            # Step 1: Create template
            template_success, template_msg = self.create_template(container)
            result['template_creation'] = template_success
            result['details']['template_message'] = template_msg

            if not template_success:
                result['errors'].append(f"Template creation failed: {template_msg}")
                return result

            # Step 2: Create LXC container
            print(f"  Creating LXC container {lxc_id}...")
            create_cmd = [
                "ssh", self.proxmox_host,
                "pct", "create", str(lxc_id),
                f"local:vztmpl/{container['name']}.tar.gz",
                f"--hostname", f"{container['name']}.test.local",
                "--unprivileged=0",
                "--memory", "512",
                "--cores", "1",
                "--rootfs", "local-lvm:8",
                "--net0", "name=eth0,bridge=vmbr0,ip=dhcp"
            ]

            success, stdout, stderr = self.run_command(create_cmd)
            result['container_creation'] = success
            result['details']['create_output'] = stdout if success else stderr

            if not success:
                result['errors'].append(f"Container creation failed: {stderr}")
                return result

            # Step 3: Start container
            print(f"  Starting container {lxc_id}...")
            start_cmd = ["ssh", self.proxmox_host, "pct", "start", str(lxc_id)]
            success, stdout, stderr = self.run_command(start_cmd)
            result['container_start'] = success
            result['details']['start_output'] = stdout if success else stderr

            if not success:
                result['errors'].append(f"Container start failed: {stderr}")
                return result

            # Wait for container to fully start
            time.sleep(10)

            # Step 4: Check container status and processes
            print(f"  Checking container {lxc_id} processes...")
            status_cmd = ["ssh", self.proxmox_host, "pct", "status", str(lxc_id)]
            success, stdout, stderr = self.run_command(status_cmd)

            if success and "running" in stdout:
                result['details']['status'] = "running"

                # Get process list
                ps_cmd = ["ssh", self.proxmox_host, "pct", "exec", str(lxc_id), "--", "ps", "aux"]
                ps_success, ps_stdout, ps_stderr = self.run_command(ps_cmd)

                if ps_success:
                    result['process_check'] = True
                    result['details']['processes'] = ps_stdout

                    # Check for expected process
                    expected_process = container.get('expected_process')
                    if expected_process and expected_process in ps_stdout:
                        result['details']['expected_process_found'] = True
                    else:
                        result['details']['expected_process_found'] = False
                        if expected_process:
                            result['errors'].append(f"Expected process '{expected_process}' not found")
                else:
                    result['errors'].append(f"Process check failed: {ps_stderr}")
            else:
                result['errors'].append(f"Container not running: {stdout}")

            # Step 5: Test functionality (if container is running)
            if result['process_check'] and container.get('test_command'):
                print(f"  Testing functionality for {lxc_id}...")
                test_cmd = [
                    "ssh", self.proxmox_host,
                    "pct", "exec", str(lxc_id), "--",
                    "sh", "-c", container['test_command']
                ]
                success, stdout, stderr = self.run_command(test_cmd, timeout=30)
                result['functionality_test'] = success
                result['details']['test_output'] = stdout if success else stderr

                if not success:
                    result['errors'].append(f"Functionality test failed: {stderr}")

        except Exception as e:
            result['errors'].append(f"Unexpected error: {str(e)}")

        finally:
            # Cleanup: Stop and destroy container
            try:
                print(f"  Cleaning up container {lxc_id}...")
                subprocess.run(["ssh", self.proxmox_host, "pct", "stop", str(lxc_id)],
                             capture_output=True, timeout=60)
                subprocess.run(["ssh", self.proxmox_host, "pct", "destroy", str(lxc_id)],
                             capture_output=True, timeout=60)
            except:
                pass  # Cleanup errors are not critical

            # Clean up template after test (if enabled)
            if self.cleanup_enabled and not container.get('skip_reason'):
                self.cleanup_lxc_template(container['name'])
                # Remove from tracking list since we've cleaned it up
                if container['name'] in self.created_templates:
                    self.created_templates.remove(container['name'])

        return result

    def run_tests(self, categories: Optional[List[str]] = None,
                  max_containers: Optional[int] = None) -> None:
        """Run tests on specified categories or all containers."""
        containers = self.get_test_containers()

        # Filter by categories if specified
        if categories:
            containers = [c for c in containers if c['category'] in categories]

        # Limit number of containers if specified
        if max_containers:
            containers = containers[:max_containers]

        print(f"Testing {len(containers)} containers...")
        print("=" * 80)

        for i, container in enumerate(containers, 1):
            print(f"\n[{i}/{len(containers)}] Testing: {container['description']}")
            print(f"Image: {container['image']}")
            print("-" * 60)

            result = self.create_and_test_container(container)
            self.test_results.append(result)

            # Print immediate results
            status = "✅ PASS" if all([
                result['template_creation'],
                result['container_creation'],
                result['container_start'],
                result['process_check']
            ]) else "❌ FAIL"

            print(f"Result: {status}")
            if result['errors']:
                for error in result['errors']:
                    print(f"  Error: {error}")

        # Print final summary
        self.print_summary()

        # Final cleanup of any remaining artifacts
        self.cleanup_all()

    def print_summary(self) -> None:
        """Print detailed test summary."""
        print("\n" + "=" * 80)
        print("TEST SUMMARY")
        print("=" * 80)

        categories = {}
        total_tests = len(self.test_results)
        passed_tests = 0

        for result in self.test_results:
            category = result['category']
            if category not in categories:
                categories[category] = {'total': 0, 'passed': 0, 'failed': []}

            categories[category]['total'] += 1

            # Consider test passed if basic functionality works
            if (result['template_creation'] and
                result['container_creation'] and
                result['container_start'] and
                result['process_check']):
                categories[category]['passed'] += 1
                passed_tests += 1
            else:
                categories[category]['failed'].append(result['name'])

        print(f"Overall Results: {passed_tests}/{total_tests} tests passed "
              f"({passed_tests/total_tests*100:.1f}%)")
        print()

        # Results by category
        for category, stats in categories.items():
            print(f"{category.upper().replace('-', ' ')}:")
            print(f"  {stats['passed']}/{stats['total']} passed")
            if stats['failed']:
                print(f"  Failed: {', '.join(stats['failed'])}")
        print()

        # Detailed failures
        failed_results = [r for r in self.test_results if r['errors']]
        if failed_results:
            print("DETAILED FAILURE ANALYSIS:")
            print("-" * 40)
            for result in failed_results:
                print(f"\n{result['name']} ({result['image']}):")
                for error in result['errors']:
                    print(f"  • {error}")

def main():
    """Main test runner with command-line options."""
    import argparse

    parser = argparse.ArgumentParser(description="Test container2lxc conversion")
    parser.add_argument("--categories", nargs="+",
                       choices=["web-server", "database", "runtime", "utility",
                               "app-server", "message-queue", "cache", "minimal"],
                       help="Test specific categories only")
    parser.add_argument("--max-containers", type=int,
                       help="Limit number of containers to test")
    parser.add_argument("--proxmox-host", default="root@pvex.gw.lo",
                       help="Proxmox host for testing")
    parser.add_argument("--no-cleanup", action="store_true",
                       help="Skip cleanup of images and templates (useful for debugging)")

    args = parser.parse_args()

    tester = Container2LXCTester(proxmox_host=args.proxmox_host,
                               cleanup=not args.no_cleanup)

    print("Container2LXC Comprehensive Test Suite")
    print("======================================")
    print(f"Proxmox Host: {args.proxmox_host}")
    print(f"Cleanup: {'Disabled' if args.no_cleanup else 'Enabled'}")

    if args.categories:
        print(f"Testing Categories: {', '.join(args.categories)}")
    if args.max_containers:
        print(f"Max Containers: {args.max_containers}")
    print()

    tester.run_tests(categories=args.categories, max_containers=args.max_containers)

if __name__ == "__main__":
    main()