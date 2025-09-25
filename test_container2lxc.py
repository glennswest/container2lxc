#!/usr/bin/env python3
"""
Automated Test Suite for container2lxc
Tests containers created by the container2lxc script to verify functionality.

Usage:
    ./test_container2lxc.py <docker_image_url>

Example:
    ./test_container2lxc.py nginx:alpine
    ./test_container2lxc.py registry.access.redhat.com/ubi9/ubi:latest
"""

import subprocess
import json
import time
import sys
import os
import socket
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime
import argparse
from pathlib import Path

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class ContainerTester:
    def __init__(self, proxmox_host: str = "root@pvex.gw.lo"):
        self.proxmox_host = proxmox_host
        self.test_results = {}
        self.test_container_id = None
        self.test_dhcp_container_id = None
        self.static_ip = "192.168.1.199"  # Test static IP
        self.dhcp_ip_range = "192.168.1.0/24"  # Expected DHCP range
        self.gateway = "192.168.1.1"

    def run_command(self, cmd: List[str], timeout: int = 30) -> Tuple[bool, str, str]:
        """Run a command and return success, stdout, stderr."""
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False
            )
            return result.returncode == 0, result.stdout, result.stderr
        except subprocess.TimeoutExpired:
            return False, "", f"Command timed out after {timeout} seconds"
        except Exception as e:
            return False, "", str(e)

    def ssh_command(self, cmd: str, timeout: int = 30) -> Tuple[bool, str, str]:
        """Run command on Proxmox host via SSH."""
        full_cmd = ["ssh", self.proxmox_host, cmd]
        return self.run_command(full_cmd, timeout)

    def pct_exec(self, container_id: int, cmd: str, timeout: int = 30) -> Tuple[bool, str, str]:
        """Execute command inside LXC container."""
        pct_cmd = f"pct exec {container_id} -- {cmd}"
        return self.ssh_command(pct_cmd, timeout)

    def get_next_available_vmid(self) -> int:
        """Find next available VMID starting from 500."""
        success, stdout, stderr = self.ssh_command("pct list")
        if not success:
            logger.error(f"Failed to list containers: {stderr}")
            return 500

        used_ids = set()
        for line in stdout.split('\n')[1:]:  # Skip header
            if line.strip():
                parts = line.split()
                if parts:
                    try:
                        used_ids.add(int(parts[0]))
                    except ValueError:
                        continue

        # Start from 500 to avoid conflicts with existing containers
        for vmid in range(500, 1000):
            if vmid not in used_ids:
                return vmid

        raise RuntimeError("No available VMID found in range 500-999")

    def create_container_with_container2lxc(self, docker_image: str) -> Tuple[bool, str]:
        """Create LXC template using container2lxc script."""
        logger.info(f"Creating template from {docker_image}")

        # Generate template name from docker image
        template_name = docker_image.replace(":", "_").replace("/", "_").replace(".", "_")
        template_name = f"test_{template_name}_{int(time.time())}"

        # Run container2lxc script
        success, stdout, stderr = self.run_command([
            "./container2lxc.py",
            docker_image,
            "-n", template_name,
            "-v"
        ], timeout=300)  # 5 minutes timeout

        if success:
            logger.info(f"Template {template_name} created successfully")
            return True, template_name
        else:
            logger.error(f"Failed to create template: {stderr}")
            return False, ""

    def create_test_containers(self, template_name: str) -> Tuple[bool, int, int]:
        """Create test containers with static IP and DHCP."""
        # Get available VMIDs
        static_vmid = self.get_next_available_vmid()
        dhcp_vmid = static_vmid + 1

        # Create static IP container
        logger.info(f"Creating static IP container {static_vmid}")
        static_cmd = (
            f"pct create {static_vmid} local:vztmpl/{template_name}.tar.gz "
            f"--hostname test-static --memory 512 --cores 1 "
            f"--net0 name=eth0,bridge=vmbr0,ip={self.static_ip}/24,gw={self.gateway} "
            f"--rootfs local-lvm:8 --unprivileged 1"
        )
        success, stdout, stderr = self.ssh_command(static_cmd, timeout=120)
        if not success:
            logger.error(f"Failed to create static container: {stderr}")
            return False, 0, 0

        # Create DHCP container
        logger.info(f"Creating DHCP container {dhcp_vmid}")
        dhcp_cmd = (
            f"pct create {dhcp_vmid} local:vztmpl/{template_name}.tar.gz "
            f"--hostname test-dhcp --memory 512 --cores 1 "
            f"--net0 name=eth0,bridge=vmbr0,ip=dhcp "
            f"--rootfs local-lvm:8 --unprivileged 1"
        )
        success, stdout, stderr = self.ssh_command(dhcp_cmd, timeout=120)
        if not success:
            logger.error(f"Failed to create DHCP container: {stderr}")
            # Cleanup static container
            self.ssh_command(f"pct destroy {static_vmid}")
            return False, 0, 0

        return True, static_vmid, dhcp_vmid

    def test_container_boot(self, container_id: int, test_type: str) -> Dict:
        """Test if container boots and stays running."""
        result = {"test": "boot", "type": test_type, "status": "FAIL", "details": ""}

        # Start container
        logger.info(f"Starting {test_type} container {container_id}")
        success, stdout, stderr = self.ssh_command(f"pct start {container_id}")
        if not success:
            result["details"] = f"Failed to start: {stderr}"
            return result

        # Wait for container to boot
        time.sleep(10)

        # Check if container is running
        success, stdout, stderr = self.ssh_command(f"pct status {container_id}")
        if not success or "running" not in stdout.lower():
            result["details"] = f"Container not running after start: {stdout}"
            return result

        # Wait longer and check stability
        time.sleep(20)
        success, stdout, stderr = self.ssh_command(f"pct status {container_id}")
        if not success or "running" not in stdout.lower():
            result["details"] = f"Container crashed after 30 seconds: {stdout}"
            return result

        result["status"] = "PASS"
        result["details"] = "Container boots and stays running"
        return result

    def test_console_access(self, container_id: int, test_type: str) -> Dict:
        """Test console access to container."""
        result = {"test": "console", "type": test_type, "status": "FAIL", "details": ""}

        # Test basic command execution
        success, stdout, stderr = self.pct_exec(container_id, "echo 'console test'", timeout=10)
        if not success:
            result["details"] = f"Console command failed: {stderr}"
            return result

        if "console test" not in stdout:
            result["details"] = f"Console output unexpected: {stdout}"
            return result

        # Test system info access
        success, stdout, stderr = self.pct_exec(container_id, "uname -a", timeout=10)
        if not success:
            result["details"] = f"System command failed: {stderr}"
            return result

        result["status"] = "PASS"
        result["details"] = f"Console working, system: {stdout.strip()[:50]}..."
        return result

    def test_network_connectivity(self, container_id: int, test_type: str, expected_ip: str = None) -> Dict:
        """Test network configuration and connectivity."""
        result = {"test": "network", "type": test_type, "status": "FAIL", "details": ""}

        # Get IP address
        success, stdout, stderr = self.pct_exec(container_id, "ip addr show eth0", timeout=10)
        if not success:
            result["details"] = f"Failed to get network info: {stderr}"
            return result

        # Extract IP address
        import re
        ip_match = re.search(r'inet (\d+\.\d+\.\d+\.\d+)/\d+', stdout)
        if not ip_match:
            result["details"] = "No IP address found on eth0"
            return result

        actual_ip = ip_match.group(1)

        # For static IP, verify it matches expected
        if test_type == "static" and expected_ip:
            if actual_ip != expected_ip:
                result["details"] = f"Static IP mismatch: expected {expected_ip}, got {actual_ip}"
                return result

        # For DHCP, verify IP is in expected range
        if test_type == "dhcp":
            if not actual_ip.startswith("192.168.1."):
                result["details"] = f"DHCP IP outside expected range: {actual_ip}"
                return result

        # Test routing
        success, stdout, stderr = self.pct_exec(container_id, "ip route show", timeout=10)
        if not success:
            result["details"] = f"Failed to get routing info: {stderr}"
            return result

        if "default via" not in stdout:
            result["details"] = "No default route configured"
            return result

        # Test connectivity to gateway (if ping is available)
        success, stdout, stderr = self.pct_exec(container_id, f"ping -c 1 -W 3 {self.gateway}", timeout=10)
        gateway_reachable = success and "1 received" in stdout

        result["status"] = "PASS"
        result["details"] = f"IP: {actual_ip}, Gateway: {'reachable' if gateway_reachable else 'not tested'}"
        return result

    def test_ssh_access(self, container_id: int, test_type: str) -> Dict:
        """Test SSH access to container."""
        result = {"test": "ssh", "type": test_type, "status": "FAIL", "details": ""}

        # First check if SSH service is running
        success, stdout, stderr = self.pct_exec(container_id, "systemctl is-active sshd", timeout=10)
        if success and "active" in stdout:
            ssh_status = "running"
        else:
            # Try alternative SSH service names
            success, stdout, stderr = self.pct_exec(container_id, "systemctl is-active ssh", timeout=10)
            if success and "active" in stdout:
                ssh_status = "running"
            else:
                ssh_status = "not running"

        # Check if SSH port is listening
        success, stdout, stderr = self.pct_exec(container_id, "ss -tlnp | grep :22", timeout=10)
        port_22_open = success and ":22" in stdout

        if ssh_status == "running" and port_22_open:
            result["status"] = "PASS"
            result["details"] = "SSH service active and port 22 open"
        elif ssh_status == "running":
            result["status"] = "PARTIAL"
            result["details"] = "SSH service active but port 22 not detected"
        elif port_22_open:
            result["status"] = "PARTIAL"
            result["details"] = "Port 22 open but SSH service not detected as active"
        else:
            result["status"] = "FAIL"
            result["details"] = "SSH service not running and port 22 not open"

        return result

    def cleanup_containers(self):
        """Clean up test containers."""
        if self.test_container_id:
            logger.info(f"Cleaning up static container {self.test_container_id}")
            self.ssh_command(f"pct stop {self.test_container_id}")
            self.ssh_command(f"pct destroy {self.test_container_id}")

        if self.test_dhcp_container_id:
            logger.info(f"Cleaning up DHCP container {self.test_dhcp_container_id}")
            self.ssh_command(f"pct stop {self.test_dhcp_container_id}")
            self.ssh_command(f"pct destroy {self.test_dhcp_container_id}")

    def run_full_test_suite(self, docker_image: str) -> Dict:
        """Run complete test suite for a Docker image."""
        logger.info(f"Starting full test suite for {docker_image}")

        suite_results = {
            "image": docker_image,
            "timestamp": datetime.now().isoformat(),
            "template_creation": {"status": "FAIL", "details": ""},
            "static_tests": [],
            "dhcp_tests": [],
            "summary": {"total": 0, "passed": 0, "failed": 0, "partial": 0}
        }

        try:
            # Step 1: Create template with container2lxc
            success, template_name = self.create_container_with_container2lxc(docker_image)
            if not success:
                suite_results["template_creation"]["details"] = "Failed to create template"
                return suite_results

            suite_results["template_creation"]["status"] = "PASS"
            suite_results["template_creation"]["details"] = f"Template {template_name} created"

            # Step 2: Create test containers
            success, static_vmid, dhcp_vmid = self.create_test_containers(template_name)
            if not success:
                suite_results["template_creation"]["details"] += " but container creation failed"
                return suite_results

            self.test_container_id = static_vmid
            self.test_dhcp_container_id = dhcp_vmid

            # Step 3: Test static IP container
            logger.info("Testing static IP container")
            static_tests = [
                self.test_container_boot(static_vmid, "static"),
                self.test_console_access(static_vmid, "static"),
                self.test_network_connectivity(static_vmid, "static", self.static_ip),
                self.test_ssh_access(static_vmid, "static")
            ]
            suite_results["static_tests"] = static_tests

            # Step 4: Test DHCP container
            logger.info("Testing DHCP container")
            dhcp_tests = [
                self.test_container_boot(dhcp_vmid, "dhcp"),
                self.test_console_access(dhcp_vmid, "dhcp"),
                self.test_network_connectivity(dhcp_vmid, "dhcp"),
                self.test_ssh_access(dhcp_vmid, "dhcp")
            ]
            suite_results["dhcp_tests"] = dhcp_tests

            # Step 5: Calculate summary
            all_tests = static_tests + dhcp_tests
            suite_results["summary"]["total"] = len(all_tests)
            for test in all_tests:
                if test["status"] == "PASS":
                    suite_results["summary"]["passed"] += 1
                elif test["status"] == "PARTIAL":
                    suite_results["summary"]["partial"] += 1
                else:
                    suite_results["summary"]["failed"] += 1

        except Exception as e:
            logger.error(f"Test suite failed with exception: {e}")
            suite_results["error"] = str(e)

        finally:
            # Cleanup
            self.cleanup_containers()

        return suite_results

    def print_results_table(self, results: Dict):
        """Print test results in a formatted table."""
        print("\n" + "="*80)
        print(f"TEST RESULTS FOR: {results['image']}")
        print(f"Timestamp: {results['timestamp']}")
        print("="*80)

        # Template creation status
        template_status = results["template_creation"]["status"]
        print(f"Template Creation: {template_status} - {results['template_creation']['details']}")

        if template_status != "PASS":
            return

        # Test results table
        print("\nTest Results:")
        print(f"{'Test Type':<15} {'Network':<10} {'Boot':<8} {'Console':<10} {'Network':<10} {'SSH':<8}")
        print("-" * 70)

        for test_type, tests in [("Static IP", results["static_tests"]), ("DHCP", results["dhcp_tests"])]:
            if not tests:
                continue

            row = f"{test_type:<15} "
            row += f"{test_type.split()[0]:<10} "

            # Extract results by test name
            test_results = {test["test"]: test["status"] for test in tests}

            row += f"{test_results.get('boot', 'N/A'):<8} "
            row += f"{test_results.get('console', 'N/A'):<10} "
            row += f"{test_results.get('network', 'N/A'):<10} "
            row += f"{test_results.get('ssh', 'N/A'):<8}"

            print(row)

        # Summary
        summary = results["summary"]
        print(f"\nSummary: {summary['passed']}/{summary['total']} tests passed")
        if summary['partial'] > 0:
            print(f"         {summary['partial']} tests partially passed")
        if summary['failed'] > 0:
            print(f"         {summary['failed']} tests failed")

        # Detailed results
        print("\nDetailed Results:")
        for test_type, tests in [("Static IP", results["static_tests"]), ("DHCP", results["dhcp_tests"])]:
            if not tests:
                continue
            print(f"\n{test_type} Container:")
            for test in tests:
                status_symbol = "✅" if test["status"] == "PASS" else "⚠️" if test["status"] == "PARTIAL" else "❌"
                print(f"  {status_symbol} {test['test'].title()}: {test['details']}")

