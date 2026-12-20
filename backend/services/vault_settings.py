"""Read the local search scope without launching commands."""
from pathlib import Path
import tomllib

from services.vault_access import VaultAccessError


def settings(config, *, backend=None):
    # Never execute commands from TOML or inherit a different process's Vault defaults.
    with config.open("rb") as stream:
        server = tomllib.load(stream)["mcp_servers"]["navis_vault_readonly"]
    env = server["env"]
    args = server.get("args")
    if not isinstance(args, list) or len(args) != 1 or not isinstance(args[0], str):
        raise VaultAccessError("invalid_configuration")
    # The desktop bundle can live outside the checkout hosting the server.
    entry = Path(args[0])
    if (not entry.is_absolute() or entry.name != "navis_vault_mcp.py"
            or (backend is not None and args != [str(backend / "navis_vault_mcp.py")])):
        raise VaultAccessError("invalid_configuration")
    if (server.get("enabled", True) is not True
            or "search_vault" not in server.get("enabled_tools", ())
            or "search_vault" in server.get("disabled_tools", ())
            or server.get("env_vars")
            or env.get("NAVIS_MCP_ENABLE_JOURNAL_APPEND", "0") != "0"
            or not env.get("NAVIS_MCP_ALLOWED_ROOTS")):
        raise VaultAccessError("invalid_configuration")
    return {key: env[key] for key in (
        "NAVIS_ROOT", "NAVIS_MCP_TIMEZONE", "NAVIS_MCP_ALLOWED_ROOTS", "NAVIS_MCP_DENIED_PATHS",
        "NAVIS_MCP_STATE_DIR", "NAVIS_MCP_SCAN_TIMEOUT_SECONDS") if key in env}
