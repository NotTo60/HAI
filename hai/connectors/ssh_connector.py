import os

import paramiko

from .base_connector import BaseConnector
from ..utils.logger import get_logger
from ..utils.constants import DEFAULT_SSH_PORT, DEFAULT_TIMEOUT

logger = get_logger("ssh_connector")

# Optional extra known_hosts file. The system known_hosts file is always loaded.
SSH_KNOWN_HOSTS_ENV = "HAI_SSH_KNOWN_HOSTS"


class SSHConnector(BaseConnector):
    """SSH connector that verifies host keys and rejects unknown hosts.

    Trusted keys are loaded from the system known_hosts file. An additional
    file is loaded when ``known_hosts`` is passed or ``HAI_SSH_KNOWN_HOSTS``
    is set. An explicit empty ``known_hosts`` skips that extra file.
    Unknown host keys are never accepted automatically.
    """

    def __init__(
        self,
        host,
        port=DEFAULT_SSH_PORT,
        user=None,
        password=None,
        ssh_key=None,
        timeout=DEFAULT_TIMEOUT,
        client_id=None,
        known_hosts=None,
        **kwargs,
    ):
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.ssh_key = ssh_key
        self.timeout = timeout
        self.client_id = client_id
        self.known_hosts = known_hosts
        self.client = None
        self.extra = kwargs

    def _known_hosts_file(self):
        """Return the extra known_hosts path to load, or None.

        The constructor argument wins over ``HAI_SSH_KNOWN_HOSTS``.
        ``None`` consults the environment. A blank value loads no extra file.
        """
        if self.known_hosts is not None:
            configured = self.known_hosts
        else:
            configured = os.environ.get(SSH_KNOWN_HOSTS_ENV)
        if configured is None:
            return None
        path = os.path.expanduser(str(configured).strip())
        if not path:
            return None
        return path

    def _configure_host_keys(self, client):
        """Trust only known host keys. Never accept an unknown key."""
        client.set_missing_host_key_policy(paramiko.RejectPolicy())
        client.load_system_host_keys()
        known_hosts = self._known_hosts_file()
        if known_hosts is None:
            return
        if not os.path.isfile(known_hosts):
            raise FileNotFoundError(
                f"SSH known_hosts file does not exist: {known_hosts}"
            )
        client.load_host_keys(known_hosts)
        logger.info(f"Loaded SSH known_hosts file: {known_hosts}")

    def connect(self):
        logger.info(f"Connecting to SSH {self.user}@{self.host}:{self.port}")
        if self.client_id:
            logger.info(f"Using client_id: {self.client_id}")
        self.client = paramiko.SSHClient()
        try:
            self._configure_host_keys(self.client)
            if self.ssh_key:
                self.client.connect(
                    hostname=self.host,
                    port=self.port,
                    username=self.user,
                    key_filename=self.ssh_key,
                    timeout=self.timeout,
                    allow_agent=True,
                    look_for_keys=True,
                )
            else:
                self.client.connect(
                    hostname=self.host,
                    port=self.port,
                    username=self.user,
                    password=self.password,
                    timeout=self.timeout,
                    allow_agent=True,
                    look_for_keys=True,
                )
            logger.info("SSH connection established.")
        except Exception as e:
            logger.error(f"SSH connection failed: {e}")
            self.client = None
            raise

    def disconnect(self):
        if self.client:
            self.client.close()
            logger.info("SSH connection closed.")

    def exec_command(self, command):
        if not self.client:
            raise Exception("SSH client not connected.")
        logger.info(f"Executing command: {command}")
        stdin, stdout, stderr = self.client.exec_command(command)
        out = stdout.read().decode()
        err = stderr.read().decode()
        logger.info(f"Command output: {out}")
        if err:
            logger.warning(f"Command error: {err}")
        return out, err

    def is_alive(self):
        """Check if the SSH connection is still alive and functional."""
        if not self.client:
            return False
        try:
            # Try to execute a simple command to test the connection
            self.client.exec_command("echo 'test'", timeout=5)
            return True
        except Exception as e:
            logger.warning(f"SSH connection test failed: {e}")
            return False

    @classmethod
    def connect_cls(cls, host, port=DEFAULT_SSH_PORT, user=None, password=None, ssh_key=None, timeout=DEFAULT_TIMEOUT, client_id=None, known_hosts=None, **kwargs):
        instance = cls(host, port, user, password, ssh_key, timeout, client_id, known_hosts=known_hosts, **kwargs)
        instance.connect()
        return instance
