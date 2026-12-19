"""
SMB Connector for HAI

This module provides SMB connectivity functionality for the HAI project.
"""

from typing import List
from ..utils.constants import DEFAULT_SMB_PORT
from ..utils.logger import get_logger
from .base_connector import BaseConnector
from .smb_auth import normalize_smb_identity, parse_smb_unc, smb_remote_name

logger = get_logger("smb_connector")

try:
    from smb.SMBConnection import SMBConnection as SMBLibConnection
    SIGN_WHEN_REQUIRED = SMBLibConnection.SIGN_WHEN_REQUIRED
    SMB_AVAILABLE = True
except ImportError:
    SMBLibConnection = None
    SIGN_WHEN_REQUIRED = 2
    SMB_AVAILABLE = False
    logger.warning("pysmb is not installed; SMB sessions are unavailable")


class SMBConnection:
    """SMB connection wrapper."""
    
    def __init__(self, host: str, user: str, password: str = None, 
                 domain: str = "", timeout: int = 30, remote_name: str = "",
                 port: int = DEFAULT_SMB_PORT):
        self.host = host
        self.user = user
        self.password = password
        self.domain = domain
        self.timeout = timeout
        self.remote_name = remote_name
        self.port = port
        self.connection = None
    
    def connect(self) -> bool:
        """Open a direct-TCP SMB2/3 session on port 445 and authenticate.

        ``timeout`` belongs to ``connect()``, not the pysmb constructor.
        ``is_direct_tcp`` must be set or pysmb speaks NetBIOS on port 139,
        which EC2 security groups do not expose.
        """
        if not SMB_AVAILABLE:
            logger.error(
                "pysmb is not installed; cannot open an SMB session on port %s.",
                self.port,
            )
            return False
        account, ntlm_domain = normalize_smb_identity(self.user, self.domain)
        called_name = smb_remote_name(self.remote_name or self.host)
        self.user = account
        self.domain = ntlm_domain
        try:
            self.connection = SMBLibConnection(
                account,
                self.password or "",
                "HAI",
                called_name,
                domain=ntlm_domain,
                use_ntlm_v2=True,
                sign_options=SIGN_WHEN_REQUIRED,
                is_direct_tcp=True,
            )
            authenticated = self.connection.connect(
                self.host, self.port, timeout=self.timeout
            )
            if not authenticated:
                logger.error(
                    "SMB authentication failed for %s on %s:%s",
                    account,
                    self.host,
                    self.port,
                )
                self._reset_connection()
                return False
            shares = self.connection.listShares()
            logger.info(f"Connected to SMB on {self.host} as {account}")
            logger.info(f"Available shares: {[share.name for share in shares]}")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to SMB on {self.host}: {e}")
            self._reset_connection()
            return False

    def _reset_connection(self):
        """Close and clear any partially initialized or failed SMB session."""
        if self.connection:
            try:
                self.connection.close()
            except Exception:
                pass
            self.connection = None
    
    def list_shares(self) -> List[str]:
        """List available SMB shares."""
        try:
            if SMB_AVAILABLE and self.connection:
                shares = self.connection.listShares()
                return [share.name for share in shares]
            else:
                logger.error("pysmb is not installed or the SMB session is not open; cannot list shares.")
                return []
        except Exception as e:
            logger.error(f"Failed to list shares: {e}")
            return []
    
    def upload_file(self, local_path: str, remote_path: str) -> bool:
        """Upload a file via SMB."""
        try:
            if SMB_AVAILABLE and self.connection:
                share_name, file_path = parse_smb_unc(remote_path)
                with open(local_path, "rb") as payload:
                    self.connection.storeFile(
                        share_name, file_path, payload, timeout=self.timeout
                    )
                logger.info(f"SMB upload completed: {local_path} -> {remote_path}")
                return True
            else:
                logger.error("pysmb is not installed or the SMB session is not open; cannot upload.")
                return False
        except Exception as e:
            logger.error(f"SMB upload failed: {e}")
            return False

    def download_file(self, remote_path: str, local_path: str) -> bool:
        """Download a file via SMB."""
        try:
            if SMB_AVAILABLE and self.connection:
                share_name, file_path = parse_smb_unc(remote_path)
                with open(local_path, "wb") as payload:
                    self.connection.retrieveFile(
                        share_name, file_path, payload, timeout=self.timeout
                    )
                logger.info(f"SMB download completed: {remote_path} -> {local_path}")
                return True
            else:
                logger.error("pysmb is not installed or the SMB session is not open; cannot download.")
                return False
        except Exception as e:
            logger.error(f"SMB download failed: {e}")
            return False
    
    def health_check(self) -> bool:
        """Check if the SMB connection is healthy."""
        try:
            if SMB_AVAILABLE and self.connection:
                # Try to list shares as a health check
                self.connection.listShares()
                return True
            else:
                logger.error("pysmb is not installed or the SMB session is not open; cannot check health.")
                return False
        except Exception as e:
            logger.error(f"SMB health check failed: {e}")
            return False
    
    def disconnect(self):
        """Close the SMB connection."""
        if self.connection:
            self.connection.close()
            self.connection = None


