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
        paper_used_mm: int | None = None,
        route: str = "",
    ) -> dict[str, Any]:
        url = f"{self.cfg.api_base}/print-jobs/{job_id}/ack/"
        body: dict[str, Any] = {"status": status}
        if error_message:
            body["error_message"] = error_message
        if device_label:
            body["device_label"] = device_label
        # 1.2.6: paper this slip used (printed acks only); older servers ignore it.
        if paper_used_mm:
            body["paper_used_mm"] = int(paper_used_mm)
        if route:  # 1.2.7: "main" | "backup" (WiFi backup route)
            body["route"] = route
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

    def new_roll(self, agent_id: str) -> dict[str, Any]:
        """1.2.6: "New roll fitted" from the print app: the server resets this printer's
        paper counter (print-jobs.md § Paper low + printer check)."""
        url = f"{self.cfg.api_base}/print-jobs/agent/new-roll/"
        try:
            res = self.session.post(url, json={"agent_id": agent_id}, timeout=(5, 10))
        except requests.RequestException as exc:
            raise PrintApiError(f"network error: {exc}") from exc
        return self._data(res)

    def reprint_event(self, *, agent_id: str, job_id: str) -> dict[str, Any]:
        """1.2.7: "Reprint last bill" from the print app printed it: Activity line for owners."""
        url = f"{self.cfg.api_base}/print-jobs/agent/reprint-event/"
        try:
            res = self.session.post(url, json={"agent_id": agent_id, "job_id": job_id}, timeout=(5, 10))
        except requests.RequestException as exc:
            raise PrintApiError(f"network error: {exc}") from exc
        return self._data(res)

    def upload_log(
        self, *, agent_id: str, reason: str, text: str, agent_version: str = ""
    ) -> dict[str, Any]:
        """1.2.6: this printer's log for Superadmin (print-jobs.md § Print app log). Runs on
        the upload thread, so it uses its own request, not the poll loop's session."""
        url = f"{self.cfg.api_base}/print-jobs/agent/log/"
        body = {"agent_id": agent_id, "reason": reason, "text": text, "agent_version": agent_version}
        try:
            res = requests.post(url, json=body, headers=dict(self.session.headers), timeout=(5, 15))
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
