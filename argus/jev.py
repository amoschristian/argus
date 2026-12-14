"""Jev transport for the payroll classifier.

Jev reads a piece of state and answers typed questions with calibrated
probabilities. Argus asks one question of the pull requests the path and
keyword rules did not match: is this payroll? (`tracker.py` owns the question;
this module owns getting it answered.)

Two transports, chosen at first use:

  commandcode-api  HTTP to Command Code's Provider API (`v1/systemone`) with
                   CMD_API_KEY — the same subscription, no subprocess, ~1s.
  commandcode      `cmd -p <request> -m typesafe/jev` — reuses the CLI login
                   already on this machine, no key of its own, ~2s per call.

A key that is present but rejected must not cost a 401 on every pull request:
once the API refuses, the CLI answers for the rest of the process. Any other
failure leaves the verdict to the rules, which is the behaviour before the
model existed.
"""

import asyncio
import json
import logging
import os
import shutil
from pathlib import Path

import httpx

logger = logging.getLogger(__name__)

PROVIDER_ENDPOINT = "https://api.commandcode.ai/provider/v1/systemone"
PROVIDER_TIMEOUT_SECONDS = 8.0
COMMANDCODE_MODEL = "typesafe/jev"
COMMANDCODE_TIMEOUT_SECONDS = 20.0

MODEL_BY_TRANSPORT = {
    "commandcode-api": COMMANDCODE_MODEL,
    "commandcode": COMMANDCODE_MODEL,
}

_cmd_binary: str | None | bool = False  # False = not resolved yet
_api_unusable = False


def transport() -> str | None:
    """Return the transport to use, or None when nothing can answer.

    ARGUS_JEV_TRANSPORT forces one ("off" disables the fallback). Otherwise a
    subscription key wins over shelling out to the CLI.
    """
    forced = os.environ.get("ARGUS_JEV_TRANSPORT", "").strip().lower()
    if forced in ("off", "none", "disabled"):
        return None
    if forced in MODEL_BY_TRANSPORT:
        return forced
    if commandcode_api_key() and not _api_unusable:
        return "commandcode-api"
    if cmd_binary() is not None:
        return "commandcode"
    return None


def commandcode_api_key() -> str | None:
    """The Provider API key — the same one that authenticates the CLI."""
    return os.environ.get("CMD_API_KEY") or os.environ.get("COMMANDCODE_API_KEY")


def cmd_binary() -> str | None:
    """Locate the Command Code CLI, or None if this machine has no install."""
    global _cmd_binary
    if _cmd_binary is not False:
        return _cmd_binary

    found = os.environ.get("ARGUS_CMD") or shutil.which("cmd")
    if not found:
        # nvm installs into ~/.nvm/versions/node/<version>/bin, which the
        # systemd user PATH does not include.
        installed = sorted(Path.home().glob(".nvm/versions/node/*/bin/cmd"))
        found = str(installed[-1]) if installed else None

    _cmd_binary = found
    return _cmd_binary


async def ask(request: dict) -> dict | None:
    """Send one typed request and return the answer body, or None."""
    global _api_unusable
    if transport() is None:
        return None
    if transport() == "commandcode-api":
        try:
            return await _ask_api(request)
        except Exception as error:
            _api_unusable = True
            logger.warning("Provider API refused (%s); using the CLI from here", error)
            if cmd_binary() is None:
                return None
    return await _ask_cli(request)


async def _ask_api(request: dict) -> dict:
    async with httpx.AsyncClient(timeout=PROVIDER_TIMEOUT_SECONDS) as client:
        response = await client.post(
            PROVIDER_ENDPOINT,
            headers={"Authorization": f"Bearer {commandcode_api_key()}"},
            json=request,
        )
        response.raise_for_status()
        return response.json()


async def _ask_cli(request: dict) -> dict | None:
    """One headless `cmd` run: the request JSON is the prompt, stdout the answer."""
    binary = cmd_binary()
    if binary is None:
        return None

    environment = dict(os.environ)
    # The launcher is `#!/usr/bin/env node`, and node lives beside it.
    environment["PATH"] = str(Path(binary).parent) + os.pathsep + environment.get("PATH", "")

    process = await asyncio.create_subprocess_exec(
        binary, "-p", json.dumps(request), "-m", COMMANDCODE_MODEL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=environment,
        cwd=str(Path.home()),
    )
    try:
        stdout, stderr = await asyncio.wait_for(
            process.communicate(), COMMANDCODE_TIMEOUT_SECONDS
        )
    except asyncio.TimeoutError:
        process.kill()
        await process.wait()
        raise

    if process.returncode != 0:
        raise RuntimeError(
            f"cmd exited {process.returncode}: {stderr.decode(errors='replace')[:300]}"
        )
    # A fresh CLI process can emit a notice before the answer, so start
    # decoding at the first object rather than at byte zero.
    text = stdout.decode(errors="replace")
    start = text.find("{")
    if start == -1:
        raise RuntimeError(f"cmd printed no JSON: {text[:300]!r}")
    value = json.JSONDecoder().raw_decode(text, start)[0]
    if not isinstance(value, dict):
        raise RuntimeError(f"cmd printed no JSON object: {text[:300]!r}")
    return value
