# Windows SMB Configuration Guide

This document outlines the secure configuration of Windows SMB shares for the HAI project, including setup scripts, testing procedures, and troubleshooting guidelines.

## Overview

The HAI project includes comprehensive Windows SMB share configuration for testing and development purposes. All configurations have been updated to follow security best practices while maintaining functionality.

## Configuration Files

### 1. Terraform Configuration (`terraform/instances.tf`)
- **Purpose**: Automated Windows instance setup with SMB configuration
- **Security Level**: Enhanced security with proper permissions
- **Key Features**:
  - SMB2/SMB3 enabled, SMB1 disabled for security
  - Guest access disabled
  - Security signatures required
  - Restricted null session access
  - Proper NTFS permissions (Everyone: Modify, Administrators: Full Control)

### 2. Standalone Setup Script (`terraform/windows_smb_setup.ps1`)
- **Purpose**: Manual SMB configuration for existing Windows instances
- **Security Level**: Enhanced security with error handling
- **Key Features**:
  - Comprehensive error handling and logging
  - Service status validation
  - Secure share permissions
  - Detailed diagnostics output

### 3. Testing Scripts
- **PowerShell Test** (`tests/test_windows_smb_connectivity.ps1`)
- **Bash Test** (`tests/test_windows_smb_connectivity.sh`)
- **Python Diagnostics** (`tests/test_smb_diagnostics.py`)

## Security Improvements

### Before (Insecure Configuration)
```powershell
# ❌ Insecure settings
New-SmbShare -Name "TestShare" -Path $sharePath -FullAccess Everyone
Set-SmbServerConfiguration -EnableGuestAccess $true -Force
Set-SmbServerConfiguration -RequireSecuritySignature $false -Force
Set-SmbServerConfiguration -RestrictNullSessAccess $false -Force
```

### After (Balanced Configuration)
```powershell
# ✅ Balanced settings - secure but compatible
New-SmbShare -Name "TestShare" -Path $sharePath -FullAccess "Administrators" -ChangeAccess "Everyone"
Set-SmbServerConfiguration -EnableGuestAccess $false -Force
Set-SmbServerConfiguration -RequireSecuritySignature $false -Force  # Disabled for compatibility
Set-SmbServerConfiguration -RestrictNullSessAccess $false -Force  # Allowed for testing
```

## Key Security Features

### 1. Protocol Configuration
- **SMB1**: Enabled (for compatibility with older clients)
- **SMB2**: Enabled (recommended)
- **SMB3**: Enabled (latest and most secure)

### 2. Authentication Settings
- **Guest Access**: Disabled (security)
- **Security Signatures**: Not required (for compatibility)
- **Null Session Access**: Allowed (for testing)
- **Null Session Pipes**: Allowed (for testing)
- **Null Session Shares**: Allowed (for testing)

### 3. Share Permissions
- **TestShare**: Administrators (Full Control), Everyone (Change)
- **NTFS Permissions**: Everyone (Modify) with inheritance

### 4. Firewall Configuration
- **Port 445**: Specifically allowed for SMB
- **Specific Rules**: Only necessary SMB rules enabled

## Testing Procedures

### 1. Automated Testing
```bash
# Run comprehensive SMB tests
python tests/test_smb_diagnostics.py <target_ip> [username] [password]
```

### 2. Manual Testing
```bash
# Test anonymous access
smbclient -L //<target_ip>/ -U "" -N

# Test authenticated access
smbclient -L //<target_ip>/ -U "Administrator%password"
```

### 3. PowerShell Testing
```powershell
# Test share access
Test-Path "\\<target_ip>\TestShare"
Get-ChildItem "\\<target_ip>\TestShare"
```

## Troubleshooting

### Common Issues

#### 1. Port 445 Not Reachable
**Symptoms**: Connection timeout or refused
**Solutions**:
- Check Windows Firewall rules
- Verify security group allows port 445
- Ensure SMB service is running

#### 2. Authentication Failures
**Symptoms**: Access denied errors
**Solutions**:
- Verify Administrator credentials
- Check account lockout status
- Ensure password complexity requirements met

#### 3. Share Not Visible
**Symptoms**: No shares listed in enumeration
**Solutions**:
- Verify TestShare is created
- Check share permissions
- Ensure SMB service is running

### Diagnostic Commands

