"""Configuration discovery and precedence.

Precedence (highest wins):
  1. command line flags: --config, --url, --user, --password
  2. environment variables: PLM_CLI_CONFIG, PLM_CLI_URL, PLM_CLI_USER,
     PLM_CLI_PASSWORD
  3. config file: $PLM_CLI_CONFIG or ~/.config/plm-cli/config.json
     ({"url": "https://wiki.example.org", "user": "alice"}); the
     optional "colors" block overrides single object-kind color groups
     (see display.py KIND_COLORS and the README "Colors" section)

The password is never read from a config file and never persisted.
"""

import getpass
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "plm-cli" / "config.json"

ENV_CONFIG = "PLM_CLI_CONFIG"
ENV_URL = "PLM_CLI_URL"
ENV_USER = "PLM_CLI_USER"
ENV_PASSWORD = "PLM_CLI_PASSWORD"


class ConfigError(Exception):
    """Configuration is missing or invalid."""


@dataclass
class Config:
    url: str = ""
    user: str = ""
    password: str = ""
    json_output: bool = False
    color: bool = True
    insecure: bool = False
    # the raw `colors` override block of the config file (a dict or
    # None); merged over the display.py KIND_COLORS defaults when the
    # palette is built (build_palette) - single invalid specs keep
    # their default and warn, a non-object block is a ConfigError
    colors: object = field(default=None, repr=False)
    config_file: object = field(default=None, repr=False)

    @property
    def api_base(self):
        """Full API base URL, e.g. https://wiki.example.org/doku.php?plm=/api/v1"""
        if not self.url:
            raise ConfigError(
                "no wiki URL configured (use --url, $%s or the config file)"
                % ENV_URL
            )
        return self.url.rstrip("/") + "/doku.php?plm=/api/v1"

    @property
    def password_masked(self):
        if not self.password:
            return "<unset>"
        return "*" * len(self.password)


def _read_config_file(path):
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigError("cannot read config file %s: %s" % (path, exc))
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError("config file %s is not valid JSON: %s" % (path, exc))
    if not isinstance(data, dict):
        raise ConfigError("config file %s must contain a JSON object" % path)
    return data


def load(args):
    """Build the effective Config from a parsed argparse namespace."""
    explicit_file = bool(getattr(args, "config", None)) or ENV_CONFIG in os.environ
    file_path = Path(
        getattr(args, "config", None) or os.environ.get(ENV_CONFIG) or DEFAULT_CONFIG_PATH
    ).expanduser()

    file_data = {}
    if file_path.exists():
        file_data = _read_config_file(file_path)
    elif explicit_file:
        raise ConfigError("config file not found: %s" % file_path)
    if "password" in file_data:
        raise ConfigError(
            "refusing to read 'password' from config file %s - "
            "use --password or $%s instead" % (file_path, ENV_PASSWORD)
        )
    colors = file_data.get("colors")
    if colors is not None and not isinstance(colors, dict):
        raise ConfigError(
            "the 'colors' block in config file %s must be a JSON object"
            % file_path
        )

    def pick(attr, env, key):
        value = getattr(args, attr, None) or os.environ.get(env) or file_data.get(key)
        return value if value is not None else ""

    url = pick("url", ENV_URL, "url")
    user = pick("user", ENV_USER, "user")
    password = getattr(args, "password", None) or os.environ.get(ENV_PASSWORD) or ""
    if user and not password:
        if sys.stdin.isatty():
            password = getpass.getpass("Password for %s: " % user)

    return Config(
        url=url,
        user=user,
        password=password,
        json_output=bool(getattr(args, "json", False)),
        color=sys.stdout.isatty() and not getattr(args, "no_color", False),
        insecure=bool(getattr(args, "insecure", False)),
        colors=colors,
        config_file=file_path if file_data else None,
    )
