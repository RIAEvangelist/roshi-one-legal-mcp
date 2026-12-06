"""Configuration, canonical paths, and One Legal platform constants."""

from __future__ import annotations

import os
from pathlib import Path

from . import CANONICAL_HOSTNAME, DEFAULT_DASHBOARD_PORT

ONE_LEGAL_ORIGIN = "https://platform.onelegal.com"
ONE_LEGAL_IDP_ORIGIN = "https://idp.onelegal.com"
ONE_LEGAL_DEFAULT_BFF = "https://prod-s2-ol-platform-bff.onelegal.com/api/v1"
ONE_LEGAL_OIDC_DISCOVERY = f"{ONE_LEGAL_IDP_ORIGIN}/.well-known/openid-configuration"

DEFAULT_CONFIG_DIR = Path(
    os.environ.get("ONE_LEGAL_MCP_CONFIG_DIR") or (Path.home() / ".roshi-one-legal-mcp")
)
DEFAULT_VAULT_DIR = Path(
    os.environ.get("ONE_LEGAL_MCP_VAULT_DIR") or (Path.home() / "RoshiOneLegal")
)
DEFAULT_EXPORTS_DIR = Path(
    os.environ.get("ONE_LEGAL_MCP_EXPORTS_DIR") or (Path.home() / "OneLegalExports")
)

DEFAULT_PORT = int(os.environ.get("ONE_LEGAL_MCP_PORT") or DEFAULT_DASHBOARD_PORT)
DEFAULT_HOST = os.environ.get("ONE_LEGAL_MCP_HOST") or "127.0.0.1"
LOCAL_HOSTNAME = CANONICAL_HOSTNAME

# Standard California trial-court / eFileCA / One Legal PDF upload limits
# (Appellate courts under CRC 8.74 allow up to 100 MB per file via explicit override.)
DEFAULT_MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
DEFAULT_MAX_ORDER_BYTES = 35 * 1024 * 1024
APPELLATE_MAX_DOCUMENT_BYTES = 100 * 1024 * 1024
CLERK_MESSAGE_MAX_CHARS = 255
POST_JUDGMENT_WAIVER_EXPIRY_DAYS = 60

ORDER_TYPES = (
    "Filing",
    "eServe",
    "Process Serve",
    "Courtesy Copy",
    "Research & Retrieval",
    "Person & Business Locator",
    "Sheriff Delivery",
    "Concierge",
    "Address Research",
)

ORDER_STATUSES = (
    "In Progress",
    "Action Needed",
    "Complete",
    "Accepted",
    "Partially Rejected",
    "Partially Rejected by Court",
    "Partial Rejection",
    "Partially Accepted",
    "Rejected by Court",
    "Serve Failed",
    "Canceled",
    "Pending Skip Trace",
    "Pending Price Quote",
    "Quote Approval Required",
    "International Service Complete",
)

URGENT_STATUSES = frozenset(
    {
        "Rejected by Court",
        "Partially Rejected",
        "Partially Rejected by Court",
        "Partial Rejection",
        "Partially Accepted",
        "Action Needed",
        "Serve Failed",
        "Quote Approval Required",
    }
)


def ensure_private_dir(path: Path) -> Path:
    """Create a directory and tighten permissions on POSIX systems."""
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass
    return path


def tighten_file_permissions(path: Path) -> None:
    """Restrict secret file permissions to owner read/write on POSIX."""
    if os.name != "nt" and path.exists():
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
