"""项目状态的 JSON 文件持久化（原子写、线程锁）。

容器内通过 DATA_DIR=/data 挂载卷；本地默认写到仓库 data/project.json。
首次启动且没有状态文件时，写入内置“演示案例”。
"""

from __future__ import annotations

import copy
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .engine import analyze_project, normalize_project
from .presets import DEFAULT_PRESET, preset_project


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def fresh_state(preset: str = DEFAULT_PRESET) -> dict[str, Any]:
    project = normalize_project(preset_project(preset))
    analysis = analyze_project(project)
    analysis["analyzed_at"] = now_iso()
    return {
        "schema": 1,
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "preset": preset,
        # 样版版本：每次应用返修或录入中改动几何时 +1
        "design_seq": 1,
        # 实测版本：每次保存实测/重测时 +1
        "measure_seq": 1,
        # 当前这套实测是针对哪个 design_seq 测的；返修改样后会落后，必须重测
        "measured_against_design_seq": 1,
        "project": project,
        "analysis": analysis,
        "repair_orders": [],
        "retests": [],
        "submission": None,
        "id_counters": {"order": 0, "retest": 0, "submission": 0},
    }


class Store:
    def __init__(self, path: str | Path | None = None):
        if path is None:
            data_dir = os.environ.get("DATA_DIR") or str(
                Path(__file__).resolve().parent.parent / "data"
            )
            path = Path(data_dir) / "project.json"
        self.path = Path(path)
        self._lock = threading.RLock()
        self._state: dict[str, Any] | None = None
        self._load()

    def _load(self) -> None:
        with self._lock:
            if self.path.exists():
                try:
                    self._state = json.loads(self.path.read_text(encoding="utf-8"))
                    # 轻量兼容：缺字段则补默认
                    self._state.setdefault("repair_orders", [])
                    self._state.setdefault("retests", [])
                    self._state.setdefault("submission", None)
                    self._state.setdefault("id_counters", {})
                    self._state["id_counters"].setdefault("order", 0)
                    self._state["id_counters"].setdefault("retest", 0)
                    self._state["id_counters"].setdefault("submission", 0)
                    return
                except (json.JSONDecodeError, OSError):
                    # 损坏文件不直接覆盖：挪到 .corrupt 并重建
                    backup = self.path.with_suffix(
                        f".corrupt.{datetime.now().strftime('%Y%m%d%H%M%S')}.json"
                    )
                    try:
                        self.path.rename(backup)
                    except OSError:
                        pass
            self._state = fresh_state()
            self._persist_locked()

    def _persist_locked(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        os.replace(tmp, self.path)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._state)

    def mutate(self, fn) -> dict[str, Any]:
        """在锁内修改状态并落盘；fn(state) 可返回任意结果。"""
        with self._lock:
            assert self._state is not None
            result = fn(self._state)
            self._state["updated_at"] = now_iso()
            self._persist_locked()
            return result

    def reset(self, preset: str = DEFAULT_PRESET) -> dict[str, Any]:
        with self._lock:
            self._state = fresh_state(preset)
            self._persist_locked()
            return copy.deepcopy(self._state)
