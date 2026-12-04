"""Minimal client for the standard SMM panel API v2."""

import httpx


class SmmError(Exception):
    """The panel answered with an error, e.g. {"error": "..."}."""


class SmmClient:
    def __init__(self, api_url: str, api_key: str, timeout: float = 30.0):
        self._url = api_url
        self._key = api_key
        # Redirects are off on purpose: the API key travels in the request body.
        self._http = httpx.AsyncClient(timeout=timeout, follow_redirects=False)

    async def _call(self, action: str, **params):
        payload = {"key": self._key, "action": action, **params}
        response = await self._http.post(self._url, json=payload)
        response.raise_for_status()
        try:
            data = response.json()
        except ValueError as exc:
            raise SmmError("panel returned a non-JSON response") from exc
        # Many panels return HTTP 200 even for failures, so check the body too.
        if isinstance(data, dict) and "error" in data:
            raise SmmError(str(data["error"]))
        return data

    async def services(self):
        return await self._call("services")

    async def balance(self):
        return await self._call("balance")

    async def add(self, service: int, link: str, quantity: int):
        return await self._call("add", service=service, link=link, quantity=quantity)

    async def status(self, order_id: str):
        return await self._call("status", order=order_id)

    async def close(self):
        await self._http.aclose()
