"""Unit tests for EC2 Windows SMB identity handling. No network."""

import tempfile
from pathlib import Path

import pytest

from hai.connectors import smb_connector
from hai.connectors.impacket_wrapper import ImpacketConnection, ImpacketWrapper
from hai.connectors.smb_auth import (
    normalize_smb_identity,
    parse_smb_unc,
    smb_remote_name,
)
from hai.connectors.smb_connector import SMBConnection


class TestNormalizeSmbIdentity:
    def test_local_administrator_prefix(self):
        assert normalize_smb_identity(".\\Administrator", "") == ("Administrator", "")

    def test_local_administrator_slash(self):
        assert normalize_smb_identity("./Administrator", ".") == ("Administrator", "")

    def test_dotted_domain_marker_is_local(self):
        assert normalize_smb_identity("Administrator", ".") == ("Administrator", "")

    def test_ip_domain_is_dropped(self):
        assert normalize_smb_identity("Administrator", "10.1.2.3") == (
            "Administrator",
            "",
        )

    def test_workgroup_prefix_is_not_doubled(self):
        assert normalize_smb_identity("WORKGROUP\\Administrator", "WORKGROUP") == (
            "Administrator",
            "WORKGROUP",
        )

    def test_workgroup_prefix_fills_empty_domain(self):
        assert normalize_smb_identity("WORKGROUP\\Administrator", "") == (
            "Administrator",
            "WORKGROUP",
        )

    def test_upn_workgroup(self):
        assert normalize_smb_identity("Administrator@WORKGROUP", "") == (
            "Administrator",
            "WORKGROUP",
        )

    def test_upn_ip_suffix_is_dropped(self):
        assert normalize_smb_identity("Administrator@10.1.1.1", "") == (
            "Administrator",
            "",
        )

    def test_computer_name_prefix_is_kept(self):
        assert normalize_smb_identity("EC2AMAZ-ABC\\Administrator", "") == (
            "Administrator",
            "EC2AMAZ-ABC",
        )

    def test_leading_backslash(self):
        assert normalize_smb_identity("\\Administrator", "10.0.0.5") == (
            "Administrator",
            "",
        )


class TestSmbRemoteName:
    def test_ip_is_not_a_called_name(self):
        name = smb_remote_name("10.0.0.5")
        assert "." not in name
        assert name == "SMBSERVER"

    def test_dotted_dns_name(self):
        assert smb_remote_name("ec2.internal") == "SMBSERVER"

    def test_short_hostname(self):
        assert smb_remote_name("fileserver") == "FILESERVER"

    def test_netbios_length_limit(self):
        assert len(smb_remote_name("long-hostname-over-fifteen")) <= 15


class TestParseSmbUnc:
    def test_unc_host_is_not_the_share(self):
        share, path = parse_smb_unc("//10.0.0.5/C$/Windows/Temp/a.txt")
        assert share == "C$"
        assert path == "/Windows/Temp/a.txt"

    def test_backslash_unc(self):
        share, path = parse_smb_unc("\\\\10.0.0.5\\TestShare\\a.txt")
        assert share == "TestShare"
        assert path == "/a.txt"

    def test_relative_path_uses_admin_share(self):
        share, path = parse_smb_unc("folder/a.txt")
        assert share == "C$"
        assert path == "/folder/a.txt"


class _FakePysmb:
    def __init__(self, username, password, my_name, remote_name, **kwargs):
        self.username = username
        self.password = password
        self.my_name = my_name
        self.remote_name = remote_name
        self.kwargs = kwargs
        self.connect_args = None
        self.stored = None

    def connect(self, ip, port=139, timeout=60):
        self.connect_args = (ip, port, timeout)
        return True

    def listShares(self):
        share = type("Share", (), {"name": "C$"})()
        return [share]

    def storeFile(self, share, path, file_obj, timeout=30, **kwargs):
        self.stored = (share, path, file_obj.read(), timeout)


