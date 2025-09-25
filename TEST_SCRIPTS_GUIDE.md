# Container2LXC Testing Guide

## 🧪 Available Test Scripts

### 1. Individual Container Test
**Script**: `test_container2lxc.py`
**Purpose**: Test a single container image
**Duration**: 3-5 minutes per container

```bash
# Test specific container
./test_container2lxc.py nginx:alpine

# Test with custom static IP
./test_container2lxc.py debian:12 --static-ip 192.168.1.150

# Save results to file
./test_container2lxc.py ubuntu:22.04 --output results.json

# Test UBI9 container (our fixed container)
./test_container2lxc.py registry.access.redhat.com/ubi9/ubi:latest
```

### 2. Multi-Container Test Runner
**Script**: `run_container_tests.py`
**Purpose**: Test multiple containers with comprehensive reporting
**Duration**: Variable based on container set

```bash
# Quick test (3 containers)
./run_container_tests.py --set quick

# Standard test (14 containers)
./run_container_tests.py --set standard --parallel 3

# Comprehensive test (40+ containers)
./run_container_tests.py --set comprehensive --parallel 4

# Custom containers
./run_container_tests.py --containers "nginx:alpine,debian:12,ubuntu:22.04"

# List available container sets
./run_container_tests.py --list-containers
```

### 3. Quick Test Shell Script
**Script**: `run_quick_test.sh`
**Purpose**: Easy-to-use quick validation
**Duration**: 10-15 minutes

```bash
# Default quick test
./run_quick_test.sh

# Standard test set
./run_quick_test.sh -s standard

# Custom containers
./run_quick_test.sh -c "nginx:alpine,debian:12"

# Sequential testing (safer for limited resources)
./run_quick_test.sh -p 1
```

### 4. Comprehensive Test Shell Script
**Script**: `run_comprehensive_test.sh`
**Purpose**: Full production validation with extensive logging
**Duration**: 2-4 hours

```bash
# Full comprehensive test
./run_comprehensive_test.sh

# With custom parallelism
./run_comprehensive_test.sh -p 4

# With custom timeout (2 hours)
./run_comprehensive_test.sh -t 7200

# Conservative settings for limited resources
./run_comprehensive_test.sh -p 2 -t 3600
```

## 📊 Test Coverage

### Container Sets

**Quick (3 containers)**:
- `nginx:alpine`
- `debian:12-slim`
- `ubuntu:22.04`

**Standard (14 containers)**:
- Web servers: nginx:alpine, nginx:latest, httpd:2.4-alpine
- Base OS: debian:12, debian:12-slim, ubuntu:22.04, ubuntu:20.04, alpine:3.18
- Red Hat: ubi9/ubi:latest, ubi9/ubi-minimal:latest
- Applications: redis:7-alpine, postgres:15-alpine, node:18-alpine, python:3.11-alpine

**Comprehensive (40+ containers)**:
- All standard containers plus:
- Multiple versions of each base OS
- Various application stacks (databases, runtimes, web servers)
- Different architectures and variants
- Edge cases (busybox, scratch)

### Test Types Per Container

**For Each Container (8 total tests)**:
1. **Template Creation** - container2lxc conversion
2. **Static IP Container**:
   - Boot test (starts and stays running 30+ seconds)
   - Console test (command execution via `pct exec`)
   - Network test (IP assignment, routing, connectivity)
   - SSH test (service availability)
3. **DHCP Container**:
   - Boot test
   - Console test
   - Network test
   - SSH test

## 📈 Success Metrics

### Key Performance Indicators
- **Template Creation Rate**: Should be 100%
- **Boot Success Rate**: Should be >95%
- **Console Access Rate**: Should be 100%
- **Network Configuration Rate**: Should be >90%
- **SSH Access Rate**: Variable (depends on container image)
- **Static IP Success Rate**: Should be >90% (validates our UBI9 fixes)
- **DHCP Success Rate**: Should be >90%

### Expected Results
- **Minimal containers** (alpine, nginx:alpine): Boot, console, network ✅ | SSH ❌ (expected)
- **Base OS containers** (debian, ubuntu): All tests ✅
- **Application containers**: Boot, console, network ✅ | SSH variable
- **UBI9 containers**: All tests ✅ (validates our static IP fixes)

## 🚀 Recommended Testing Workflow

### 1. Development Testing
```bash
# Quick validation during development
./run_quick_test.sh
```

### 2. Feature Testing
```bash
# Test specific container types
./test_container2lxc.py registry.access.redhat.com/ubi9/ubi:latest
./test_container2lxc.py nginx:alpine
./test_container2lxc.py debian:12
```

### 3. Integration Testing
```bash
# Standard test for pull request validation
./run_quick_test.sh -s standard
```

### 4. Production Validation
```bash
# Full comprehensive test before release
./run_comprehensive_test.sh
```

## 📁 Output Structure

### Individual Test Results
```
results/
├── result_nginx_alpine_1234567890.json       # Individual container result
├── result_debian_12_1234567891.json          # Individual container result
└── test_summary_quick_1234567890.json        # Aggregated summary
```

### Comprehensive Test Results
```
comprehensive_test_results_20250924_143022/
├── test_summary_comprehensive_20250924_143022.json  # Main summary
├── result_nginx_alpine_1234567890.json              # Individual results
├── result_debian_12_1234567891.json                 # Individual results
└── ...40+ more result files

comprehensive_test_logs/
└── comprehensive_test_20250924_143022.log           # Detailed execution log
```

## 🔧 Configuration Options

### Environment Variables
```bash
export PROXMOX_HOST="root@your-proxmox.local"  # Override default Proxmox host
export STATIC_IP_BASE="10.0.0.200"            # Override static IP range
export PARALLEL_JOBS=4                         # Override parallel execution
```

### Common Options
- `--parallel N`: Number of parallel test jobs
- `--timeout N`: Test timeout in seconds
- `--output-dir DIR`: Custom output directory
- `--static-ip IP`: Custom static IP for testing
- `--proxmox-host HOST`: Custom Proxmox host

## 🎯 Best Practices

### Resource Management
- **Limited Resources**: Use `--parallel 1` for sequential testing
- **High Performance**: Use `--parallel 4` or higher
- **Memory Constraints**: Monitor Proxmox storage during comprehensive tests

### Time Management
- **Quick Validation**: Use quick test (10-15 minutes)
- **Thorough Testing**: Use standard test (45-60 minutes)
- **Full Validation**: Use comprehensive test (2-4 hours)

### Error Handling
- Tests automatically cleanup containers on failure
- Partial results saved even if test suite fails
- Individual container failures don't stop the suite
- Comprehensive logging for debugging

## 🏆 Success Criteria

A successful test run should show:
- ✅ 100% template creation success
- ✅ >95% boot success rate
- ✅ 100% console access rate
- ✅ >90% network configuration success
- ✅ Static IP working for supported containers
- ✅ DHCP fallback working
- ⚠️ SSH variable (depends on container image)

This validates that container2lxc is production-ready! 🚀