#### Windows (PowerShell)
```powershell
# Check SMB service status
Get-Service -Name *smb*

# Check SMB configuration
Get-SmbServerConfiguration

# Check shares
Get-SmbShare

# Check share permissions
Get-SmbShareAccess -Name TestShare

# Check firewall rules
Get-NetFirewallRule -DisplayGroup "File and Printer Sharing"
```

#### Linux/macOS
```bash
# Check smbclient availability
which smbclient

# Test connectivity
nc -zv <target_ip> 445

# Enumerate shares
smbclient -L //<target_ip>/ -U "" -N
```

## Best Practices

### 1. Security
- Always disable SMB1 unless legacy compatibility is required
- Use strong authentication credentials
- Restrict share permissions to minimum necessary access
- Enable security signatures
- Disable guest access in production

### 2. Monitoring
- Monitor SMB access logs
- Check for failed authentication attempts
- Review share permissions regularly
- Monitor network traffic on port 445

### 3. Maintenance
- Keep Windows instances updated
- Regularly review and update SMB configuration
- Test connectivity after configuration changes
- Document any custom configurations

## Configuration Validation

The project includes automated validation scripts that check:

1. **Port Connectivity**: Verifies port 445 is reachable
2. **Protocol Support**: Tests SMB2/SMB3 compatibility
3. **Authentication**: Validates credential-based access
4. **Share Access**: Confirms TestShare is accessible
5. **File Operations**: Tests basic file read/write operations

## Deployment Notes

### Terraform Deployment
- SMB configuration is automatically applied during instance creation
- All security settings are configured via user data
- No manual intervention required

### Manual Deployment
- Run `terraform/windows_smb_setup.ps1` as Administrator
- Verify configuration with diagnostic scripts
- Test connectivity before production use

## EC2 Windows: port 445 is open but authentication fails

