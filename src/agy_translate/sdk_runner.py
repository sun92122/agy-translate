"""Optional enterprise Antigravity Python SDK backend (`google-antigravity`)."""

from __future__ import annotations

import asyncio
import importlib.util
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal, Protocol

from agy_translate.agy_runner import AgyRunner, AgyRunResult, StreamEvent

BackendType = Literal["cli", "sdk"]


class RunnerProtocol(Protocol):
    """Common interface shared between local `agy` CLI runner and enterprise SDK runner."""

    def is_agy_available(self) -> bool:
        """Return True if the selected backend is ready to execute tasks."""
        ...

    def run(
        self,
        prompt: str,
        *,
        on_event: Callable[[StreamEvent], None] | None = None,
        model: str | None = None,
        effort: str | None = None,
        cwd: Path | None = None,
    ) -> AgyRunResult:
        """Run a translation task synchronously."""
        ...

    async def run_async(
        self,
        prompt: str,
        *,
        on_event: Callable[[StreamEvent], Awaitable[None] | None] | None = None,
        model: str | None = None,
        effort: str | None = None,
        cwd: Path | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> AgyRunResult:
        """Run a translation task asynchronously."""
        ...


class SdkRunner:
    """Enterprise backend powered by `google-antigravity` SDK (Gemini API / Vertex AI)."""

    @staticmethod
    def is_sdk_installed() -> bool:
        """Return True if the optional `google-antigravity` package is installed."""
        try:
            return importlib.util.find_spec("google.antigravity") is not None
        except ModuleNotFoundError:
            return False

    def is_agy_available(self) -> bool:
        """Return True if `google-antigravity` SDK is available."""
        return self.is_sdk_installed()

    async def run_async(
        self,
        prompt: str,
        *,
        on_event: Callable[[StreamEvent], Awaitable[None] | None] | None = None,
        model: str | None = None,
        effort: str | None = None,
        cwd: Path | None = None,
        cancel_event: asyncio.Event | None = None,
    ) -> AgyRunResult:
        """Execute a translation task using `google.antigravity.Agent`."""
        if cancel_event is not None and cancel_event.is_set():
            return AgyRunResult(
                exit_code=-1,
                status="cancelled",
                events=[],
                stderr="",
                error_message="Cancelled by user",
            )
        if not self.is_sdk_installed():
            raise RuntimeError(
                "Enterprise SDK backend requires the optional `google-antigravity` package. "
                "Install it with `uv sync --extra enterprise` or `pip install google-antigravity`."
            )

        from google.antigravity import Agent, CapabilitiesConfig, LocalAgentConfig

        config_kwargs: dict[str, object] = {
            "capabilities": CapabilitiesConfig(),
        }
        if model:
            config_kwargs["model"] = model
        if cwd:
            config_kwargs["cwd"] = str(cwd)

        agent_config = LocalAgentConfig(**config_kwargs)
        events: list[StreamEvent] = [StreamEvent(event_type="init", raw={"backend": "sdk"})]

        async def _emit(ev: StreamEvent) -> None:
            events.append(ev)
            if on_event is not None:
                res = on_event(ev)
                if asyncio.iscoroutine(res):
                    await res

        try:
            async with Agent(agent_config) as agent:
                response = await agent.chat(prompt)

                tool_calls = getattr(response, "tool_calls", None)
                if tool_calls is not None:
                    async for call in tool_calls:
                        name = str(getattr(call, "name", "tool"))
                        await _emit(
                            StreamEvent(
                                event_type="step_update",
                                step=name,
                                raw={"tool": name, "args": getattr(call, "args", {})},
                            )
                        )

                chunks: list[str] = []
                async for token in response:
                    chunks.append(str(token))
                final_text = "".join(chunks)
                await _emit(
                    StreamEvent(
                        event_type="result",
                        message=final_text,
                        raw={"status": "SUCCESS", "response": final_text},
                    )
                )
                return AgyRunResult(exit_code=0, status="completed", events=events)
        except Exception as exc:
            err_msg = str(exc)
            lowered = err_msg.lower()
            status: Literal["rate_limited", "quota_exhausted", "failed"] = "failed"
            if "429" in lowered or "rate limit" in lowered:
                status = "rate_limited"
            elif "quota" in lowered or "resource_exhausted" in lowered:
                status = "quota_exhausted"
            await _emit(
                StreamEvent(
                    event_type="error",
                    message=err_msg,
                    is_error=True,
                    raw={"error": err_msg},
                )
            )
            return AgyRunResult(
                exit_code=1,
                status=status,
                events=events,
                stderr=err_msg,
                error_message=err_msg,
            )

    def run(
        self,
        prompt: str,
        *,
        on_event: Callable[[StreamEvent], None] | None = None,
        model: str | None = None,
        effort: str | None = None,
        cwd: Path | None = None,
    ) -> AgyRunResult:
        """Run the enterprise SDK runner synchronously."""
        return asyncio.run(
            self.run_async(prompt, on_event=on_event, model=model, effort=effort, cwd=cwd)
        )


def get_runner_for_backend(backend: BackendType = "cli") -> RunnerProtocol:
    """Return either the local `agy` CLI runner or the optional enterprise SDK runner."""
    if backend == "sdk":
        return SdkRunner()
    return AgyRunner()
