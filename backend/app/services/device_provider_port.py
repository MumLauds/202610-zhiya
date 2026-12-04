"""Typed, closed-by-default device provider boundary.

No network client, API key, vendor URL or arbitrary callable. These request
types are internal server-derived values, not public HTTP request models.
This release contains no implementation that may send a real request.
"""
from dataclasses import dataclass, field
from typing import Protocol

from app.services.device_auth import DeviceAuthError


@dataclass(frozen=True)
class AskInput:
    call_id: str
    question: str = field(repr=False)
    evidence_json: str = field(repr=False)


@dataclass(frozen=True)
class AsrInput:
    call_id: str
    wav: bytes = field(repr=False)


@dataclass(frozen=True)
class TtsInput:
    call_id: str
    text: str = field(repr=False)


@dataclass(frozen=True)
class ProviderResult:
    # No implicit success for a technical failure, no retry loop.
    outcome: str
    actual_micros: int | None = None
    text: str | None = field(default=None,repr=False)
    audio: bytes | None = field(default=None,repr=False)
    reliable: bool = False


class DeviceProviderPort(Protocol):
    async def ask(self,request:AskInput) -> ProviderResult: ...
    async def transcribe(self,request:AsrInput) -> ProviderResult: ...
    async def synthesize(self,request:TtsInput) -> ProviderResult: ...


class SealedDeviceProvider:
    """The only production implementation for release v1: unconditional deny."""
    async def ask(self,request:AskInput) -> ProviderResult:
        raise DeviceAuthError(403,"CAPABILITY_UNAVAILABLE")

    async def transcribe(self,request:AsrInput) -> ProviderResult:
        raise DeviceAuthError(403,"CAPABILITY_UNAVAILABLE")

    async def synthesize(self,request:TtsInput) -> ProviderResult:
        raise DeviceAuthError(403,"CAPABILITY_UNAVAILABLE")
