"""Host-key verification for SSHConnector.

Unknown SSH host keys must be rejected. Tests use a fake Paramiko client so
they do not open a network connection.
"""

from pathlib import Path

import paramiko
import pytest

from hai.connectors.ssh_connector import SSHConnector, SSH_KNOWN_HOSTS_ENV
from hai.core.server_schema import ServerEntry, TunnelRoute
from hai.core.tunnel_builder import TunnelBuilder


class FakeSSHClient:
    """Records host-key setup and connection attempts."""

    def __init__(self):
        self.events = []
        self.policy = None

    def set_missing_host_key_policy(self, policy):
        self.policy = policy
        self.events.append(("policy", type(policy).__name__))

    def load_system_host_keys(self, filename=None):
        self.events.append(("system", filename))

    def load_host_keys(self, filename):
        self.events.append(("hosts", filename))

    def connect(self, **kwargs):
        self.events.append(("connect", kwargs.get("hostname")))


@pytest.fixture
def fake_client(monkeypatch):
    created = []

    def factory():
        client = FakeSSHClient()
        created.append(client)
        return client

    monkeypatch.setattr(paramiko, "SSHClient", factory)
    monkeypatch.delenv(SSH_KNOWN_HOSTS_ENV, raising=False)
    return created


def _connector(**kwargs):
    params = {"host": "test-host", "user": "test-user", "password": "test-pass"}
    params.update(kwargs)
    return SSHConnector(**params)


def test_connect_rejects_unknown_hosts_and_loads_system_keys(fake_client):
    connector = _connector()
    connector.connect()

    client = fake_client[0]
    assert isinstance(client.policy, paramiko.RejectPolicy)
    assert client.events == [
        ("policy", "RejectPolicy"),
        ("system", None),
        ("connect", "test-host"),
    ]
    assert connector.client is client


def test_connect_loads_configured_known_hosts_file(fake_client, tmp_path):
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("test-host ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFake\n")

    connector = _connector(known_hosts=str(known_hosts))
    connector.connect()

    assert fake_client[0].events[2] == ("hosts", str(known_hosts))
    assert fake_client[0].events[3][0] == "connect"


def test_known_hosts_argument_overrides_environment(fake_client, tmp_path, monkeypatch):
    from_env = tmp_path / "env_known_hosts"
    from_arg = tmp_path / "arg_known_hosts"
    from_env.write_text("env\n")
    from_arg.write_text("arg\n")
    monkeypatch.setenv(SSH_KNOWN_HOSTS_ENV, str(from_env))

    connector = _connector(known_hosts=f"  {from_arg}  ")
    connector.connect()

    loaded = [event for event in fake_client[0].events if event[0] == "hosts"]
    assert loaded == [("hosts", str(from_arg))]


def test_known_hosts_expands_home_directory(fake_client, tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    known_hosts = tmp_path / ".ssh" / "extra_known_hosts"
    known_hosts.parent.mkdir()
    known_hosts.write_text("home\n")

    connector = _connector(known_hosts="~/.ssh/extra_known_hosts")
    connector.connect()

    loaded = [event for event in fake_client[0].events if event[0] == "hosts"]
    assert loaded == [("hosts", str(known_hosts))]


def test_environment_known_hosts_is_used_when_argument_is_omitted(fake_client, tmp_path, monkeypatch):
    known_hosts = tmp_path / "env_known_hosts"
    known_hosts.write_text("env\n")
    monkeypatch.setenv(SSH_KNOWN_HOSTS_ENV, str(known_hosts))

    connector = _connector()
    assert connector._known_hosts_file() == str(known_hosts)
    connector.connect()

    loaded = [event for event in fake_client[0].events if event[0] == "hosts"]
    assert loaded == [("hosts", str(known_hosts))]


def test_blank_known_hosts_argument_ignores_environment(fake_client, tmp_path, monkeypatch):
    known_hosts = tmp_path / "env_known_hosts"
    known_hosts.write_text("env\n")
    monkeypatch.setenv(SSH_KNOWN_HOSTS_ENV, str(known_hosts))

    connector = _connector(known_hosts="   ")
    connector.connect()

    assert all(event[0] != "hosts" for event in fake_client[0].events)
    assert isinstance(fake_client[0].policy, paramiko.RejectPolicy)


def test_missing_known_hosts_file_fails_before_connect(fake_client, tmp_path):
    missing = tmp_path / "missing_known_hosts"
    connector = _connector(known_hosts=str(missing))

    with pytest.raises(FileNotFoundError, match="known_hosts"):
        connector.connect()

    assert connector.client is None
    assert all(event[0] != "connect" for event in fake_client[0].events)
    assert isinstance(fake_client[0].policy, paramiko.RejectPolicy)


def test_connection_failure_clears_client(fake_client, monkeypatch):
    def fail_connect(self, **kwargs):
        raise paramiko.SSHException("connection refused")

    monkeypatch.setattr(FakeSSHClient, "connect", fail_connect)
    connector = _connector()

    with pytest.raises(paramiko.SSHException):
        connector.connect()

    assert connector.client is None


def test_connect_cls_forwards_known_hosts(fake_client, tmp_path):
    known_hosts = tmp_path / "known_hosts"
    known_hosts.write_text("cls\n")

    connector = SSHConnector.connect_cls(
        host="test-host",
        user="test-user",
        password="test-pass",
        known_hosts=str(known_hosts),
    )

    assert connector.known_hosts == str(known_hosts)
    assert ("hosts", str(known_hosts)) in fake_client[0].events
    assert isinstance(fake_client[0].policy, paramiko.RejectPolicy)


def test_tunnel_builder_forwards_known_hosts(monkeypatch):
    captured = {}

    def capture_connect(self):
        captured["known_hosts"] = self.known_hosts

    monkeypatch.setattr(SSHConnector, "connect", capture_connect)
    server = ServerEntry(
        hostname="test-server",
        ip="192.0.2.10",
        user="test-user",
        connection_method="ssh",
        config={"known_hosts": "/etc/ssh/ssh_known_hosts", "timeout": 5},
    )

    conn = TunnelBuilder.build(server, TunnelRoute(name="direct"))

    assert isinstance(conn, SSHConnector)
    assert captured["known_hosts"] == "/etc/ssh/ssh_known_hosts"
    assert conn.known_hosts == "/etc/ssh/ssh_known_hosts"


def test_production_code_does_not_accept_unknown_host_keys():
    root = Path(__file__).resolve().parents[1]
    forbidden = ("AutoAddPolicy", "WarningPolicy")
    offenders = []
    for path in (root / "hai").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for name in forbidden:
            if name in text:
                offenders.append(f"{path.relative_to(root)} contains {name}")
    assert offenders == []
