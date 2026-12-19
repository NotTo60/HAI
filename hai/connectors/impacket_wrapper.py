"""
Impacket Wrapper for HAI

This module provides Impacket-based connectivity functionality for the HAI project.
"""

import io
from ..utils.logger import get_logger
from .base_connector import BaseConnector
from .smb_auth import normalize_smb_identity, smb_remote_name
from typing import Optional, Dict, Any
from ..utils.constants import DEFAULT_SMB_PORT, DEFAULT_TIMEOUT

logger = get_logger("impacket_wrapper")

try:
    from impacket.smbconnection import SMBConnection
    from impacket.dcerpc.v5 import rrp, scmr
    from impacket.dcerpc.v5.dtypes import NULL
    from impacket.dcerpc.v5.rpcrt import DCERPCException
    from impacket.dcerpc.v5 import transport
    IMPACKET_AVAILABLE = True
except ImportError:
    SMBConnection = None
    IMPACKET_AVAILABLE = False
    logger.warning("Impacket not available, using placeholder functionality")


def open_impacket_smb(
    host,
    user,
    password=None,
    domain="",
    timeout=DEFAULT_TIMEOUT,
    lmhash="",
    nthash="",
    aes_key="",
    remote_name="",
    port=DEFAULT_SMB_PORT,
):
    """Open an Impacket SMB session on TCP 445 (or configured port).

    The called name is not the target IP. A dotted name makes NTLMv2
    session setup fail against a workgroup host such as EC2 Windows.
    """
    account, ntlm_domain = normalize_smb_identity(user, domain)
    called_name = smb_remote_name(remote_name or host)
    connection = SMBConnection(
        called_name, host, sess_port=port, timeout=timeout
    )
    secret = "" if password is None else password
    if lmhash and nthash:
        connection.login(account, "", ntlm_domain, lmhash=lmhash, nthash=nthash)
    elif aes_key:
        connection.login(account, "", ntlm_domain, aesKey=aes_key)
    else:
        connection.login(account, secret, ntlm_domain)
    return connection, account, ntlm_domain


class ImpacketConnection:
    """Wrapper for Impacket-based connections."""
    
    def __init__(self, host: str, user: str, password: str = None, 
                 domain: str = "", timeout: int = DEFAULT_TIMEOUT,
                 remote_name: str = "", port: int = DEFAULT_SMB_PORT):
        self.host = host
        self.user = user
        self.password = password
        self.domain = domain
        self.timeout = timeout
        self.remote_name = remote_name
        self.port = port
        self.connection = None
    
    def connect(self) -> bool:
        """Establish connection using Impacket."""
        try:
            if IMPACKET_AVAILABLE:
                self.connection, self.user, self.domain = open_impacket_smb(
                    self.host,
                    self.user,
                    self.password,
                    self.domain,
                    timeout=self.timeout,
                    remote_name=self.remote_name,
                    port=self.port,
                )
                logger.info(f"Connected to {self.host} as {self.user} using Impacket")
                return True
            else:
                logger.error("Impacket not available: cannot establish real connection. Install impacket for full functionality.")
                return False
        except Exception as e:
            logger.error(f"Failed to connect to {self.host}: {e}")
            return False
    
    def execute_command(self, command: str) -> Dict[str, Any]:
        """Execute a command via Impacket."""
        try:
            if IMPACKET_AVAILABLE and self.connection:
                # Use direct SMB command execution
                output = self.connection.execute(command)
                return {
                    'success': True,
                    'output': output,
                    'error': None
                }
            else:
                logger.error("Impacket not available: cannot execute command. Install impacket for full functionality.")
                return {
                    'success': False,
                    'output': None,
                    'error': "Impacket not available: install impacket for command execution."
                }
        except Exception as e:
            logger.error(f"Failed to execute command: {e}")
            return {
                'success': False,
                'output': None,
                'error': str(e)
            }
    
    def health_check(self) -> bool:
        """Check if the connection is healthy."""
        try:
            if IMPACKET_AVAILABLE and self.connection:
                # Try to list shares as a health check
                self.connection.listShares()
                return True
            else:
                logger.error("Impacket not available: cannot perform health check. Install impacket for full functionality.")
                return False
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return False
    
    def disconnect(self):
        """Close the connection."""
        if self.connection:
            try:
                if hasattr(self.connection, "logoff"):
                    self.connection.logoff()
                else:
                    self.connection.close()
            except Exception as e:
                logger.warning(f"Error closing Impacket connection: {e}")
            finally:
                self.connection = None


def connect_cls(cls, host, user, password=None, domain="", lmhash="", nthash="", aesKey="", doKerberos=False, kdcHost=None, timeout=DEFAULT_TIMEOUT, client_id=None, **kwargs):
    """Connect using Impacket class."""
    connection = ImpacketConnection(
        host,
        user,
        password,
        domain,
        timeout,
        remote_name=kwargs.get("remote_name", ""),
        port=kwargs.get("port", DEFAULT_SMB_PORT),
    )
    if connection.connect():
        return connection
    return None