def main():
    parser = argparse.ArgumentParser(description="Test containers created by container2lxc")
    parser.add_argument("docker_image", help="Docker image URL (same as container2lxc input)")
    parser.add_argument("--proxmox-host", default="root@pvex.gw.lo", help="Proxmox host SSH connection string")
    parser.add_argument("--static-ip", default="192.168.1.199", help="Static IP to use for testing")
    parser.add_argument("--output", "-o", help="Save results to JSON file")

    args = parser.parse_args()

    # Initialize tester
    tester = ContainerTester(args.proxmox_host)
    if args.static_ip:
        tester.static_ip = args.static_ip

    # Run tests
    try:
        results = tester.run_full_test_suite(args.docker_image)

        # Print results
        tester.print_results_table(results)

        # Save to file if requested
        if args.output:
            with open(args.output, 'w') as f:
                json.dump(results, f, indent=2)
            print(f"\nResults saved to {args.output}")

        # Exit with appropriate code
        if results["summary"]["failed"] > 0:
            sys.exit(1)
        elif results["summary"]["partial"] > 0:
            sys.exit(2)
        else:
            sys.exit(0)

    except KeyboardInterrupt:
        logger.info("Test interrupted by user")
        tester.cleanup_containers()
        sys.exit(130)
    except Exception as e:
        logger.error(f"Test failed with error: {e}")
        tester.cleanup_containers()
        sys.exit(1)

if __name__ == "__main__":
    main()