#!/bin/bash

# Test SMB connectivity to Windows instance
# Usage: ./test_windows_smb_connectivity.sh <target_ip> [password]

TARGET_IP="$1"
WINDOWS_PASSWORD="$2"
AUTH_FILE=""

cleanup() {
    if [ -n "$AUTH_FILE" ] && [ -f "$AUTH_FILE" ]; then
        rm -f "$AUTH_FILE"
    fi
    rm -f /tmp/smb_anonymous.txt /tmp/smb_guest.txt /tmp/smb_admin.txt /tmp/smb_admin_auth.txt /tmp/smb_share_check.txt
}
trap cleanup EXIT

if [ -n "${GITHUB_ACTIONS:-}" ] && [ -n "${WINDOWS_PASSWORD:-}" ]; then
    echo "::add-mask::${WINDOWS_PASSWORD}"
fi

echo "[DEBUG] Using TARGET_IP: $TARGET_IP"
if [ -z "$TARGET_IP" ]; then
    echo "ERROR: TARGET_IP is not set!"
    exit 1
fi

echo "Testing SMB connectivity to $TARGET_IP..."

# Retry loop for port 445
max_attempts=10
delay_seconds=10
attempt=1
port_open=0
while [ $attempt -le $max_attempts ]; do
    echo "Testing port 445 connectivity (attempt $attempt of $max_attempts)..."
    nc -z -w3 "$TARGET_IP" 445 && port_open=1 && break
    echo "Port 445 not open yet."
    attempt=$((attempt+1))
    sleep $delay_seconds
done

if [ $port_open -ne 1 ]; then
    echo "Port 445 is not reachable after $max_attempts attempts."
    echo "=== FINAL RESULT ==="
    echo "❌ SMB CONNECTIVITY FAILED (port unreachable)"
    exit 1
fi

# Install smbclient if not available
if ! command -v smbclient >/dev/null 2>&1; then
    echo "Installing smbclient..."
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update -qq
        sudo apt-get install -y samba-client
    elif command -v yum >/dev/null 2>&1; then
        sudo yum install -y samba-client
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y samba-client
    elif command -v brew >/dev/null 2>&1; then
        brew install samba
    else
        echo "ERROR: Cannot install smbclient - no supported package manager found"
        echo "=== FINAL RESULT ==="
        echo "❌ SMB CONNECTIVITY FAILED (no smbclient)"
        exit 1
    fi
fi

echo "Testing SMB connectivity with smbclient..."

# Print environment and system info
echo "[DEBUG] Hostname: $(hostname)"
echo "[DEBUG] Current directory: $(pwd)"
echo "[DEBUG] Date: $(date -Iseconds)"
echo "[DEBUG] Resolved IP for $TARGET_IP: $(getent hosts "$TARGET_IP" 2>/dev/null | awk '{print $1}')"
echo "[DEBUG] smbclient version: $(smbclient -V 2>&1)"

# Try different SMB protocol versions anonymously for diagnostics
echo "[DEBUG] Testing SMB protocol versions..."
for proto in NT1 SMB2 SMB3; do
    echo "[DEBUG] Trying protocol: $proto"
    smbclient -L "//${TARGET_IP}/" -U "" -N --option="client min protocol=$proto" -d 3 > "/tmp/smb_proto_${proto}.txt" 2>&1
    if grep -q "Sharename" "/tmp/smb_proto_${proto}.txt"; then
        echo "[DEBUG] Protocol $proto supported."
    else
        echo "[DEBUG] Protocol $proto not supported or failed."
    fi
    rm -f "/tmp/smb_proto_${proto}.txt"
done

# Try to list shares anonymously
echo "[DEBUG] Attempting anonymous SMB enumeration..."
timeout 20s smbclient -L "//${TARGET_IP}/" -U "" -N -d 3 > /tmp/smb_anonymous.txt 2>&1
if [ $? -eq 124 ]; then
    echo "❌ Anonymous enumeration: smbclient timed out after 20 seconds"
fi
if grep -q "TestShare\|C\$" /tmp/smb_anonymous.txt; then
    echo ""
    echo "=== FINAL RESULT ==="
    echo "✅ SMB CONNECTIVITY SUCCESSFUL"
    echo "Anonymous access worked - shares found"
    echo "WINDOWS SMB CONNECTIVITY OK"
    cat /tmp/smb_anonymous.txt
    exit 0
fi

echo "❌ Anonymous SMB enumeration failed"
echo "[DEBUG] Anonymous enumeration output:"
cat /tmp/smb_anonymous.txt
echo ""

# Try with guest access
echo "[DEBUG] Attempting guest SMB enumeration..."
timeout 20s smbclient -L "//${TARGET_IP}/" -U "guest" -N -d 3 > /tmp/smb_guest.txt 2>&1
if [ $? -eq 124 ]; then
    echo "❌ Guest enumeration: smbclient timed out after 20 seconds"
fi
if grep -q "TestShare\|C\$" /tmp/smb_guest.txt; then
    echo ""
    echo "=== FINAL RESULT ==="
    echo "✅ SMB CONNECTIVITY SUCCESSFUL"
    echo "Guest access worked - shares found"
    echo "WINDOWS SMB CONNECTIVITY OK"
    cat /tmp/smb_guest.txt
    exit 0
