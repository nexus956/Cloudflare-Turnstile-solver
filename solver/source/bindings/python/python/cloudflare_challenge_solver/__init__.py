import asyncio
import json
from typing import Any, Optional

from ._native import solve as _solve

__all__ = ["solve", "solve_async"]


def solve(
    url: str,
    *,
    proxy: Optional[str] = None,
    wait: Optional[float] = None,
    seed: Optional[int] = None,
    country: Optional[str] = None,
    detect_country: bool = False,
    synthetic: bool = False,
    unsafe_gpu: bool = False,
    turnstile: bool = False,
    sitekey: Optional[str] = None,
    action: Optional[str] = None,
    cdata: Optional[str] = None,
    clearance_only: bool = False,
    rounds: Optional[int] = None,
    secondary_proxy: Optional[str] = None,
    machine: Optional[str] = None,
    v8_flags: Optional[str] = None,
) -> dict[str, Any]:
    request = {name: value for name, value in locals().items() if value is not None}
    return json.loads(_solve(json.dumps(request)))


async def solve_async(url: str, **options: Any) -> dict[str, Any]:
    return await asyncio.to_thread(solve, url, **options)
