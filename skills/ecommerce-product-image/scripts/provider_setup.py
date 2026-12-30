"""Interactive, no-echo setup of the optional private live API settings."""

import getpass
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from project import HOME, require


def valid_origin(value):
    u = urlsplit(value.strip())
    require(
        u.scheme == "https"
        and u.hostname
        and u.username is None
        and u.port in (None, 443)
        and u.path in ("", "/")
        and not u.query
        and not u.fragment,
        "enter only an HTTPS origin, without credentials, path, query or fragment",
    )
    host = u.hostname.rstrip(".")
    require(
        not any(
            host == domain or host.endswith("." + domain)
            for domain in ("openai.com", "googleapis.com", "openai.azure.com")
        ),
        "use the configured image relay, not a direct model endpoint",
    )
    return f"https://{u.netloc.lower()}"


def configure(
    base_url=None,
    shared_key=None,
    gpt_key=None,
    *,
    reader=input,
    secret_reader=None,
    target=None,
):
    if base_url is None:
        base_url = reader("Image relay HTTPS origin: ")
    origin = valid_origin(base_url)
    secret_reader = secret_reader or getpass.getpass
    if shared_key is None:
        shared_key = secret_reader("Shared API Key (hidden): ")
    require(
        shared_key.strip() and shared_key.isascii() and shared_key.isprintable(),
        "API Key is required",
    )
    if gpt_key is None:
        gpt_key = secret_reader("Separate GPT Key, or Enter to share: ")
    gpt_key = gpt_key.strip() or shared_key.strip()
    require(gpt_key.isascii() and gpt_key.isprintable(), "invalid GPT Key")
    private = (
        Path(target)
        if target
        else Path.home() / ".config" / "agent-secrets" / "ecommerce-product-image"
    )
    private.mkdir(parents=True, exist_ok=True)
    template = json.loads(
        (HOME / "config/providers.example.json").read_text(encoding="utf-8")
    )
    existing = private / "providers.json"
    settings = (
        json.loads(existing.read_text(encoding="utf-8"))
        if existing.exists()
        else template
    )
    require(
        set(settings.get("providers", {})) == {"gemini", "gpt_image"},
        "unexpected private provider config",
    )
    settings["providers"]["gemini"].update(
        enabled=True, base_url=origin, api_key_env="IMAGE_API_KEY"
    )
    settings["providers"]["gpt_image"].update(
        enabled=True, base_url=origin, api_key_env="GPT_IMAGE_API_KEY"
    )
    env = f"IMAGE_API_KEY={shared_key.strip()}\nGPT_IMAGE_API_KEY={gpt_key}\n"
    temp_files = []
    try:
        for filename, data, mode in (
            (
                "providers.json",
                json.dumps(settings, ensure_ascii=False, indent=2) + "\n",
                0o600,
            ),
            ("config.env", env, 0o600),
        ):
            fd, name = tempfile.mkstemp(prefix=".provider-", dir=private, text=True)
            temp_files.append(name)
            if os.name != "nt":
                os.fchmod(fd, mode)
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, private / filename)
        return {
            "status": "configured",
            "models": {k: v["model"] for k, v in settings["providers"].items()},
            "default": settings["default"],
        }
    finally:
        for name in temp_files:
            Path(name).unlink(missing_ok=True)


if __name__ == "__main__":
    result = configure()
    print(json.dumps(result, ensure_ascii=False))
