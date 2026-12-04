"""Model backends. Each backend is one conversation that returns a validated pydantic object on every turn."""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel, ValidationError

DEFAULT_MODEL = "claude-opus-5-5"

# Agent CLIs that the user is already logged in to. No API key is needed.
# Each command gets the prompt on stdin, or in place of {prompt}. It answers on stdout, or in the file {out}.
# Every command turns the agent's tools off: a job description is outside text and must not drive a shell.
CLI_BACKENDS: dict[str, list[str]] = {
    "claude-code": [
        "claude", "-p", "--tools", "", "--no-session-persistence", "--disable-slash-commands",
        "--strict-mcp-config", "--setting-sources", "",
        "--system-prompt", "You produce structured data for a command line tool. Follow the message exactly.",
    ],
    "codex": ["codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "-o", "{out}", "-"],
    "antigravity": ["agy", "--sandbox", "--mode", "plan", "--disable-slash-commands", "-p", "{prompt}"],
}
BACKEND_ORDER = ["claude-code", "codex", "antigravity", "api"]
TIMEOUT_SECONDS = 600


class ModelError(Exception):
    """The model could not produce a usable result."""


def detect() -> str:
    """Pick the first backend that is available on this machine."""
    for name in BACKEND_ORDER:
        if name == "api":
            if os.environ.get("ANTHROPIC_API_KEY"):
                return name
        elif shutil.which(CLI_BACKENDS[name][0]):
            return name
    raise ModelError(
        "no model backend found; install Claude Code, Codex or Antigravity, set ANTHROPIC_API_KEY, or pass --backend-cmd"
    )


def open_session(
    output_format: type[BaseModel],
    backend: str = "auto",
    command: str | None = None,
    model: str | None = None,
    effort: str = "medium",
):
    """Return (backend name, session). A custom command wins over the backend name."""
    if command:
        return "custom", CliSession(output_format, shlex.split(command))
    name = detect() if backend == "auto" else backend
    if name == "api":
        return name, ClaudeSession(output_format, model=model or DEFAULT_MODEL, effort=effort)
    argv = list(CLI_BACKENDS[name])
    if model:
        at = 2 if name == "codex" else 1  # codex takes options after its "exec" subcommand
        argv[at:at] = ["--model", model]
    return name, CliSession(output_format, argv)


def parse_json(text: str) -> dict:
    """Read the JSON object from a reply. Agent CLIs often wrap it in a code fence or a sentence."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("the reply holds no JSON object")
    return json.loads(text[start : end + 1])


class CliSession:
    """One conversation through an agent CLI.

    Each turn is a new process that gets the whole transcript, so no CLI needs a resume flag.
    The CLI output is not trusted: the reply must parse and must pass the pydantic model.
    """

    def __init__(self, output_format: type[BaseModel], argv: list[str]):
        self._output_format, self._argv = output_format, argv
        self._transcript: list[str] = []

    def start(self, system: str, prompt: str):
        self._transcript = [system, prompt]
        return self._turn()

    def revise(self, feedback: str):
        self._transcript.append(feedback)
        return self._turn()

    def _turn(self):
        schema = json.dumps(self._output_format.model_json_schema(), ensure_ascii=False)
        ending = f"Return one JSON object and nothing else. It must match this JSON Schema:\n{schema}"
        problem = ""
        for _ in range(2):  # one repair attempt when the reply does not parse or does not match the schema
            reply = self._run("\n\n".join([*self._transcript, *([problem] if problem else []), ending]))
            try:
                result = self._output_format.model_validate(parse_json(reply))
            except (ValueError, ValidationError) as exc:
                problem = f"Your last reply was not usable: {str(exc)[:500]}"
                continue
            self._transcript.append(f"<your_previous_output>\n{result.model_dump_json()}\n</your_previous_output>")
            return result
        raise ModelError(f"{self._argv[0]} returned no valid result after one repair attempt")

    def _run(self, prompt: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "reply.txt"
            argv = [a.replace("{out}", str(out)).replace("{prompt}", prompt) for a in self._argv]
            on_stdin = not any("{prompt}" in a for a in self._argv)
            try:
                done = subprocess.run(
                    argv, input=prompt if on_stdin else "", capture_output=True, text=True, timeout=TIMEOUT_SECONDS
                )
            except FileNotFoundError as exc:
                raise ModelError(f"command not found: {self._argv[0]}") from exc
            except subprocess.TimeoutExpired as exc:
                raise ModelError(f"{self._argv[0]} did not answer within {TIMEOUT_SECONDS} seconds") from exc
            if done.returncode != 0:
                detail = (done.stderr or done.stdout).strip()[-300:]
                raise ModelError(f"{self._argv[0]} exited with status {done.returncode}: {detail}")
            return out.read_text(encoding="utf-8") if out.exists() else done.stdout


class ClaudeSession:
    """One conversation with the Claude API. It keeps the messages, so each new turn sees the earlier turns."""

    def __init__(self, output_format: type, model: str = DEFAULT_MODEL, effort: str = "medium"):
        import anthropic  # optional dependency: pip install "career-ledger[draft]"

        self._client = anthropic.Anthropic()  # credentials come from the environment
        self._output_format, self._model, self._effort = output_format, model, effort
        self._system = ""
        self._messages: list[dict] = []

    def start(self, system: str, prompt: str):
        self._system = system
        self._messages = [{"role": "user", "content": prompt}]
        return self._call()

    def revise(self, feedback: str):
        self._messages.append({"role": "user", "content": feedback})
        return self._call()

    def _call(self):
        import anthropic

        try:
            response = self._client.beta.messages.parse(
                model=self._model,
                max_tokens=16000,
                system=self._system,
                messages=self._messages,
                output_format=self._output_format,
                output_config={"effort": self._effort},
                # If a safety classifier declines the request, the API retries it on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.AuthenticationError as exc:
            raise ModelError("no valid Claude API credentials; set ANTHROPIC_API_KEY") from exc
        except TypeError as exc:
            # The client raises TypeError, not AuthenticationError, when it finds no credentials at all.
            if "authentication" not in str(exc):
                raise
            raise ModelError("no Claude API credentials; set ANTHROPIC_API_KEY or use another --backend") from exc
        except anthropic.RateLimitError as exc:
            raise ModelError("the Claude API rate limit was hit; try again later") from exc
        except anthropic.APIStatusError as exc:
            raise ModelError(f"the Claude API returned status {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ModelError("the Claude API could not be reached") from exc
        if response.stop_reason == "refusal":
            raise ModelError("the model declined the request")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise ModelError(f"the model returned no complete result (stop_reason={response.stop_reason})")
        # Append the full content, not only the text. The API needs the thinking blocks back unchanged.
        self._messages.append({"role": "assistant", "content": response.content})
        return response.parsed_output
