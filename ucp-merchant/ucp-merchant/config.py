from pathlib import Path
import json

_PROFILE_CACHE = None

def _get_profile() -> dict:
    global _PROFILE_CACHE
    if _PROFILE_CACHE:
        return _PROFILE_CACHE
    profile_path = Path(__file__).parent / "discovery_profile.json"
    with profile_path.open(encoding="utf-8") as f:
        _PROFILE_CACHE = json.load(f)
    return _PROFILE_CACHE

def get_server_version() -> str:
    profile = _get_profile()
    return profile["ucp"]["version"]

def get_capability_names():
    profile = _get_profile()
    capabilities = profile["ucp"]["capabilities"]
    return capabilities