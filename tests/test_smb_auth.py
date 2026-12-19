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


def test_smb_connect_resets_connection_on_auth_failure(monkeypatch):
    closed = []

    class Rejecting(_FakePysmb):
        def connect(self, ip, port=139, timeout=60):
            return False

        def close(self):
            closed.append(True)

    monkeypatch.setattr(smb_connector, "SMBLibConnection", Rejecting)
    monkeypatch.setattr(smb_connector, "SMB_AVAILABLE", True)
    session = SMBConnection("10.0.0.5", "Administrator", "secret", port=4445)
    assert session.connect() is False
    assert session.connection is None
    assert closed == [True]


def test_smb_connect_resets_connection_on_list_shares_error(monkeypatch):
    closed = []

    class FailingShares(_FakePysmb):
        def listShares(self):
            raise RuntimeError("boom")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(smb_connector, "SMBLibConnection", FailingShares)
    monkeypatch.setattr(smb_connector, "SMB_AVAILABLE", True)
    session = SMBConnection("10.0.0.5", "Administrator", "secret")
    assert session.connect() is False
    assert session.connection is None
    assert closed == [True]


def test_smb_connector_connect_cls_forwards_remote_name_and_port(monkeypatch):
    created = {}

    def factory(*args, **kwargs):
        conn = _FakePysmb(*args, **kwargs)
        created["conn"] = conn
        return conn

    monkeypatch.setattr(smb_connector, "SMBLibConnection", factory)
    monkeypatch.setattr(smb_connector, "SMB_AVAILABLE", True)

    connector = smb_connector.SMBConnector.connect_cls(
        host="10.0.0.9",
        user="Administrator",
        password="secret",
        remote_name="WINBOX",
        port=4445,
        timeout=11,
    )
    assert connector.smb_connection is not None
    assert created["conn"].remote_name == "WINBOX"
    assert created["conn"].connect_args == ("10.0.0.9", 4445, 11)


def test_impacket_connection_and_wrapper_honor_remote_name_and_port(impacket_sessions):
    conn_obj = ImpacketConnection(
        "10.1.2.4",
        "Administrator",
        "secret",
        remote_name="APPHOST",
        port=4445,
        timeout=8,
    )
    assert conn_obj.connect() is True
    assert impacket_sessions[-1].init["remoteName"] == "APPHOST"
    assert impacket_sessions[-1].init["sess_port"] == 4445

    wrapper = ImpacketWrapper(
        host="10.1.2.5",
        user="Administrator",
        password="secret",
        remote_name="DBHOST",
        port=4446,
    )
    wrapper.connect()
    assert impacket_sessions[-1].init["remoteName"] == "DBHOST"
    assert impacket_sessions[-1].init["sess_port"] == 4446


def test_file_transfer_impacket_uses_putfile_and_getfile():
    from hai.core import file_transfer

    calls = {}

    class _FakeImpacketRaw:
        def putFile(self, share, path, callback):
            calls["put"] = (share, path, callback())

        def getFile(self, share, path, callback):
            calls["get"] = (share, path)
            callback(b"downloaded-bytes")

    class _FakeWrapper:
        def __init__(self):
            self.connection = _FakeImpacketRaw()

    conn = _FakeWrapper()
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "src.txt"
        dst = Path(tmp) / "dst.txt"
        src.write_bytes(b"uploaded-bytes")

        assert file_transfer.upload_file(
            conn, str(src), r"\\10.0.0.5\TestShare\nested\a.txt", compress=False
        )
        assert file_transfer.download_file(
            conn, r"//10.0.0.5/TestShare/nested/a.txt", str(dst), decompress=False
        )
        assert dst.read_bytes() == b"downloaded-bytes"

    assert calls["put"] == ("TestShare", "/nested/a.txt", b"uploaded-bytes")
    assert calls["get"] == ("TestShare", "/nested/a.txt")


def test_tunnel_builder_supports_impacket_and_forwards_config(monkeypatch):
    from hai.core.server_schema import ServerEntry, TunnelRoute
    from hai.core.tunnel_builder import TunnelBuilder

    built = []

    class _FakeSMB:
        def __init__(self, **kwargs):
            built.append(("smb", kwargs))

        def connect(self):
            return True

    class _FakeImp:
        def __init__(self, **kwargs):
            built.append(("impacket", kwargs))

        def connect(self):
            return True

    monkeypatch.setattr("hai.core.tunnel_builder.SMBConnector", _FakeSMB)
    monkeypatch.setattr("hai.core.tunnel_builder.ImpacketWrapper", _FakeImp)

    route = TunnelRoute(name="direct", active=True)
    smb_server = ServerEntry(
        hostname="win-smb",
        ip="10.0.0.10",
        user="Administrator",
        password="secret",
        connection_method="smb",
        port=445,
        os="windows",
        config={"domain": "WORKGROUP", "remote_name": "WINSMB"},
    )
    imp_server = ServerEntry(
        hostname="win-imp",
        ip="10.0.0.11",
        user="Administrator",
        password="secret",
        connection_method="impacket",
        port=445,
        os="windows",
        config={"domain": "WORKGROUP", "remote_name": "WINIMP"},
    )
    TunnelBuilder.build(smb_server, route)
    TunnelBuilder.build(imp_server, route)

    assert built[0][0] == "smb"
    assert built[0][1]["domain"] == "WORKGROUP"
    assert built[0][1]["remote_name"] == "WINSMB"
    assert built[0][1]["port"] == 445

    assert built[1][0] == "impacket"
    assert built[1][1]["domain"] == "WORKGROUP"
    assert built[1][1]["remote_name"] == "WINIMP"
    assert built[1][1]["port"] == 445


def test_windows_smb_scripts_and_shell_regressions():
    repo_root = Path(__file__).resolve().parent.parent
    invalid_flags = [
        "-EnableSMB3Protocol",
        "-EnableGuestAccess",
        "-RestrictNullSessAccess",
        "-RestrictNullSessPipes",
        "-RestrictNullSessShares",
    ]
    for rel in (
        "terraform/instances.tf",
        "terraform/windows_smb_setup.ps1",
        "terraform/windows_smb_debug.ps1",
    ):
        text = (repo_root / rel).read_text(encoding="utf-8")
        for flag in invalid_flags:
            assert flag not in text, f"{rel} still contains invalid flag {flag}"
        assert "LocalAccountTokenFilterPolicy" in text, f"{rel} missing LocalAccountTokenFilterPolicy"
        assert '-Type MultiString' in text, f"{rel} should use MultiString for NullSessionShares/Pipes"

    smb_sh = (repo_root / "tests/test_windows_smb_connectivity.sh").read_text(encoding="utf-8")
    smb_sh_code = "\n".join(
        line for line in smb_sh.splitlines() if not line.lstrip().startswith("#")
    )
    assert "-W ." not in smb_sh_code
    assert " -A " in smb_sh_code
    assert "2>&1 >" not in smb_sh_code
