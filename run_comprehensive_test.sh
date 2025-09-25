#!/bin/bash
set -e

# Comprehensive Container2LXC Test Runner
# This script runs the comprehensive test suite with proper logging and monitoring

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
LOG_DIR="${SCRIPT_DIR}/comprehensive_test_logs"
RESULTS_DIR="${SCRIPT_DIR}/comprehensive_test_results_${TIMESTAMP}"
LOG_FILE="${LOG_DIR}/comprehensive_test_${TIMESTAMP}.log"
PARALLEL_JOBS=3
MAX_DURATION=14400  # 4 hours timeout

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Function to log with timestamp
log() {
    echo -e "[$(date '+%Y-%m-%d %H:%M:%S')] $1" | tee -a "$LOG_FILE"
}

# Function to log colored output
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1" | tee -a "$LOG_FILE"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1" | tee -a "$LOG_FILE"
}

log_warning() {
    echo -e "${YELLOW}[WARNING]${NC} $1" | tee -a "$LOG_FILE"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1" | tee -a "$LOG_FILE"
}

# Function to check prerequisites
check_prerequisites() {
    log_info "Checking prerequisites..."

    # Check if we're in the right directory
    if [[ ! -f "container2lxc.py" ]]; then
        log_error "container2lxc.py not found. Please run from the project directory."
        exit 1
    fi

    if [[ ! -f "run_container_tests.py" ]]; then
        log_error "run_container_tests.py not found. Test runner missing."
        exit 1
    fi

    # Check if scripts are executable
    if [[ ! -x "container2lxc.py" ]]; then
        log_info "Making container2lxc.py executable..."
        chmod +x container2lxc.py
    fi

    if [[ ! -x "run_container_tests.py" ]]; then
        log_info "Making run_container_tests.py executable..."
        chmod +x run_container_tests.py
    fi

    # Check Python availability
    if ! command -v python3 &> /dev/null; then
        log_error "Python 3 not found. Please install Python 3."
        exit 1
    fi

    # Check Docker availability
    if ! command -v docker &> /dev/null; then
        log_error "Docker not found. Please install Docker."
        exit 1
    fi

    # Check SSH connectivity to Proxmox
    log_info "Testing SSH connectivity to Proxmox..."
    if ! ssh -o ConnectTimeout=10 root@pvex.gw.lo "echo 'SSH connection successful'" > /dev/null 2>&1; then
        log_error "Cannot connect to Proxmox host (root@pvex.gw.lo). Please check SSH access."
        exit 1
    fi

    log_success "All prerequisites met"
}

# Function to create directories
setup_directories() {
    log_info "Setting up directories..."
    mkdir -p "$LOG_DIR"
    mkdir -p "$RESULTS_DIR"
    log_success "Directories created: $LOG_DIR, $RESULTS_DIR"
}

# Function to display system information
show_system_info() {
    log_info "System Information:"
    log "  Host: $(hostname)"
    log "  User: $(whoami)"
    log "  Date: $(date)"
    log "  Working Directory: $(pwd)"
    log "  Python Version: $(python3 --version)"
    log "  Docker Version: $(docker --version)"
    log "  Results Directory: $RESULTS_DIR"
    log "  Log File: $LOG_FILE"
    log "  Parallel Jobs: $PARALLEL_JOBS"
    log "  Max Duration: ${MAX_DURATION}s ($(($MAX_DURATION / 3600))h)"
}

# Function to run the test with timeout
run_comprehensive_test() {
    log_info "Starting comprehensive test suite..."
    log_info "This will test 40+ containers and may take 2-4 hours"

    local start_time=$(date +%s)

    # Run the test with timeout
    if timeout $MAX_DURATION ./run_container_tests.py \
        --set comprehensive \
        --parallel $PARALLEL_JOBS \
        --output-dir "$RESULTS_DIR" \
        --proxmox-host root@pvex.gw.lo \
        2>&1 | tee -a "$LOG_FILE"; then

        local end_time=$(date +%s)
        local duration=$((end_time - start_time))
        log_success "Comprehensive test completed successfully in ${duration}s ($(($duration / 60))m)"
        return 0
    else
        local exit_code=$?
        local end_time=$(date +%s)
        local duration=$((end_time - start_time))

        if [[ $exit_code -eq 124 ]]; then
            log_error "Test suite timed out after ${MAX_DURATION}s ($(($MAX_DURATION / 3600))h)"
        else
            log_error "Test suite failed with exit code $exit_code after ${duration}s"
        fi
        return $exit_code
    fi
}