def test_connect_uses_direct_tcp_445(monkeypatch):
    created = {}

    def factory(*args, **kwargs):
        conn = _FakePysmb(*args, **kwargs)
        created["conn"] = conn
        return conn

    monkeypatch.setattr(smb_connector, "SMBLibConnection", factory)
    monkeypatch.setattr(smb_connector, "SMB_AVAILABLE", True)

    session = SMBConnection(
        "10.0.0.5",
        ".\\Administrator",
        "secret",
        domain="10.0.0.5",
        timeout=7,
    )
    assert session.connect() is True

    conn = created["conn"]
    assert conn.username == "Administrator"
    assert conn.kwargs["domain"] == ""
    assert conn.kwargs["use_ntlm_v2"] is True
    assert conn.kwargs["is_direct_tcp"] is True
    assert conn.kwargs["sign_options"] == smb_connector.SIGN_WHEN_REQUIRED
    assert "timeout" not in conn.kwargs
    assert "." not in conn.remote_name
    assert conn.connect_args == ("10.0.0.5", 445, 7)


def test_upload_targets_the_share_not_the_host(monkeypatch):
    created = {}

    def factory(*args, **kwargs):
        conn = _FakePysmb(*args, **kwargs)
        created["conn"] = conn
        return conn

    monkeypatch.setattr(smb_connector, "SMBLibConnection", factory)
    monkeypatch.setattr(smb_connector, "SMB_AVAILABLE", True)

    session = SMBConnection("10.0.0.5", "Administrator", "secret")
    assert session.connect() is True
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "payload.txt"
        local.write_text("hello", encoding="utf-8")
        assert session.upload_file(str(local), r"\\10.0.0.5\C$\Windows\Temp\a.txt")

    share, path, data, timeout = created["conn"].stored
    assert share == "C$"
    assert path == "/Windows/Temp/a.txt"
    assert data == b"hello"
    assert timeout == session.timeout


def test_auth_failure_does_not_list_shares(monkeypatch):
    class Rejecting(_FakePysmb):
        def connect(self, ip, port=139, timeout=60):
            return False

        def listShares(self):
            raise AssertionError("listShares must not run after a failed logon")

    monkeypatch.setattr(smb_connector, "SMBLibConnection", Rejecting)
    monkeypatch.setattr(smb_connector, "SMB_AVAILABLE", True)
    session = SMBConnection("10.0.0.5", "Administrator", "secret")
    assert session.connect() is False


class _FakeImpacket:
    def __init__(self, remoteName="", remoteHost="", myName=None, sess_port=445, timeout=60, **kwargs):
        self.init = {
            "remoteName": remoteName,
            "remoteHost": remoteHost,
            "sess_port": sess_port,
            "timeout": timeout,
        }
        self.login_args = None

    def login(self, user, password, domain="", **kwargs):
        self.login_args = (user, password, domain, kwargs)


@pytest.fixture
def impacket_sessions(monkeypatch):
    created = []

    def factory(*args, **kwargs):
        conn = _FakeImpacket(*args, **kwargs)
        created.append(conn)
        return conn

    monkeypatch.setattr("hai.connectors.impacket_wrapper.SMBConnection", factory)
    monkeypatch.setattr("hai.connectors.impacket_wrapper.IMPACKET_AVAILABLE", True)
    return created


def test_impacket_connection_normalizes_local_admin(impacket_sessions):
    session = ImpacketConnection(
        "10.1.2.3",
        ".\\Administrator",
        "secret",
        domain="10.1.2.3",
        timeout=9,
    )
    assert session.connect() is True
    conn = impacket_sessions[-1]
    assert conn.init["remoteHost"] == "10.1.2.3"
    assert conn.init["sess_port"] == 445
    assert conn.init["timeout"] == 9
    assert "." not in conn.init["remoteName"]
    assert conn.login_args[:3] == ("Administrator", "secret", "")


def test_impacket_wrapper_keeps_explicit_workgroup(impacket_sessions):
    wrapper = ImpacketWrapper(
        host="10.1.2.3",
        user="WORKGROUP\\Administrator",
        password="secret",
        domain="OTHER",
    )
    wrapper.connect()
    conn = impacket_sessions[-1]
    assert conn.login_args[:3] == ("Administrator", "secret", "WORKGROUP")
    assert wrapper.user == "Administrator"
    assert wrapper.domain == "WORKGROUP"
