#!/bin/bash
# Test script to check RHEL/UBI container SSH connectivity

echo "=== Container2LXC RHEL SSH Test ==="
echo "Date: $(date)"
echo

# Check if we can connect to Proxmox
echo "1. Testing Proxmox connection..."
if ssh root@pvex.gw.lo "echo 'Proxmox connection successful'" 2>/dev/null; then
    echo "✅ Proxmox connection working"
else
    echo "❌ Cannot connect to Proxmox - please run this script manually"
    exit 1
fi
echo

# List containers to find RHEL ones
echo "2. Listing LXC containers..."
ssh root@pvex.gw.lo "pct list" | grep -E "(VMID|rhel|ubi)" || echo "No RHEL containers found"
echo

# Check specific container (adjust VMID as needed)
RHEL_CONTAINERS=$(ssh root@pvex.gw.lo "pct list | grep -E 'rhel|ubi' | awk '{print \$1}'" 2>/dev/null)

for VMID in $RHEL_CONTAINERS; do
    if [[ "$VMID" =~ ^[0-9]+$ ]]; then
        echo "3. Testing container $VMID..."

        # Check container status
        STATUS=$(ssh root@pvex.gw.lo "pct status $VMID" 2>/dev/null)
        echo "   Status: $STATUS"

        if [[ "$STATUS" == *"running"* ]]; then
            echo "   Container is running, checking SSH..."

            # Get container IP
            IP=$(ssh root@pvex.gw.lo "pct exec $VMID -- hostname -I" 2>/dev/null | awk '{print $1}')
            if [ -n "$IP" ]; then
                echo "   IP Address: $IP"

                # Test SSH to container
                echo "   Testing SSH to container..."
                if ssh -o ConnectTimeout=5 -o StrictHostKeyChecking=no root@$IP "echo 'SSH working'; whoami; cat /etc/os-release | grep PRETTY_NAME" 2>/dev/null; then
                    echo "   ✅ SSH to container $VMID working!"
                else
                    echo "   ❌ SSH to container $VMID failed"

                    # Check if SSH service is running
                    echo "   Checking SSH service status..."
                    ssh root@pvex.gw.lo "pct exec $VMID -- systemctl status sshd" 2>/dev/null || \
                    ssh root@pvex.gw.lo "pct exec $VMID -- service ssh status" 2>/dev/null || \
                    echo "   SSH service check failed"

                    # Check SSH keys
                    echo "   Checking SSH keys..."
                    ssh root@pvex.gw.lo "pct exec $VMID -- ls -la /root/.ssh/" 2>/dev/null || echo "   No SSH keys found"
                fi
            else
                echo "   ❌ Could not get container IP"
            fi
        else
            echo "   Container is not running"
        fi
        echo
    fi
done

echo "=== Test Complete ==="