This is the failure reported in [issue #9](https://github.com/NotTo60/HAI/issues/9). The security group and Windows Firewall accept TCP 445, share ACLs look right, and the password retrieved with `aws ec2 get-password-data` still cannot log on over SMB.

HAI's SMB client had four separate bugs that produce that symptom even with the right password. They are fixed in `hai/connectors/smb_connector.py` and `hai/connectors/impacket_wrapper.py`:

1. **The pysmb constructor was called with `timeout=`.** That argument belongs to `connect()`, not `SMBConnection()`. The constructor raises `TypeError` before any bytes are sent.
2. **`connect()` was never called.** Building an `SMBConnection` does not open a socket or send NTLM. `listShares()` then fails on an unauthenticated object.
3. **The client did not use direct TCP.** `is_direct_tcp` defaults to false, so pysmb speaks NetBIOS and expects port 139. EC2 security groups in this repo open **445 only**. The session must be `is_direct_tcp=True` and `connect(host, 445)`.
4. **The NTLM identity was wrong for a workgroup host.** A username of `.\Administrator` or `WORKGROUP\Administrator` was sent as the whole username *and* combined with `domain`. An IP address passed as the domain (or used as the NetBIOS called name) does not match the local SAM, so Windows returns a logon failure for a correct password. Dotted called names also break pysmb session setup.

The client now normalizes the logon, uses NTLMv2, negotiates signing when the server requires it (`SIGN_WHEN_REQUIRED`), and calls the server `SMBSERVER` when the target is an IP or DNS name. Signing is not disabled to "make auth work": a host with `RequireSecuritySignature = true` rejects an unsigned session, and that error looks like a bad password.

### Which password is the real Administrator password

`terraform/instances.tf` runs `Set-LocalUser` in user data and sets the password to `TF_VAR_windows_password` (in CI, the contents of `windows_admin_password.txt`).

That **replaces** the password EC2Launch encrypted for `aws ec2 get-password-data`. After user data runs:

| Password | Will SMB/RDP accept it? |
| --- | --- |
| Value passed to `Set-LocalUser` / `TF_VAR_windows_password` | Yes, this is the account password |
| Output of `aws ec2 get-password-data` decrypted with the instance key | No. It is the password from first boot, before user data changed it |

CI's virtual-network job uses `windows_admin_password.txt` for RDP and SMB. It calls `get-password-data` only when that file is absent.

On some Windows AMIs, EC2Launch's `setAdminAccount` task runs **after** user data and overwrites `Set-LocalUser`. Then the decrypted password is the one that works, and the Terraform password does not. If both fail, read `C:\ProgramData\Amazon\EC2Launch\log` (or `C:\ProgramData\Amazon\EC2-Windows\Launch\Log`) and see whether `setAdminAccount` reset the account. Do not keep retrying: Windows will lock Administrator.

### NTLM account form for a workgroup EC2 instance

EC2 Windows is not domain-joined. The local account is `Administrator` with an **empty** NTLM domain.

| What you pass | What HAI sends |
| --- | --- |
| `Administrator` and domain `` or `.` | `Administrator`, empty domain |
| `.\Administrator` | `Administrator`, empty domain |
| `WORKGROUP\Administrator` | `Administrator`, domain `WORKGROUP` (not doubled) |
| domain set to the instance IP | domain cleared |

`WORKGROUP` is the workgroup name, not the account database. An explicit `WORKGROUP` prefix is preserved once. For the built-in Administrator account, prefer an empty domain. Passing the public IP, the public DNS name, or `IP\Administrator` fails NTLMv2 even when RDP with the same password would succeed.

smbclient's `-U user%password` form splits on `%` and exposes the password in process arguments. Prefer a `0600` credentials file with `smbclient -A <auth_file>` (and omit `-W .` on workgroup EC2 hosts), or use `SMBConnector`.

### Port, dialect, and signing

- Probe **TCP 445**. Port 139 (NetBIOS) is closed on these instances. An open 445 only means the Server service is listening.
- Negotiate **SMB 2 or SMB 3**. Current Windows Server AMIs disable SMB1. This repo's user data turns SMB1 on for lab compatibility; do not require SMB1 from the client. pysmb negotiates SMB2 when `connect()` is used.
- Guest access is disabled in user data. Anonymous `smbclient -L -N` fails while 445 is open. That is not an Administrator password failure.
- `RequireSecuritySignature` is set to false by this repo's user data. A stock Windows Server AMI often requires signing. HAI signs when the server requires it. Forcing the client to `SIGN_NEVER` fails those hosts.
- User data sets `LmCompatibilityLevel` to `1`. That value still **accepts** incoming NTLMv2. It is not a reason to send LM-only authentication. The client uses NTLMv2 (`use_ntlm_v2=True`).

### Limitations

- Workgroup EC2 has no Kerberos. Use the local password (or an NT hash), not a domain ticket.
- pysmb does not implement every SMB 3 encryption policy. If the server requires encryption, session setup can fail after the dialect negotiation. Impacket is the fallback connector for that host; a server that requires encryption and rejects both clients is outside what this library can open.
- `C$` and `ADMIN$` require the built-in Administrator (or an equivalent local admin) and `LocalAccountTokenFilterPolicy = 1` under `HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System` for workgroup remote admin share access (configured by `terraform/instances.tf` and `terraform/windows_smb_setup.ps1`). `TestShare` is created by user data and is the share the lab tests look for.
- The called name for an IP target is `SMBSERVER`. Direct TCP does not need the real NetBIOS name for session setup. If a host rejects Tree Connect unless the path uses the computer name, pass that name (no dots) as `remote_name` on `SMBConnector`.
- `get-password-data` can take several minutes after launch. A retry loop that uses the stale decrypted password will lock the account. Use the user-data password first.

### Checks on the instance

```powershell
Get-LocalUser Administrator | Select-Object Name, Enabled, PasswordLastSet
Get-SmbServerConfiguration | Select-Object EnableSMB1Protocol, EnableSMB2Protocol, RequireSecuritySignature, EncryptData, RejectUnencryptedAccess
Get-NetTCPConnection -LocalPort 445 -State Listen
Get-NetFirewallRule -DisplayGroup "File and Printer Sharing" | Select-Object DisplayName, Enabled
```

From the client, confirm the port without attempting a logon:

```bash
nc -vz <target_ip> 445
```

## Support

For issues with SMB configuration:

1. Run diagnostic scripts to identify the problem
2. Check Windows Event Viewer for SMB-related errors
3. Verify network connectivity and firewall settings
4. Review this guide for common solutions
5. Check the project's issue tracker for known problems

## References

- [Microsoft SMB Security Best Practices](https://docs.microsoft.com/en-us/windows-server/storage/file-server/smb-security)
- [SMB Protocol Documentation](https://docs.microsoft.com/en-us/windows/win32/fileio/microsoft-smb-protocol-and-cifs-protocol-overview)
- [Windows Firewall Configuration](https://docs.microsoft.com/en-us/windows/security/threat-protection/windows-firewall/windows-firewall-with-advanced-security) 