from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx
from pydantic import BaseModel, Field

from .config import Settings
from .guardrails import LoopGuard
from .schemas import TOOL_MODELS, ToolCall, validate_tool_call


class AdapterResponse(BaseModel):
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    cost_usd: float = 0.0
    reasoning_details: list[dict[str, Any]] | None = None
    # Preserve the raw tool-call turn. The Gemini 3.7 Flash route currently
    # rejects replayed reasoning_details with "Corrupted thought signature",
    # so those details are intentionally not forwarded on subsequent turns.
    assistant_message: dict[str, Any] | None = None


@dataclass
class OpenRouterAdapter:
    settings: Settings

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [{"type": "function", "function": {
            "name": name,
            "description": (model.__doc__ or f"OHIF viewer action: {name}").strip(),
            "parameters": model.model_json_schema(),
        }} for name, model in TOOL_MODELS.items()]

    def build_request(self, messages: list[dict[str, Any]], images: list[dict[str, str]] | None = None) -> dict[str, Any]:
        output = [dict(message) for message in messages]
        if images:
            content: list[dict[str, Any]] = [{"type": "text", "text": str(output[-1].get("content", ""))}]
            total_image_bytes = 0
            for image in images:
                mime = image.get("mime_type", "")
                if mime not in {"image/jpeg", "image/png"}:
                    raise ValueError("image MIME type is not allowlisted")
                data = image.get("data", "")
                if len(data) > self.settings.max_image_bytes * 4 // 3 + 4:
                    raise ValueError("image payload is too large")
                try:
                    decoded = base64.b64decode(data, validate=True)
                except (binascii.Error, ValueError) as exc:
                    raise ValueError("image payload is invalid") from exc
                if len(decoded) > self.settings.max_image_bytes:
                    raise ValueError("image payload is too large")
                total_image_bytes += len(decoded)
                if total_image_bytes > self.settings.max_total_image_bytes:
                    raise ValueError("aggregate image payload is too large")
                content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}})
            output[-1] = {**output[-1], "content": content}
        return {
            "model": self.settings.model,
            "messages": output,
            "tools": self.tool_definitions(),
            "tool_choice": "auto",
            "max_tokens": self.settings.max_tokens,
        }

    def parse_response(self, payload: dict[str, Any]) -> AdapterResponse:
        try:
            message = payload["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("invalid OpenRouter response") from exc
        calls: list[ToolCall] = []
        for raw in message.get("tool_calls", []):
            try:
                arguments = json.loads(raw["function"]["arguments"])
                if not isinstance(arguments, dict):
                    raise ValueError
                call = ToolCall(id=raw.get("id"), name=raw["function"]["name"], arguments=arguments)
                validate_tool_call(call)
                calls.append(call)
            except (KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
                raise ValueError("invalid tool call in OpenRouter response") from exc
        reasoning = message.get("reasoning_details")
        if reasoning is not None and not isinstance(reasoning, list):
            raise ValueError("invalid reasoning_details in OpenRouter response")
        usage = payload.get("usage") or {}
        return AdapterResponse(
            content=message.get("content") or "",
            tool_calls=calls,
            cost_usd=float(usage.get("cost") or 0),
            reasoning_details=reasoning,
            assistant_message={
                key: message[key]
                for key in ("role", "content", "tool_calls")
                if key in message
            },
        )

    async def complete(self, messages: list[dict[str, Any]], images: list[dict[str, str]] | None = None) -> AdapterResponse:
        if self.settings.openrouter_api_key is None:
            raise RuntimeError("OPENROUTER_API_KEY is not configured")
        headers = {"Authorization": f"Bearer {self.settings.openrouter_api_key.get_secret_value()}", "Content-Type": "application/json"}
        async with httpx.AsyncClient(timeout=self.settings.request_timeout_seconds) as client:
            response = await client.post(self.settings.openrouter_url, headers=headers, json=self.build_request(messages, images))
            response.raise_for_status()
            return self.parse_response(response.json())

    async def run_tool_loop(
        self,
        messages: list[dict[str, Any]],
        executor: Callable[..., Awaitable[dict[str, Any]]],
        guard: LoopGuard,
        images: list[dict[str, str]] | None = None,
    ) -> AdapterResponse:
        """Run validated tools and serialize each assistant tool call before its tool result."""
        if images:
            guard.record_images(len(images))
        while True:
            response = await self.complete(messages, images)
            images = None
            guard.record_cost(response.cost_usd)
            if not response.tool_calls:
                return response
            assistant: dict[str, Any] = response.assistant_message or {
                "role": "assistant",
                "content": response.content,
                "tool_calls": [{
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": json.dumps(call.arguments, separators=(",", ":"))},
                } for call in response.tool_calls],
            }

            messages.append(assistant)
            observation_images: list[str] = []
            for call in response.tool_calls:
                parsed = validate_tool_call(call)
                image_count = 1 if call.name == "observe" else 0
                if call.name == "observe_range":
                    image_count = ((parsed.end - parsed.start) // parsed.stride) + 1  # type: ignore[attr-defined]
                guard.record_step(call.name, call.arguments, images=image_count)
                try:
                    result = await executor(call.name, parsed, call.id)
                except TypeError as exc:
                    if "positional" not in str(exc):
                        raise
                    result = await executor(call.name, parsed)
                image = result.pop("_image", None)
                result_images = result.pop("_images", None)
                if result_images is not None:
                    if call.name != "observe_range" or not isinstance(result_images, list):
                        raise ValueError("multiple images are only valid for observe_range")
                    if not 1 <= len(result_images) <= 12 or not all(isinstance(item, str) for item in result_images):
                        raise ValueError("observe_range must return between 1 and 12 image data URLs")
                # OpenRouter follows the OpenAI tool contract: tool content must
                # remain textual. Multimodal observations are added only after
                # all tool results for the assistant turn, preserving adjacency.
                content = json.dumps(result, separators=(",", ":"))
                messages.append({"role": "tool", "tool_call_id": call.id, "name": call.name, "content": content})
                if image:
                    observation_images.append(image)
                if result_images:
                    observation_images.extend(result_images)
                if call.name in {"finish_exam", "finish"}:
                    return response
            if observation_images:
                messages.append({
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Visual observation returned by the OHIF viewer tool."},
                        *[
                            {"type": "image_url", "image_url": {"url": image}}
                            for image in observation_images
                        ],
                    ],
                })
