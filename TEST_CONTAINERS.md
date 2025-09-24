# Container2LXC Test Suite

## Test Container Categories

The test suite validates container2lxc conversion across these container types:

### 🌐 Web Servers
| Container Image | Description | Init System | Expected Process |
|----------------|-------------|-------------|------------------|
| `nginx:alpine` | Nginx on Alpine Linux | busybox | nginx |
| `nginx:latest` | Nginx on Debian | systemd | nginx |
| `httpd:alpine` | Apache HTTP Server on Alpine | busybox | httpd |
| `caddy:alpine` | Caddy web server on Alpine | busybox | caddy |

### 🗄️ Databases
| Container Image | Description | Init System | Expected Process |
|----------------|-------------|-------------|------------------|
| `redis:alpine` | Redis in-memory database | busybox | redis-server |
| `postgres:alpine` | PostgreSQL database | busybox | postgres |
| `mysql:latest` | MySQL database on Debian | systemd | mysqld |
| `mariadb:latest` | MariaDB database on Debian | systemd | mariadbd |
| `mongo:latest` | MongoDB NoSQL database | systemd | mongod |

### 🚀 Programming Language Runtimes
| Container Image | Description | Init System | Expected Process |
|----------------|-------------|-------------|------------------|
| `node:alpine` | Node.js runtime | busybox | node |
| `python:alpine` | Python runtime | busybox | python |
| `openjdk:alpine` | OpenJDK Java runtime | busybox | java |
| `golang:alpine` | Go programming language | busybox | go |
| `ruby:alpine` | Ruby runtime | busybox | ruby |

### 🛠️ System Utilities
| Container Image | Description | Init System | Expected Process |
|----------------|-------------|-------------|------------------|
| `busybox:latest` | Minimal busybox utilities | busybox | sh |
| `alpine:latest` | Base Alpine Linux system | busybox | sh |
| `ubuntu:20.04` | Base Ubuntu 20.04 system | dumb-init | bash |
| `debian:bullseye-slim` | Minimal Debian system | dumb-init | bash |
| `centos:7` | CentOS 7 base system | dumb-init | bash |

### 📱 Application Servers
| Container Image | Description | Init System | Expected Process |
|----------------|-------------|-------------|------------------|
| `tomcat:alpine` | Apache Tomcat | busybox | java |
| `jetty:alpine` | Eclipse Jetty | busybox | java |

### 📨 Message Queues
| Container Image | Description | Init System | Expected Process |
|----------------|-------------|-------------|------------------|
| `rabbitmq:alpine` | RabbitMQ message broker | busybox | rabbitmq |

### 🚀 Caching Systems
| Container Image | Description | Init System | Expected Process |
|----------------|-------------|-------------|------------------|
| `memcached:alpine` | Memcached on Alpine | busybox | memcached |

### 📦 Minimal/Distroless
| Container Image | Description | Init System | Notes |
|----------------|-------------|-------------|-------|
| `scratch` | Minimal scratch base image | N/A | Skipped - no shell |

## Usage Examples

### Run All Tests
```bash
python3 test_container2lxc.py
```

### Test Specific Categories
```bash
# Test only web servers and databases
python3 test_container2lxc.py --categories web-server database

# Test only Alpine/busybox containers
python3 test_container2lxc.py --categories web-server utility --max-containers 10
```

### Quick Test (Limited Containers)
```bash
# Test only first 5 containers
python3 test_container2lxc.py --max-containers 5

# Test specific category with limit
python3 test_container2lxc.py --categories runtime --max-containers 3
```

### Use Different Proxmox Host
```bash
python3 test_container2lxc.py --proxmox-host root@my-proxmox.local
```

## Test Validation

Each test validates:

1. **Template Creation** - Container successfully converts to LXC template
2. **Container Creation** - Template creates valid LXC container
3. **Container Startup** - Container starts without errors
4. **Process Check** - Expected processes are running
5. **Functionality Test** - Basic application functionality works

## Expected Results

### ✅ Should Pass (Alpine/Busybox)
- All Alpine-based containers (nginx:alpine, redis:alpine, etc.)
- Automatic symlink fixing for busybox systems
- Proper inittab creation for busybox init

### ⚠️ May Have Issues (Debian/Ubuntu)
- Debian-based containers may need additional systemd setup
- Some containers may require specific dependencies
- Init system compatibility varies

### ❌ Expected Failures
- `scratch` containers (no shell or utilities)
- Some complex applications may need manual configuration
- Containers requiring privileged access

## Test Output

The test suite provides:
- **Real-time progress** for each container test
- **Pass/fail status** with specific error details
- **Category summaries** showing success rates
- **Detailed failure analysis** for debugging

## Adding New Test Containers

To add a new container to the test suite, add an entry to the `get_test_containers()` method:

```python
{
    "image": "your-container:tag",
    "name": "your-test-name",
    "category": "your-category",
    "description": "Description of the container",
    "expected_process": "process-name",
    "test_command": "command to test functionality"
}
```

Categories: `web-server`, `database`, `runtime`, `utility`, `app-server`, `message-queue`, `cache`, `minimal`