class ImpacketWrapper(BaseConnector):
    def __init__(
        self,
        host,
        user,
        password=None,
        domain="",
        lmhash="",
        nthash="",
        aesKey="",
        doKerberos=False,
        kdcHost=None,
        timeout=DEFAULT_TIMEOUT,
        client_id=None,
        remote_name="",
        port=DEFAULT_SMB_PORT,
        **kwargs,
    ):
        self.host = host
        self.user = user
        self.password = password
        self.domain = domain
        self.lmhash = lmhash
        self.nthash = nthash
        self.aesKey = aesKey
        self.doKerberos = doKerberos
        self.kdcHost = kdcHost
        self.timeout = timeout
        self.client_id = client_id
        self.remote_name = remote_name
        self.port = port
        self.connection = None
        self.extra = kwargs

    def connect(self):
        logger.info(
            f"Connecting to {self.host} as {self.user} using Impacket (SMB/NTLM)"
        )
        if self.client_id:
            logger.info(f"Using client_id: {self.client_id}")
        
        if IMPACKET_AVAILABLE:
            try:
                self.connection, self.user, self.domain = open_impacket_smb(
                    self.host,
                    self.user,
                    self.password,
                    self.domain,
                    timeout=self.timeout,
                    lmhash=self.lmhash,
                    nthash=self.nthash,
                    aes_key=self.aesKey,
                    remote_name=self.remote_name,
                    port=self.port,
                )
                logger.info("Impacket connection established successfully.")
            except Exception as e:
                logger.error(f"Failed to establish Impacket connection: {e}")
                self.connection = None
                raise
        else:
            logger.error("Impacket not available: cannot establish real connection. Install impacket for full functionality.")
            raise Exception("Impacket not available: install impacket for connection establishment.")

    def disconnect(self):
        if self.connection:
            try:
                self.connection.logoff()
                logger.info("Impacket connection closed.")
            except Exception as e:
                logger.warning(f"Error closing Impacket connection: {e}")
            finally:
                self.connection = None

    def exec_command(self, command):
        if not self.connection:
            raise Exception("Impacket connection not established.")
        
        logger.info(f"Executing command via Impacket: {command}")
        
        if IMPACKET_AVAILABLE:
            try:
                # Try multiple methods for command execution
                # Method 1: Use WMI for command execution
                try:
                    from impacket.dcerpc.v5 import wmi
                    from impacket.dcerpc.v5.dtypes import NULL
                    
                    # Create WMI connection
                    dce = self.connection.get_dce_rpc()
                    dce.connect()
                    dce.bind(wmi.MSRPC_UUID_WMI)
                    
                    # Execute command via WMI
                    wmi_conn = wmi.WMI(dce)
                    process = wmi_conn.Win32_Process.Create(CommandLine=command)
                    result = f"Process created with ID: {process.ProcessId}"
                    
                    logger.info(f"Result: {result}")
                    return result, ""
                except ImportError as import_error:
                    logger.warning(f"WMI module not available: {import_error}")
                except Exception as e:
                    logger.warning(f"WMI execution failed: {e}")
                
                # Method 2: Use SMB for file-based command execution
                try:
                    # Create a temporary batch file with the command
                    temp_batch = f"temp_cmd_{hash(command)}.bat"
                    batch_content = f"@echo off\n{command}\n"
                    
                    # Upload batch file using SMB
                    buffer = io.BytesIO(batch_content.encode())
                    self.connection.putFile("C$", temp_batch, buffer.read)
                    
                    # Try to execute using WMI
                    try:
                        from impacket.dcerpc.v5 import wmi
                        dce = self.connection.get_dce_rpc()
                        dce.connect()
                        dce.bind(wmi.MSRPC_UUID_WMI)
                        wmi_conn = wmi.WMI(dce)
                        process = wmi_conn.Win32_Process.Create(CommandLine=f"cmd /c C:\\{temp_batch}")
                        result = f"Process created with ID: {process.ProcessId}"
                    except ImportError as import_error:
                        logger.warning(f"WMI module not available: {import_error}")
                        result = f"Command '{command}' prepared for execution via batch file"
                    except Exception as wmi_error:
                        logger.warning(f"WMI execution failed: {wmi_error}")
                        result = f"Command '{command}' prepared for execution via batch file"
                    
                    # Clean up
                    self.connection.deleteFile("C$", temp_batch)
                    
                    logger.info(f"Result: {result}")
                    return result, ""
                except Exception as e:
                    logger.warning(f"SMB file execution failed: {e}")
                
                # All methods failed
                logger.error("All Impacket command execution methods failed.")
                return "", "All Impacket command execution methods failed."
                
            except Exception as e:
                logger.error(f"Command execution failed: {e}")
                return "", str(e)
        else:
            logger.error("Impacket not available: cannot execute command. Install impacket for full functionality.")
            return "", "Impacket not available: install impacket for command execution."

    def is_alive(self):
        """Check if the Impacket connection is still alive and functional."""
        if not self.connection:
            return False
        try:
            if IMPACKET_AVAILABLE:
                # Try to list shares as a health check
                self.connection.listShares()
                return True
            else:
                logger.error("Impacket not available: cannot perform health check. Install impacket for full functionality.")
                return False
        except Exception as e:
            logger.warning(f"Impacket connection test failed: {e}")
            return False

    @classmethod
    def connect_cls(cls, host, user, password=None, domain="", lmhash="", nthash="", aesKey="", doKerberos=False, kdcHost=None, timeout=DEFAULT_TIMEOUT, client_id=None, **kwargs):
        instance = cls(host, user, password, domain, lmhash, nthash, aesKey, doKerberos, kdcHost, timeout, client_id, **kwargs)
        instance.connect()
        return instance
