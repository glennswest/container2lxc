#!/usr/bin/env python3
"""
Test Runner for container2lxc
Runs automated tests on multiple common container images and generates a comprehensive report.

Usage:
    ./run_container_tests.py [options]

Example:
    ./run_container_tests.py
    ./run_container_tests.py --quick
    ./run_container_tests.py --containers debian:12,nginx:alpine
    ./run_container_tests.py --output-dir ./test_results
"""

import subprocess
import json
import time
import sys
import os
from typing import Dict, List, Optional, Tuple
from datetime import datetime
import argparse
from pathlib import Path
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class ContainerTestRunner:
    def __init__(self, proxmox_host: str = "root@pvex.gw.lo", max_parallel: int = 2):
        self.proxmox_host = proxmox_host
        self.max_parallel = max_parallel
        self.output_dir = Path("test_results")
        self.static_ip_base = "192.168.1.200"  # Will increment for each test
        self.current_ip_offset = 0
        self.ip_lock = threading.Lock()

        # Common container images to test
        self.container_sets = {
            "quick": [
                "nginx:alpine",
                "debian:12-slim",
                "ubuntu:22.04"
            ],
            "standard": [
                # Web servers
                "nginx:alpine",
                "nginx:latest",
                "httpd:2.4-alpine",

                # Base OS images
                "debian:12",
                "debian:12-slim",
                "ubuntu:22.04",
                "ubuntu:20.04",
                "alpine:3.18",

                # Red Hat family
                "registry.access.redhat.com/ubi9/ubi:latest",
                "registry.access.redhat.com/ubi9/ubi-minimal:latest",

                # Applications
                "redis:7-alpine",
                "postgres:15-alpine",
                "node:18-alpine",
                "python:3.11-alpine"
            ],
            "comprehensive": [
                # All standard containers plus more
                "nginx:alpine", "nginx:latest", "nginx:1.24",
                "httpd:2.4", "httpd:2.4-alpine",

                "debian:12", "debian:12-slim", "debian:11", "debian:11-slim",
                "ubuntu:22.04", "ubuntu:20.04", "ubuntu:18.04",
                "alpine:3.18", "alpine:3.17", "alpine:latest",

                "registry.access.redhat.com/ubi9/ubi:latest",
                "registry.access.redhat.com/ubi9/ubi-minimal:latest",
                "registry.access.redhat.com/ubi8/ubi:latest",

                "redis:7", "redis:7-alpine", "redis:6-alpine",
                "postgres:15", "postgres:15-alpine", "postgres:14-alpine",
                "mysql:8", "mysql:8-debian",

                "node:18", "node:18-alpine", "node:16-alpine",
                "python:3.11", "python:3.11-alpine", "python:3.10-alpine",
                "golang:1.21", "golang:1.21-alpine",

                "tomcat:10", "tomcat:10-alpine",
                "openjdk:17", "openjdk:17-alpine",

                "busybox:latest",
                "scratch"  # Special case - minimal container
            ]
        }

    def get_next_static_ip(self) -> str:
        """Get next available static IP for testing."""
        with self.ip_lock:
            base_parts = self.static_ip_base.split('.')
            base_ip = int(base_parts[3])
            new_ip = f"{'.'.join(base_parts[:3])}.{base_ip + self.current_ip_offset}"
            self.current_ip_offset += 1
            return new_ip

    def run_single_container_test(self, container_image: str) -> Dict:
        """Run test for a single container image."""
        logger.info(f"Starting test for {container_image}")

        # Get unique static IP for this test
        static_ip = self.get_next_static_ip()

        # Create safe filename from container name
        safe_name = container_image.replace(":", "_").replace("/", "_").replace(".", "_")
        output_file = self.output_dir / f"result_{safe_name}_{int(time.time())}.json"

        # Run the test
        cmd = [
            "./test_container2lxc.py",
            container_image,
            "--proxmox-host", self.proxmox_host,
            "--static-ip", static_ip,
            "--output", str(output_file)
        ]

        start_time = time.time()
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=900,  # 15 minutes per container
                check=False
            )

            duration = time.time() - start_time

            # Load the JSON result if the test completed
            test_result = None
            if output_file.exists():
                try:
                    with open(output_file, 'r') as f:
                        test_result = json.load(f)
                except Exception as e:
                    logger.error(f"Failed to load result file for {container_image}: {e}")

            return {
                "image": container_image,
                "success": result.returncode == 0,
                "exit_code": result.returncode,
                "duration": duration,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "result_file": str(output_file) if output_file.exists() else None,
                "detailed_results": test_result,
                "static_ip": static_ip
            }

        except subprocess.TimeoutExpired:
            duration = time.time() - start_time
            logger.error(f"Test for {container_image} timed out after 15 minutes")
            return {
                "image": container_image,
                "success": False,
                "exit_code": -1,
                "duration": duration,
                "stdout": "",
                "stderr": "Test timed out after 15 minutes",
                "result_file": None,
                "detailed_results": None,
                "static_ip": static_ip
            }
        except Exception as e:
            duration = time.time() - start_time
            logger.error(f"Test for {container_image} failed with exception: {e}")
            return {
                "image": container_image,
                "success": False,
                "exit_code": -2,
                "duration": duration,
                "stdout": "",
                "stderr": str(e),
                "result_file": None,
                "detailed_results": None,
                "static_ip": static_ip
            }

    def run_parallel_tests(self, container_images: List[str]) -> List[Dict]:
        """Run tests for multiple containers in parallel."""
        logger.info(f"Running tests for {len(container_images)} containers with max {self.max_parallel} parallel")

        results = []
        with ThreadPoolExecutor(max_workers=self.max_parallel) as executor:
            # Submit all tests
            future_to_image = {
                executor.submit(self.run_single_container_test, image): image
                for image in container_images
            }

            # Collect results as they complete
            for future in as_completed(future_to_image):
                image = future_to_image[future]
                try:
                    result = future.result()
                    results.append(result)

                    # Log progress
                    if result["success"]:
                        logger.info(f"✅ {image} - PASSED ({result['duration']:.1f}s)")
                    else:
                        logger.warning(f"❌ {image} - FAILED ({result['duration']:.1f}s)")

                except Exception as e:
                    logger.error(f"Exception in test for {image}: {e}")
                    results.append({
                        "image": image,
                        "success": False,
                        "exit_code": -3,
                        "duration": 0,
                        "stdout": "",
                        "stderr": f"Exception: {str(e)}",
                        "result_file": None,
                        "detailed_results": None,
                        "static_ip": "N/A"
                    })

        return results

    def generate_summary_report(self, all_results: List[Dict], output_file: Path):
        """Generate comprehensive summary report."""

        # Calculate overall statistics
        total_tests = len(all_results)
        successful_tests = sum(1 for r in all_results if r["success"])
        failed_tests = total_tests - successful_tests
        total_duration = sum(r["duration"] for r in all_results)

        # Detailed statistics from individual test results
        detailed_stats = {
            "total_containers": 0,
            "template_creation_success": 0,
            "boot_tests_passed": 0,
            "console_tests_passed": 0,
            "network_tests_passed": 0,
            "ssh_tests_passed": 0,
            "static_ip_working": 0,
            "dhcp_working": 0
        }

        container_details = []

        for result in all_results:
            container_info = {
                "image": result["image"],
                "overall_success": result["success"],
                "duration": result["duration"],
                "static_ip": result["static_ip"],
                "template_creation": "N/A",
                "static_boot": "N/A",
                "static_console": "N/A",
                "static_network": "N/A",
                "static_ssh": "N/A",
                "dhcp_boot": "N/A",
                "dhcp_console": "N/A",
                "dhcp_network": "N/A",
                "dhcp_ssh": "N/A",
                "notes": []
            }

            if result["detailed_results"]:
                detailed_stats["total_containers"] += 1
                dr = result["detailed_results"]

                # Template creation
                if dr.get("template_creation", {}).get("status") == "PASS":
                    detailed_stats["template_creation_success"] += 1
                    container_info["template_creation"] = "PASS"
                else:
                    container_info["template_creation"] = "FAIL"

                # Process static tests
                for test in dr.get("static_tests", []):
                    test_name = f"static_{test['test']}"
                    container_info[test_name] = test["status"]

                    if test["status"] == "PASS":
                        if test["test"] == "boot":
                            detailed_stats["boot_tests_passed"] += 1
                        elif test["test"] == "console":
                            detailed_stats["console_tests_passed"] += 1
                        elif test["test"] == "network":
                            detailed_stats["network_tests_passed"] += 1
                            detailed_stats["static_ip_working"] += 1
                        elif test["test"] == "ssh":
                            detailed_stats["ssh_tests_passed"] += 1

                # Process DHCP tests
                for test in dr.get("dhcp_tests", []):
                    test_name = f"dhcp_{test['test']}"
                    container_info[test_name] = test["status"]

                    if test["status"] == "PASS" and test["test"] == "network":
                        detailed_stats["dhcp_working"] += 1

            else:
                # Test failed completely
                container_info["notes"].append(result["stderr"][:100] + "..." if len(result["stderr"]) > 100 else result["stderr"])

            container_details.append(container_info)

        # Create summary report
        summary_report = {
            "test_run": {
                "timestamp": datetime.now().isoformat(),
                "total_containers": total_tests,
                "successful_tests": successful_tests,
                "failed_tests": failed_tests,
                "total_duration_minutes": total_duration / 60,
                "average_duration_minutes": (total_duration / total_tests) / 60 if total_tests > 0 else 0
            },
            "statistics": detailed_stats,
            "success_rates": {
                "overall_success_rate": (successful_tests / total_tests * 100) if total_tests > 0 else 0,
                "template_creation_rate": (detailed_stats["template_creation_success"] / detailed_stats["total_containers"] * 100) if detailed_stats["total_containers"] > 0 else 0,
                "boot_success_rate": (detailed_stats["boot_tests_passed"] / detailed_stats["total_containers"] * 100) if detailed_stats["total_containers"] > 0 else 0,
                "console_success_rate": (detailed_stats["console_tests_passed"] / detailed_stats["total_containers"] * 100) if detailed_stats["total_containers"] > 0 else 0,
                "network_success_rate": (detailed_stats["network_tests_passed"] / detailed_stats["total_containers"] * 100) if detailed_stats["total_containers"] > 0 else 0,
                "ssh_success_rate": (detailed_stats["ssh_tests_passed"] / detailed_stats["total_containers"] * 100) if detailed_stats["total_containers"] > 0 else 0,
                "static_ip_success_rate": (detailed_stats["static_ip_working"] / detailed_stats["total_containers"] * 100) if detailed_stats["total_containers"] > 0 else 0,
                "dhcp_success_rate": (detailed_stats["dhcp_working"] / detailed_stats["total_containers"] * 100) if detailed_stats["total_containers"] > 0 else 0
            },
            "container_results": container_details,
            "raw_results": all_results
        }

        # Save summary report
        with open(output_file, 'w') as f:
            json.dump(summary_report, f, indent=2)

        return summary_report

    def print_summary_table(self, summary_report: Dict):
        """Print a formatted summary table to console."""

        print("\n" + "="*100)
        print("CONTAINER2LXC TEST SUITE SUMMARY")
        print(f"Timestamp: {summary_report['test_run']['timestamp']}")
        print(f"Total Duration: {summary_report['test_run']['total_duration_minutes']:.1f} minutes")
        print("="*100)

        # Overall statistics
        tr = summary_report['test_run']
        sr = summary_report['success_rates']

        print(f"\nOVERALL RESULTS:")
        print(f"  Total Containers Tested: {tr['total_containers']}")
        print(f"  Successful Tests: {tr['successful_tests']} ({sr['overall_success_rate']:.1f}%)")
        print(f"  Failed Tests: {tr['failed_tests']}")
        print(f"  Average Test Duration: {tr['average_duration_minutes']:.1f} minutes")

        print(f"\nFUNCTIONALITY SUCCESS RATES:")
        print(f"  Template Creation: {sr['template_creation_rate']:.1f}%")
        print(f"  Container Boot: {sr['boot_success_rate']:.1f}%")
        print(f"  Console Access: {sr['console_success_rate']:.1f}%")
        print(f"  Network Configuration: {sr['network_success_rate']:.1f}%")
        print(f"  SSH Access: {sr['ssh_success_rate']:.1f}%")
        print(f"  Static IP: {sr['static_ip_success_rate']:.1f}%")
        print(f"  DHCP: {sr['dhcp_success_rate']:.1f}%")

        # Detailed results table
        print(f"\nDETAILED RESULTS:")
        print(f"{'Container Image':<40} {'Overall':<8} {'Template':<9} {'Boot':<6} {'Console':<8} {'Network':<8} {'SSH':<6} {'Duration':<8}")
        print("-" * 100)

        for container in summary_report['container_results']:
            # Use static test results for the summary (most important)
            boot = container.get('static_boot', 'N/A')[:4]
            console = container.get('static_console', 'N/A')[:4]
            network = container.get('static_network', 'N/A')[:4]
            ssh = container.get('static_ssh', 'N/A')[:4]

            overall = "PASS" if container['overall_success'] else "FAIL"
            template = container.get('template_creation', 'N/A')[:4]
            duration = f"{container['duration']:.1f}m"

            row = f"{container['image'][:39]:<40} {overall:<8} {template:<9} {boot:<6} {console:<8} {network:<8} {ssh:<6} {duration:<8}"
            print(row)

        # Problem containers
        failed_containers = [c for c in summary_report['container_results'] if not c['overall_success']]
        if failed_containers:
            print(f"\nFAILED CONTAINERS ({len(failed_containers)}):")
            for container in failed_containers:
                print(f"  ❌ {container['image']}")
                if container.get('notes'):
                    for note in container['notes'][:2]:  # Show first 2 notes
                        print(f"     {note}")

    def run_test_suite(self, container_set: str = "standard", custom_containers: List[str] = None):
        """Run the complete test suite."""

        # Determine which containers to test
        if custom_containers:
            containers_to_test = custom_containers
            set_name = "custom"
        else:
            containers_to_test = self.container_sets.get(container_set, self.container_sets["standard"])
            set_name = container_set

        logger.info(f"Starting {set_name} test suite with {len(containers_to_test)} containers")

        # Create output directory
        self.output_dir.mkdir(exist_ok=True)

        # Run tests
        start_time = time.time()
        all_results = self.run_parallel_tests(containers_to_test)
        total_duration = time.time() - start_time

        # Generate summary report
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        summary_file = self.output_dir / f"test_summary_{set_name}_{timestamp}.json"
        summary_report = self.generate_summary_report(all_results, summary_file)

        # Print results
        self.print_summary_table(summary_report)

        print(f"\n📄 Detailed results saved to: {summary_file}")
        print(f"📁 Individual test results in: {self.output_dir}")

        # Return summary for programmatic use
        return summary_report

