# Container2LXC Test Runner - Example Output

## Command
```bash
./run_container_tests.py --set quick --parallel 1 --output-dir example_results
```

## Expected Console Output
```
================================================================================
CONTAINER2LXC TEST SUITE SUMMARY
Timestamp: 2025-09-24T21:25:15.123456
Total Duration: 12.5 minutes
================================================================================

OVERALL RESULTS:
  Total Containers Tested: 3
  Successful Tests: 2 (66.7%)
  Failed Tests: 1
  Average Test Duration: 4.2 minutes

FUNCTIONALITY SUCCESS RATES:
  Template Creation: 100.0%
  Container Boot: 100.0%
  Console Access: 100.0%
  Network Configuration: 100.0%
  SSH Access: 33.3%
  Static IP: 100.0%
  DHCP: 100.0%

DETAILED RESULTS:
Container Image                          Overall  Template  Boot   Console  Network  SSH    Duration
----------------------------------------------------------------------------------------------------
nginx:alpine                             PASS     PASS      PASS   PASS     PASS     FAIL   3.2m
debian:12-slim                           PASS     PASS      PASS   PASS     PASS     PASS   4.8m
ubuntu:22.04                             PASS     PASS      PASS   PASS     PASS     PART   4.6m

📄 Detailed results saved to: example_results/test_summary_quick_20250924_212515.json
📁 Individual test results in: example_results
```

## Generated Files

### Directory Structure
```
example_results/
├── test_summary_quick_20250924_212515.json    # Comprehensive summary
├── result_nginx_alpine_1727215515.json        # Individual test result
├── result_debian_12-slim_1727215518.json      # Individual test result
└── result_ubuntu_22_04_1727215521.json        # Individual test result
```

### Summary Report Structure (JSON)
```json
{
  "test_run": {
    "timestamp": "2025-09-24T21:25:15.123456",
    "total_containers": 3,
    "successful_tests": 2,
    "failed_tests": 1,
    "total_duration_minutes": 12.5,
    "average_duration_minutes": 4.2
  },
  "statistics": {
    "total_containers": 3,
    "template_creation_success": 3,
    "boot_tests_passed": 3,
    "console_tests_passed": 3,
    "network_tests_passed": 3,
    "ssh_tests_passed": 1,
    "static_ip_working": 3,
    "dhcp_working": 3
  },
  "success_rates": {
    "overall_success_rate": 66.7,
    "template_creation_rate": 100.0,
    "boot_success_rate": 100.0,
    "console_success_rate": 100.0,
    "network_success_rate": 100.0,
    "ssh_success_rate": 33.3,
    "static_ip_success_rate": 100.0,
    "dhcp_success_rate": 100.0
  },
  "container_results": [
    {
      "image": "nginx:alpine",
      "overall_success": true,
      "duration": 3.2,
      "static_ip": "192.168.1.200",
      "template_creation": "PASS",
      "static_boot": "PASS",
      "static_console": "PASS",
      "static_network": "PASS",
      "static_ssh": "FAIL",
      "dhcp_boot": "PASS",
      "dhcp_console": "PASS",
      "dhcp_network": "PASS",
      "dhcp_ssh": "FAIL",
      "notes": []
    }
  ]
}
```

## Usage Examples

### Quick Test (3 containers)
```bash
./run_container_tests.py --set quick
```

### Standard Test Suite (14 containers)
```bash
./run_container_tests.py --set standard --parallel 3
```

### Comprehensive Test Suite (40 containers)
```bash
./run_container_tests.py --set comprehensive --parallel 4 --output-dir comprehensive_results
```

### Custom Container List
```bash
./run_container_tests.py --containers "nginx:alpine,debian:12,ubuntu:22.04,registry.access.redhat.com/ubi9/ubi:latest"
```

### Single Container Test
```bash
./run_container_tests.py --containers "postgres:15-alpine"
```

## Test Results Interpretation

- **Overall Success**: Container passed all critical tests (boot, console, network)
- **Template Creation**: container2lxc script successfully created LXC template
- **Boot**: Container starts and runs stably for 30+ seconds
- **Console**: Command execution works via `pct exec`
- **Network**: IP assignment and routing configured correctly
- **SSH**: SSH service running and accessible (PASS/PARTIAL/FAIL)

## Exit Codes
- `0`: All tests passed
- `1`: Some tests failed
- `130`: Interrupted by user (Ctrl+C)