def connect_cls(cls, host, user, password=None, domain="", lmhash="", nthash="", aesKey="", doKerberos=False, kdcHost=None, timeout=30, client_id=None, **kwargs):
    """Connect using SMB class."""
    remote_name = kwargs.get("remote_name", "")
    port = kwargs.get("port", DEFAULT_SMB_PORT)
    connection = SMBConnection(
        host, user, password, domain, timeout, remote_name=remote_name, port=port
    )
    if connection.connect():
        return connection
    return None


class SMBConnector(BaseConnector):
    """SMB connector for Windows file operations."""
    
    def __init__(self, host: str, user: str, password: str = None, 
                 domain: str = "", timeout: int = 30, client_id: str = None,
                 remote_name: str = "", port: int = DEFAULT_SMB_PORT):
        self.host = host
        self.user = user
        self.password = password
        self.timeout = timeout
        self.domain = domain
        self.client_id = client_id
        self.remote_name = remote_name
        self.port = port
        self.smb_connection = None
    
    def connect(self) -> bool:
        """Establish SMB connection."""
        try:
            self.smb_connection = SMBConnection(
                self.host, self.user, self.password, 
                self.domain, self.timeout, remote_name=self.remote_name,
                port=self.port,
            )
            return self.smb_connection.connect()
        except Exception as e:
            logger.error(f"Failed to establish SMB connection: {e}")
            return False

    @classmethod
    def connect_cls(cls, host, user, password=None, domain="", timeout=30,
                    client_id=None, remote_name="", port=DEFAULT_SMB_PORT, **kwargs):
        """Instantiate and connect an SMBConnector."""
        instance = cls(
            host=host,
            user=user,
            password=password,
            domain=domain,
            timeout=timeout,
            client_id=client_id,
            remote_name=remote_name,
            port=port,
        )
        instance.connect()
        return instance
    
    def disconnect(self):
        """Close SMB connection."""
        if self.smb_connection:
            self.smb_connection.disconnect()
            self.smb_connection = None
    
    def list_shares(self) -> List[str]:
        """List available SMB shares."""
        if not self.smb_connection:
            logger.error("No SMB connection established")
            return []
        
        return self.smb_connection.list_shares()
    
    def health_check(self) -> bool:
        """Check SMB connection health."""
        if not self.smb_connection:
            return False
        
        return self.smb_connection.health_check()
    
    def exec_command(self, command: str) -> tuple:
        """Execute a command via SMB using WMI or PowerShell."""
        if not self.smb_connection:
            raise Exception("SMB connection not established.")
        logger.info(f"Executing command via SMB: {command}")
        
        try:
            # Try to use WMI for command execution
            if SMB_AVAILABLE:
                from impacket.dcerpc.v5 import wmi
                from impacket.dcerpc.v5.dtypes import NULL
                
                # Create WMI connection
                dce = self.smb_connection.get_dce_rpc()
                dce.connect()
                dce.bind(wmi.MSRPC_UUID_WMI)
                
                # Execute command via WMI
                wmi_conn = wmi.WMI(dce)
                result = wmi_conn.exec_query(f"SELECT * FROM Win32_Process WHERE Name='cmd.exe' AND CommandLine='{command}'")
                
                return str(result), ""
            else:
                logger.error("Impacket not available: cannot execute command via SMB. Install impacket for full functionality.")
                return "", "Impacket not available: install impacket for SMB command execution."
        except Exception as e:
            logger.error(f"SMB command execution failed: {e}")
            return "", str(e)
    
    def is_alive(self) -> bool:
        """Check if the SMB connection is still alive and functional."""
        return self.health_check()
