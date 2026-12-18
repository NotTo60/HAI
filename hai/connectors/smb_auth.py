"""NTLM identity helpers for workgroup SMB, including EC2 Windows.

Stock EC2 Windows listens on TCP 445, not NetBIOS 139. NTLMv2 session setup
fails when the username still contains a domain prefix, or when the domain
(or the NetBIOS called name) is an IP address. pysmb documents an empty
domain as the usual value for a workgroup host.
"""

from __future__ import annotations

import ipaddress
import re

# Dot-free called name used when the target is an IP or DNS name.
# Direct TCP (port 445) does not require the real NetBIOS name.
SMB_IP_REMOTE_NAME = "SMBSERVER"
_NETBIOS_MAX = 15
# "." is the local-SAM marker (".\\Administrator"). It is not a domain.
_LOCAL_DOMAINS = {".", "local", "localhost"}


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value.strip("[]"))
    except ValueError:
        return False
    return True


def smb_remote_name(host: str) -> str:
    """Return a NetBIOS called name with no dots.

    pysmb rejects a dotted remote name during session setup, and an IPv4
    address used as the NTLMv2 target does not match a workgroup SAM account.
    """
    host = (host or "").strip()
    if not host or _is_ip(host) or "." in host:
        return SMB_IP_REMOTE_NAME
    cleaned = re.sub(r"[^A-Za-z0-9-]", "", host).upper()
    if not cleaned:
        return SMB_IP_REMOTE_NAME
    return cleaned[:_NETBIOS_MAX]


def normalize_smb_identity(user: str, domain: str = "") -> tuple[str, str]:
    """Split a Windows logon into ``(username, ntlm_domain)``.

    ``DOMAIN\\user`` is not sent again with a second domain field.
    ``.\\Administrator`` and a domain of ``.`` become a local account
    (empty NTLM domain). An IP address used as the domain is dropped:
    EC2 callers often pass the instance IP there, and Windows then
    returns a logon failure for a correct password.
    """
    user = (user or "").strip()
    domain = (domain or "").strip()

    if "@" in user and "\\" not in user and "/" not in user:
        user_part, domain_part = user.split("@", 1)
        user = user_part.strip()
        domain_part = domain_part.strip()
        if not domain and domain_part and not _is_ip(domain_part):
            domain = domain_part

    for separator in ("\\", "/"):
        if separator not in user:
            continue
        domain_part, user_part = user.split(separator, 1)
        if domain_part == "":
            user = user.lstrip("\\/")
            break
        user = user_part.strip()
        domain_part = domain_part.strip()
        # The prefix is the account's domain. Do not keep a second one.
        if domain_part in ("", "."):
            domain = ""
        else:
            domain = domain_part
        break

    if user.startswith(".\\") or user.startswith("./"):
        user = user[2:]
        domain = ""

    if _is_ip(domain) or domain.lower() in _LOCAL_DOMAINS:
        domain = ""

    return user, domain


def parse_smb_unc(remote_path: str, default_share: str = "C$") -> tuple[str, str]:
    """Split an SMB path into ``(share, /path-inside-share)``.

    ``//host/share/dir/file`` and ``\\\\host\\share\\dir\\file`` both yield
    ``("share", "/dir/file")``. The host is not used as the share name.
    A path with no UNC prefix is placed on ``default_share``.
    """
    if not remote_path:
        return default_share, "/"
    normalized = remote_path.replace("\\", "/")
    if normalized.startswith("//"):
        parts = [part for part in normalized[2:].split("/") if part]
        if len(parts) >= 2:
            share = parts[1]
            rest = "/".join(parts[2:])
        elif len(parts) == 1:
            share = parts[0]
            rest = ""
        else:
            share = default_share
            rest = ""
    else:
        share = default_share
        rest = normalized.lstrip("/")
    if not rest:
        path = "/"
    elif rest.startswith("/"):
        path = rest
    else:
        path = "/" + rest
    return share, path
