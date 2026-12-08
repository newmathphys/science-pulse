from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

import requests

from .config import Config
from .storage import SCHEMA, Storage

LOGGER = logging.getLogger(__name__)


def _sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _chunks(items: List[Dict[str, Any]], size: int):
    for index in range(0, len(items), size):
        yield items[index : index + size]


def to_sql(snapshot: Dict[str, List[Dict[str, Any]]]) -> str:
    """SQL-дамп снимка состояния (схема + INSERT OR REPLACE) для D1."""
    lines = [SCHEMA.strip(), ""]
    for table, rows in snapshot.items():
        for row in rows:
            if not row:
                continue
            columns = list(row.keys())
            values = ", ".join(_sql_literal(row[column]) for column in columns)
            lines.append(f"INSERT OR REPLACE INTO {table} ({', '.join(columns)}) VALUES ({values});")
    return "\n".join(lines) + "\n"


class StateSync:
    """D1-Primary состояние через Cloudflare Worker (`/api/state`).

    D1 — источник истины для CI; локальный SQLite — рабочая копия/кэш.
    Запись защищена lease-lock, чтобы два раннера не публиковали одновременно.
    HTTP инъектируется — тесты идут без сети.
    """

    def __init__(
        self,
        config: Config,
        storage: Storage,
        http_post: Optional[Callable[..., Any]] = None,
        http_get: Optional[Callable[..., Any]] = None,
    ):
        self.config = config
        self.storage = storage
        self._post = http_post or requests.post
        self._get = http_get or requests.get

    def available(self) -> bool:
        return bool(self.config.cf_worker_url and self.config.ingest_secret)

    def endpoint(self) -> str:
        return f"{self.config.cf_worker_url}/api/state"

    def acquire_lock(self, owner: str, ttl_s: int = 900) -> Dict[str, Any]:
        """Захватывает lease-lock D1. Возвращает ok=False, если lock занят.

        На время rollout старый Worker может ещё не знать `/lock`: 404/405
        считаются «degraded» и не блокируют конвейер, если lock_required=false.
        """
        if not self.available():
            return {"ok": False, "error": "CF_WORKER_URL/INGEST_SECRET не заданы"}
        if not str(owner or "").strip():
            return {"ok": False, "error": "пустой owner lock"}
        headers = {"Authorization": f"Bearer {self.config.ingest_secret}"}
        try:
            response = self._post(
                f"{self.endpoint()}/lock",
                headers=headers,
                json={"owner": str(owner)[:200], "ttl_s": max(30, int(ttl_s))},
                timeout=30,
            )
        except Exception as exc:
            return {"ok": False, "error": f"lock: {str(exc)[:200]}"}
        payload: Dict[str, Any] = {}
        try:
            raw = response.json() if hasattr(response, "json") else {}
            if isinstance(raw, dict):
                payload = raw
        except Exception:
            payload = {}
        status = getattr(response, "status_code", 0)
        required = bool((self.config.raw.get("edge") or {}).get("lock_required", False))
        if status in (404, 405) or (
            status in (200, 201, 204) and not payload.get("ok") and not payload.get("locked")
        ):
            if not required:
                return {
                    "ok": True,
                    "degraded": "lock endpoint not deployed; single-writer disabled",
                    "error": "",
                }
        if status not in (200, 201, 204):
            return {
                "ok": False,
                "locked": bool(payload.get("locked")),
                "owner": str(payload.get("owner") or ""),
                "expires_at": payload.get("expires_at"),
                "error": str(payload.get("error") or f"lock HTTP {status}"),
            }
        return {
            "ok": bool(payload.get("ok")),
            "locked": bool(payload.get("locked")),
            "owner": str(payload.get("owner") or ""),
            "expires_at": payload.get("expires_at"),
            "error": str(payload.get("error") or ""),
        }

    def release_lock(self, owner: str) -> Dict[str, Any]:
        """Освобождает lease-lock, только если owner совпадает."""
        if not self.available():
            return {"ok": False, "error": "CF_WORKER_URL/INGEST_SECRET не заданы"}
        headers = {"Authorization": f"Bearer {self.config.ingest_secret}"}
        try:
            response = self._post(
                f"{self.endpoint()}/unlock",
                headers=headers,
                json={"owner": str(owner)[:200]},
                timeout=30,
            )
            payload = response.json() if hasattr(response, "json") else {}
            if not isinstance(payload, dict):
                payload = {}
        except Exception as exc:
            return {"ok": False, "error": f"unlock: {str(exc)[:200]}"}
        return {
            "ok": bool(payload.get("ok")) and getattr(response, "status_code", 0) in (200, 201, 204),
            "released": bool(payload.get("released")),
            "error": str(payload.get("error") or ""),
        }

    def counts(self) -> Dict[str, int]:
        return {table: len(rows) for table, rows in self.storage.snapshot().items()}

    def export_sql(self) -> str:
        return to_sql(self.storage.snapshot())

    # Зависимые от поста таблицы: их строки уходят в ОДНОМ запросе с постом,
    # который Worker применяет атомарной транзакцией (`env.DB.batch`). Так в D1 не
    # возникает ни «published без публикации», ни «публикация без поста».
    DEPENDENT_TABLES = ("publications", "metrics")

    def push(self, batch_size: int = 200, include_metrics: Optional[bool] = None) -> Dict[str, Any]:
        if not self.available():
            return {"ok": False, "error": "CF_WORKER_URL/INGEST_SECRET не заданы", "rows": 0, "batches": 0}
        snapshot = self.storage.snapshot()
        if include_metrics is None:
            include_metrics = bool((self.config.raw.get("edge") or {}).get("push_metrics", False))
        if not include_metrics:
            # metrics — append-only history; ежедневный full-push сжигает D1 rows_written.
            snapshot.pop("metrics", None)
        headers = {"Authorization": f"Bearer {self.config.ingest_secret}"}
        endpoint = self.endpoint()
        size = max(1, int(batch_size))
        rows = 0
        failed = 0
        batches = 0
        aborted = ""
        for tables in self._packages(snapshot, size):
            batches += 1
            count = sum(len(items) for items in tables.values())
            try:
                response = self._post(endpoint, headers=headers, json={"tables": tables}, timeout=60)
                ok = getattr(response, "status_code", 0) in (200, 201, 204)
            except Exception as exc:
                LOGGER.warning("State push %s: %s", ",".join(tables), exc)
                ok = False
            if not ok:
                # Прерываем push целиком: пост и его публикации идут одним атомарным
                # пакетом, поэтому рассогласование в D1 создать нельзя.
                failed += count
                aborted = next(iter(tables), "")
                LOGGER.warning("State push прерван на пакете %s: батч не принят", aborted)
                break
            rows += count
        result = {"ok": failed == 0, "rows": rows, "failed": failed, "batches": batches, "endpoint": endpoint}
        if aborted:
            result["aborted"] = aborted
        return result

    def _packages(self, snapshot: Dict[str, List[Dict[str, Any]]], size: int):
        """Самосогласованные пакеты: пост + его публикации/метрики в одном запросе.

        Пакет становится одной транзакцией D1 на стороне Worker, поэтому даже сбой
        между запросами не оставит пост без публикаций или публикацию без поста.
        """
        posts = snapshot.get("posts") or []
        dependents = {table: snapshot.get(table) or [] for table in self.DEPENDENT_TABLES}
        dep_by_post: Dict[str, Dict[str, List[Dict[str, Any]]]] = {
            table: {} for table in self.DEPENDENT_TABLES
        }
        for table, items in dependents.items():
            for row in items:
                dep_by_post[table].setdefault(row.get("post_id"), []).append(row)
        packages: List[Dict[str, List[Dict[str, Any]]]] = []
        current: Dict[str, List[Dict[str, Any]]] = {}
        current_count = 0
        for post in posts:
            pid = post.get("id")
            group: Dict[str, List[Dict[str, Any]]] = {"posts": [post]}
            for table in self.DEPENDENT_TABLES:
                dep = dep_by_post[table].get(pid) or []
                if dep:
                    group[table] = dep
            group_count = sum(len(items) for items in group.values())
            if current_count and current_count + group_count > size:
                packages.append(current)
                current, current_count = {}, 0
            for table, items in group.items():
                current.setdefault(table, []).extend(items)
            current_count += group_count
        if current:
            packages.append(current)
        # Зависимые строки без своего поста в снимке — отдельным пакетом (Worker отклонит).
        sent_posts = {post.get("id") for post in posts}
        for table in self.DEPENDENT_TABLES:
            orphans = [row for row in dependents[table] if row.get("post_id") not in sent_posts]
            for chunk in _chunks(orphans, size):
                packages.append({table: chunk})
        # Независимые таблицы (sources/seen/kv) — отдельными пакетами, вне FK-связей.
        for table, items in snapshot.items():
            if table == "posts" or table in self.DEPENDENT_TABLES:
                continue
            for chunk in _chunks(items, size):
                if chunk:
                    packages.append({table: chunk})
        return packages

    def pull(self) -> Dict[str, Any]:
        """Скачивает полный снимок D1 и монотонно сливает его в локальный SQLite."""
        if not self.available():
            return {"ok": False, "error": "CF_WORKER_URL/INGEST_SECRET не заданы", "merged": {}}
        try:
            response = self._get(
                f"{self.endpoint()}?full=1",
                headers={"Authorization": f"Bearer {self.config.ingest_secret}"},
                timeout=60,
            )
            payload = response.json()
        except Exception as exc:
            LOGGER.warning("State pull: %s", exc)
            return {"ok": False, "error": str(exc)[:200], "merged": {}}
        if not payload.get("ok", True):
            return {"ok": False, "error": str(payload)[:200], "merged": {}}
        merged = self.storage.merge_snapshot(payload.get("tables") or {})
        return {"ok": True, "merged": merged, "endpoint": self.endpoint()}

    def sync(self, batch_size: int = 200) -> Dict[str, Any]:
        """Pull → Push: забрать свежий стейт из D1, затем отправить локальный.

        Если pull не удался, push запрещён: пустая локальная БД не должна
        затереть D1.
        """
        pull_result = self.pull()
        if not pull_result.get("ok"):
            return {
                "ok": False,
                "pull": pull_result,
                "push": {"ok": False, "skipped": "pull failed"},
            }
        push_result = self.push(batch_size=batch_size)
        return {
            "ok": bool(pull_result.get("ok") and push_result.get("ok")),
            "pull": pull_result,
            "push": push_result,
        }