# Function to analyze results
analyze_results() {
    log_info "Analyzing test results..."

    # Find the summary file
    local summary_file=$(find "$RESULTS_DIR" -name "test_summary_comprehensive_*.json" -type f | head -1)

    if [[ -n "$summary_file" && -f "$summary_file" ]]; then
        log_success "Summary report found: $summary_file"

        # Extract key metrics using Python
        python3 -c "
import json
import sys

try:
    with open('$summary_file', 'r') as f:
        data = json.load(f)

    tr = data.get('test_run', {})
    sr = data.get('success_rates', {})

    print(f'📊 TEST RESULTS SUMMARY:')
    print(f'   Total Containers: {tr.get(\"total_containers\", 0)}')
    print(f'   Successful Tests: {tr.get(\"successful_tests\", 0)} ({sr.get(\"overall_success_rate\", 0):.1f}%)')
    print(f'   Failed Tests: {tr.get(\"failed_tests\", 0)}')
    print(f'   Duration: {tr.get(\"total_duration_minutes\", 0):.1f} minutes')
    print(f'   Template Creation: {sr.get(\"template_creation_rate\", 0):.1f}%')
    print(f'   Boot Success: {sr.get(\"boot_success_rate\", 0):.1f}%')
    print(f'   Console Access: {sr.get(\"console_success_rate\", 0):.1f}%')
    print(f'   Network Config: {sr.get(\"network_success_rate\", 0):.1f}%')
    print(f'   SSH Access: {sr.get(\"ssh_success_rate\", 0):.1f}%')
    print(f'   Static IP: {sr.get(\"static_ip_success_rate\", 0):.1f}%')
    print(f'   DHCP: {sr.get(\"dhcp_success_rate\", 0):.1f}%')

    # List failed containers
    failed_containers = [c for c in data.get('container_results', []) if not c.get('overall_success', True)]
    if failed_containers:
        print(f'\\n❌ FAILED CONTAINERS ({len(failed_containers)}):')
        for container in failed_containers:
            print(f'   - {container.get(\"image\", \"unknown\")}')

except Exception as e:
    print(f'Error analyzing results: {e}', file=sys.stderr)
    sys.exit(1)
" | tee -a "$LOG_FILE"

        # Count result files
        local result_files=$(find "$RESULTS_DIR" -name "result_*.json" -type f | wc -l)
        log_info "Individual test results: $result_files files"

    else
        log_warning "No summary file found in $RESULTS_DIR"
        log_info "Available files:"
        ls -la "$RESULTS_DIR" | tee -a "$LOG_FILE"
    fi
}

# Function to cleanup on exit
cleanup() {
    log_info "Cleaning up..."

    # Kill any background processes
    jobs -p | xargs -r kill 2>/dev/null || true

    log_info "Cleanup completed"
}

# Function to show usage
usage() {
    cat << EOF
Usage: $0 [OPTIONS]

Run comprehensive container2lxc test suite

OPTIONS:
    -p, --parallel NUM     Number of parallel jobs (default: $PARALLEL_JOBS)
    -t, --timeout SECONDS  Maximum duration in seconds (default: $MAX_DURATION)
    -h, --help             Show this help message

EXAMPLES:
    $0                     # Run with default settings
    $0 -p 4                # Run with 4 parallel jobs
    $0 -t 7200             # Run with 2-hour timeout
    $0 -p 2 -t 3600        # Run with 2 parallel jobs and 1-hour timeout

The test will create results in: comprehensive_test_results_TIMESTAMP/
Logs will be saved to: comprehensive_test_logs/
EOF
}

# Parse command line arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -p|--parallel)
            PARALLEL_JOBS="$2"
            shift 2
            ;;
        -t|--timeout)
            MAX_DURATION="$2"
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

# Validate arguments
if ! [[ "$PARALLEL_JOBS" =~ ^[1-9][0-9]*$ ]] || [[ $PARALLEL_JOBS -gt 10 ]]; then
    log_error "Parallel jobs must be a number between 1 and 10"
    exit 1
fi

if ! [[ "$MAX_DURATION" =~ ^[1-9][0-9]*$ ]] || [[ $MAX_DURATION -lt 300 ]]; then
    log_error "Timeout must be at least 300 seconds (5 minutes)"
    exit 1
fi

# Set trap for cleanup
trap cleanup EXIT INT TERM

# Main execution
main() {
    log_info "🚀 Starting Comprehensive Container2LXC Test Suite"
    log_info "=================================================="

    show_system_info
    check_prerequisites
    setup_directories

    # Ask for confirmation
    echo
    read -p "This will run tests on 40+ containers and may take several hours. Continue? (y/N): " -n 1 -r
    echo
    if [[ ! $REPLY =~ ^[Yy]$ ]]; then
        log_info "Test cancelled by user"
        exit 0
    fi

    # Run the test
    if run_comprehensive_test; then
        analyze_results
        log_success "✅ Comprehensive test suite completed successfully!"
        log_info "📁 Results available in: $RESULTS_DIR"
        log_info "📄 Full log available in: $LOG_FILE"
        exit 0
    else
        analyze_results  # Analyze partial results if available
        log_error "❌ Comprehensive test suite failed or was incomplete"
        log_info "📁 Partial results may be available in: $RESULTS_DIR"
        log_info "📄 Full log available in: $LOG_FILE"
        exit 1
    fi
}

# Run main function
main "$@"