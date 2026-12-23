import datetime
import re
from exceptions import UcpVersionError


_UCP_VERSION_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

def parse_ucp_version(ucp_version: str) -> datetime.date:
    version = ucp_version.strip()

    if not _UCP_VERSION_RE.fullmatch(ucp_version):
        raise UcpVersionError(
            f"Version '{version}' is invalid. Expected YYYY-MM-DD.",
      code="VERSION_INVALID_FORMAT",)

    try:
        return datetime.date.fromisoformat(version)
    except ValueError as exc:
        raise UcpVersionError(
        f"Version '{version}' is invalid. Expected YYYY-MM-DD.",
        code="VERSION_INVALID_FORMAT",
        ) from exc