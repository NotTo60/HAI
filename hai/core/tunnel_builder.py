from ..connectors.impacket_wrapper import ImpacketWrapper
from ..connectors.smb_connector import SMBConnector
from ..connectors.ssh_connector import SSHConnector
from ..utils.logger import get_logger
from ..utils.constants import (
    DEFAULT_SMB_PORT, DEFAULT_SSH_PORT, DEFAULT_TIMEOUT
)

logger = get_logger("tunnel_builder")


class TunnelBuilder:
    @staticmethod
    def build(server, route):
        logger.info(f"Building tunnel to {server.hostname} via {route.name}")
        method = server.connection_method
        config = server.config or {}
        if method == "ssh":
            conn = SSHConnector(
                host=server.ip,
                port=server.port or DEFAULT_SSH_PORT,
                user=server.user,
                password=server.password,
                ssh_key=server.ssh_key,
                timeout=config.get("timeout", DEFAULT_TIMEOUT),
                client_id=config.get("client_id"),
                known_hosts=config.get("known_hosts"),
            )
        elif method == "smb":
            conn = SMBConnector(
                host=server.ip,
                user=server.user,
                password=server.password,
                domain=config.get("domain", ""),
                timeout=config.get("timeout", DEFAULT_TIMEOUT),
                client_id=config.get("client_id"),
                remote_name=config.get("remote_name", ""),
                port=server.port or DEFAULT_SMB_PORT,
            )
        elif method in ("custom", "impacket"):
            conn = ImpacketWrapper(
                host=server.ip,
                user=server.user,
                password=server.password,
                domain=config.get("domain", ""),
                lmhash=config.get("lmhash", ""),
                nthash=config.get("nthash", ""),
                aesKey=config.get("aesKey", ""),
                doKerberos=config.get("doKerberos", False),
                kdcHost=config.get("kdcHost"),
                timeout=config.get("timeout", DEFAULT_TIMEOUT),
                client_id=config.get("client_id"),
                remote_name=config.get("remote_name", ""),
                port=server.port or DEFAULT_SMB_PORT,
            )
        elif method == "ftp":
            from ..connectors.ftp_connector import FTPConnector
            conn = FTPConnector(
                host=server.ip,
                user=server.user,
                password=server.password,
                timeout=config.get("timeout", DEFAULT_TIMEOUT),
                client_id=config.get("client_id"),
            )
        else:
            raise Exception(f"Unknown connection method: {method}")
        conn.connect()
        return conn
