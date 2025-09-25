#!/bin/bash
set -e

# Quick Container2LXC Test Runner
# This script runs a quick test suite for rapid validation

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
RESULTS_DIR="${SCRIPT_DIR}/quick_test_results_${TIMESTAMP}"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Function to log colored output
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

# Function to show usage
usage() {
    cat << EOF
Usage: $0 [OPTIONS]

Run quick container2lxc test suite (3 containers: nginx:alpine, debian:12-slim, ubuntu:22.04)

OPTIONS:
    -p, --parallel NUM     Number of parallel jobs (default: 2)
    -s, --set SET          Test set: quick, standard (default: quick)
    -c, --containers LIST  Custom container list (comma-separated)
    -h, --help             Show this help message

EXAMPLES:
    $0                                    # Quick test (3 containers)
    $0 -s standard                        # Standard test (14 containers)
    $0 -c "nginx:alpine,debian:12"        # Custom containers
    $0 -p 1                               # Sequential testing

Expected duration:
  - Quick: ~10-15 minutes
  - Standard: ~45-60 minutes
EOF
}

# Default values
PARALLEL_JOBS=2
TEST_SET="quick"
CUSTOM_CONTAINERS=""

# Parse command line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -p|--parallel)
            PARALLEL_JOBS="$2"
            shift 2
            ;;
        -s|--set)
            TEST_SET="$2"
            shift 2
            ;;
        -c|--containers)
            CUSTOM_CONTAINERS="$2"
            shift 2
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            log_error "Unknown option: $1"
            usage
            exit 1
            ;;
    esac
done

# Validate test set
if [[ ! "$TEST_SET" =~ ^(quick|standard)$ ]]; then
    log_error "Invalid test set. Must be 'quick' or 'standard'"
    exit 1
fi

# Main execution
main() {
    log_info "🚀 Starting ${TEST_SET^} Container2LXC Test Suite"
    log_info "=============================================="

    # Check prerequisites
    if [[ ! -f "container2lxc.py" ]]; then
        log_error "container2lxc.py not found. Please run from the project directory."
        exit 1
    fi

    if [[ ! -f "run_container_tests.py" ]]; then
        log_error "run_container_tests.py not found. Test runner missing."
        exit 1
    fi

    # Make sure scripts are executable
    chmod +x container2lxc.py run_container_tests.py

    # Create results directory
    mkdir -p "$RESULTS_DIR"
    log_info "Results will be saved to: $RESULTS_DIR"

    # Build command
    local cmd=(
        "./run_container_tests.py"
        "--parallel" "$PARALLEL_JOBS"
        "--output-dir" "$RESULTS_DIR"
        "--proxmox-host" "root@pvex.gw.lo"
    )

    if [[ -n "$CUSTOM_CONTAINERS" ]]; then
        cmd+=("--containers" "$CUSTOM_CONTAINERS")
        log_info "Testing custom containers: $CUSTOM_CONTAINERS"
    else
        cmd+=("--set" "$TEST_SET")
        log_info "Testing $TEST_SET container set"
    fi

    log_info "Parallel jobs: $PARALLEL_JOBS"

    # Show expected containers
    if [[ -z "$CUSTOM_CONTAINERS" ]]; then
        log_info "Listing containers in $TEST_SET set..."
        ./run_container_tests.py --list-containers | grep -A 20 "${TEST_SET^^}" | head -20
    fi

    echo
    read -p "Continue with test? (y/N): " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        log_info "Test cancelled by user"
        exit 0
    fi

    # Run the test
    log_info "Starting test execution..."
    local start_time=$(date +%s)

    if "${cmd[@]}"; then
        local end_time=$(date +%s)
        local duration=$((end_time - start_time))

        log_success "✅ Test completed successfully in ${duration}s ($(($duration / 60))m)"

        # Show summary if available
        local summary_file=$(find "$RESULTS_DIR" -name "test_summary_*.json" -type f | head -1)
        if [[ -n "$summary_file" && -f "$summary_file" ]]; then
            log_info "📊 Quick Summary:"
            python3 -c "
import json
with open('$summary_file', 'r') as f:
    data = json.load(f)
tr = data.get('test_run', {})
sr = data.get('success_rates', {})
print(f'   Containers: {tr.get(\"total_containers\", 0)}')
print(f'   Success Rate: {sr.get(\"overall_success_rate\", 0):.1f}%')
print(f'   Template Creation: {sr.get(\"template_creation_rate\", 0):.1f}%')
print(f'   Boot Success: {sr.get(\"boot_success_rate\", 0):.1f}%')
print(f'   Network Config: {sr.get(\"network_success_rate\", 0):.1f}%')
"
        fi

        log_info "📁 Detailed results in: $RESULTS_DIR"
        exit 0
    else
        local exit_code=$?
        local end_time=$(date +%s)
        local duration=$((end_time - start_time))

        log_error "❌ Test failed with exit code $exit_code after ${duration}s"
        log_info "📁 Partial results may be available in: $RESULTS_DIR"
        exit $exit_code
    fi
}

# Run main function
main "$@"