fi

echo "❌ Guest SMB enumeration also failed"
echo "[DEBUG] Guest enumeration output:"
cat /tmp/smb_guest.txt
echo ""

# Try with Administrator (no password)
echo "[DEBUG] Attempting Administrator SMB enumeration (no password)..."
timeout 20s smbclient -L "//${TARGET_IP}/" -U "Administrator" -N -d 3 > /tmp/smb_admin.txt 2>&1
if [ $? -eq 124 ]; then
    echo "❌ Administrator enumeration (no password): smbclient timed out after 20 seconds"
fi
if grep -q "TestShare\|C\$" /tmp/smb_admin.txt; then
    echo ""
    echo "=== FINAL RESULT ==="
    echo "✅ SMB CONNECTIVITY SUCCESSFUL"
    echo "Administrator access (no password) worked - shares found"
    echo "WINDOWS SMB CONNECTIVITY OK"
    cat /tmp/smb_admin.txt
    exit 0
fi

echo "❌ Anonymous Administrator enumeration failed"
echo "[DEBUG] Administrator enumeration output:"
cat /tmp/smb_admin.txt
echo ""

# Try with provided password if available using a 0600 credentials file (no dot workgroup override)
if [ -n "$WINDOWS_PASSWORD" ] && [ "$WINDOWS_PASSWORD" != "DECRYPTION_FAILED" ] && [ "$WINDOWS_PASSWORD" != "NO_PASSWORD_AVAILABLE" ] && [ "$WINDOWS_PASSWORD" != "NO_INSTANCE_FOUND" ]; then
    echo "[DEBUG] Timestamp: $(date -Iseconds)"
    echo "Attempting SMB enumeration with provided Administrator password..."
    CLEAN_PASSWORD=$(printf '%s' "$WINDOWS_PASSWORD" | tr -d '\0' | tr -cd '[:print:]')
    pwlen=${#CLEAN_PASSWORD}
    if [ -n "${GITHUB_ACTIONS:-}" ] && [ -n "$CLEAN_PASSWORD" ]; then
        echo "::add-mask::${CLEAN_PASSWORD}"
    fi
    echo "[DEBUG] Using connection parameters:"
    echo "  Host: $TARGET_IP"
    echo "  User: Administrator"
    echo "  Administrator password is set (length: $pwlen)"
    echo "  Domain: (empty for workgroup local SAM)"

    AUTH_FILE=$(mktemp)
    chmod 600 "$AUTH_FILE"
    {
        printf 'username = Administrator\n'
        printf 'password = %s\n' "$CLEAN_PASSWORD"
    } > "$AUTH_FILE"

    timeout 20s smbclient -L "//${TARGET_IP}/" -A "$AUTH_FILE" -d 3 > /tmp/smb_admin_auth.txt 2>&1
    rc=$?
    if [ $rc -eq 124 ]; then
        echo "❌ Administrator enumeration (with password): smbclient timed out after 20 seconds"
    fi
    echo "[DEBUG] smbclient output (admin with password):"
    cat /tmp/smb_admin_auth.txt

    if [ $rc -eq 0 ] && grep -q "TestShare\|C\$" /tmp/smb_admin_auth.txt; then
        # Verify share access against TestShare (or C$ as fallback)
        if grep -q "TestShare" /tmp/smb_admin_auth.txt; then
            SHARE_TO_CHECK="TestShare"
        else
            SHARE_TO_CHECK="C$"
        fi
        echo "[DEBUG] Verifying share access on //${TARGET_IP}/${SHARE_TO_CHECK}..."
        timeout 20s smbclient "//${TARGET_IP}/${SHARE_TO_CHECK}" -A "$AUTH_FILE" -c 'ls' -d 3 > /tmp/smb_share_check.txt 2>&1
        share_rc=$?
        cat /tmp/smb_share_check.txt
        if [ $share_rc -eq 0 ]; then
            echo ""
            echo "=== FINAL RESULT ==="
            echo "✅ SMB CONNECTIVITY SUCCESSFUL"
            echo "Administrator access with password worked - shares found and ${SHARE_TO_CHECK} accessible"
            echo "WINDOWS SMB CONNECTIVITY OK"
            exit 0
        fi
        echo "❌ Share access check failed for ${SHARE_TO_CHECK}"
        echo "=== FINAL RESULT ==="
        echo "❌ SMB CONNECTIVITY FAILED (share enumeration worked, share access failed)"
        exit 1
    fi

    echo "❌ Administrator password authentication failed"
    echo ""
    echo "=== FINAL RESULT ==="
    echo "❌ SMB CONNECTIVITY FAILED (all methods, including password, failed)"
    exit 1
fi

echo "❌ All SMB enumeration attempts failed"
echo "Debugging information:"
echo "- Target IP: $TARGET_IP"
echo "- Port 445: Reachable"
echo "- SMB enumeration: Failed for all authentication methods"
echo ""
echo "=== FINAL RESULT ==="
echo "❌ SMB CONNECTIVITY FAILED"
echo "All authentication methods (anonymous, guest, Administrator) failed to enumerate shares."
exit 1