def main():
    parser = argparse.ArgumentParser(description="Run comprehensive tests on multiple container images")
    parser.add_argument("--set", choices=["quick", "standard", "comprehensive"], default="standard",
                        help="Predefined set of containers to test")
    parser.add_argument("--containers", help="Comma-separated list of specific containers to test")
    parser.add_argument("--proxmox-host", default="root@pvex.gw.lo",
                        help="Proxmox host SSH connection string")
    parser.add_argument("--parallel", type=int, default=2,
                        help="Maximum number of parallel tests (default: 2)")
    parser.add_argument("--output-dir", default="test_results",
                        help="Directory to store test results")
    parser.add_argument("--list-containers", action="store_true",
                        help="List available container sets and exit")

    args = parser.parse_args()

    # Initialize test runner
    runner = ContainerTestRunner(args.proxmox_host, args.parallel)
    runner.output_dir = Path(args.output_dir)

    # List containers if requested
    if args.list_containers:
        print("Available container sets:")
        for set_name, containers in runner.container_sets.items():
            print(f"\n{set_name.upper()} ({len(containers)} containers):")
            for container in containers:
                print(f"  - {container}")
        return

    # Parse custom containers
    custom_containers = None
    if args.containers:
        custom_containers = [c.strip() for c in args.containers.split(",")]

    try:
        # Run test suite
        summary = runner.run_test_suite(args.set, custom_containers)

        # Exit with appropriate code
        if summary['test_run']['failed_tests'] > 0:
            sys.exit(1)
        else:
            sys.exit(0)

    except KeyboardInterrupt:
        logger.info("Test suite interrupted by user")
        sys.exit(130)
    except Exception as e:
        logger.error(f"Test suite failed with error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()