from __future__ import annotations

from typing import Any

import requests

from meelmate_print.config import AgentConfig


class PrintApiError(RuntimeError):
    pass


class PrintApi:
    def __init__(self, cfg: AgentConfig):
        self.cfg = cfg
        self.session = requests.Session()
        headers = {
            "Authorization": f"PrintAgent {cfg.token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        # Optional — token already identifies the shop. Sent only if set (extra check).
        if cfg.tenant_slug:
            headers["X-Tenant-Slug"] = cfg.tenant_slug
        self.session.headers.update(headers)

    def poll_params(self, *, limit: int = 20) -> dict[str, Any]:
        """Station-aware poll (server >= Phase 2): identity, stations, kinds we can print.
        The server claims what it returns (pending -> printing)."""
        return {
            "status": "pending",
            "limit": limit,
            "agent_id": self.cfg.agent_id,
            "stations": ",".join(self.cfg.stations),
            "branch": self.cfg.branch,
            "kinds": ",".join(self.cfg.job_kinds()),
        }

    def list_pending(self, *, limit: int = 20) -> list[dict[str, Any]]:
        url = f"{self.cfg.api_base}/print-jobs/"
        try:
            res = self.session.get(
                url,
                params=self.poll_params(limit=limit),
                timeout=(5, 15),
            )
        except requests.RequestException as exc:
            raise PrintApiError(f"network error: {exc}") from exc
        return self._data(res)

    def ack(
        self,
        job_id: str,
        *,
        status: str,
        error_message: str = "",
        device_label: str = "",
    ) -> dict[str, Any]:
        url = f"{self.cfg.api_base}/print-jobs/{job_id}/ack/"
        body: dict[str, Any] = {"status": status}
        if error_message:
            body["error_message"] = error_message
        if device_label:
            body["device_label"] = device_label
        try:
            res = self.session.post(url, json=body, timeout=(5, 15))
        except requests.RequestException as exc:
            raise PrintApiError(f"network error: {exc}") from exc
        return self._data(res)

    def heartbeat(
        self,
        *,
        agent_id: str,
        device_label: str = "",
        transport: str = "",
        os_name: str = "",
        agent_version: str = "",
        printer_status: str = "online",
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        url = f"{self.cfg.api_base}/print-jobs/agent/heartbeat/"
        body: dict[str, Any] = {
            "agent_id": agent_id,
            "device_label": device_label,
            "transport": transport,
            "os_name": os_name,
            "agent_version": agent_version,
            "printer_status": printer_status,
            "meta": meta or {},
            "stations": list(self.cfg.stations),
            "branch": self.cfg.branch,
        }
        try:
            res = self.session.post(url, json=body, timeout=(5, 10))
        except requests.RequestException as exc:
            raise PrintApiError(f"network error: {exc}") from exc
        return self._data(res)

    def _data(self, res: requests.Response) -> Any:
        try:
            payload = res.json()
        except Exception as exc:
            raise PrintApiError(f"HTTP {res.status_code}: invalid JSON ({exc})") from exc
        if res.status_code >= 400 or not payload.get("ok", False):
            err = payload.get("error") or {}
            msg = err.get("message") or res.text[:200]
            raise PrintApiError(f"HTTP {res.status_code}: {msg}")
        return payload.get("data")
