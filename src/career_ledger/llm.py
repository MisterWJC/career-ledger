"""One conversation with the Claude API that returns structured output on every turn."""
from __future__ import annotations

DEFAULT_MODEL = "claude-opus-5-5"


class ModelError(Exception):
    """The model could not produce a usable result."""


class ClaudeSession:
    """Keeps the conversation, so each new turn sees the earlier turns."""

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
