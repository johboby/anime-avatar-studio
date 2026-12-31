"""角色描述文件：生成、校验、参数快照与撤销栈。"""
from __future__ import annotations

import copy
import hashlib
import json
import random

from . import registry as regmod

SCHEMA = "aas.character/0.1"
RESOLVER_VERSION = "0.1.0"


def _snapshot_hash(ch: dict) -> str:
    payload = {"parts": ch["parts"], "colors": ch["colors"], "expression": ch["expression"]}
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def generate(reg: dict, seed: int, overrides: dict | None = None) -> dict:
    """确定性生成：seed 只决定合法资产空间内的采样，产出完整参数快照。"""
    overrides = overrides or {}
    rng = random.Random(seed)
    combo: dict[str, str] = {}
    for s in regmod.slots(reg):
        sid = s["id"]
        if not s.get("required", True) and rng.random() < 0.35:
            continue
        allowed = regmod.allowed_parts(reg, combo, sid)
        if not allowed:  # 资产或规则异常时降级为空槽
            continue
        combo[sid] = (overrides.get("parts", {}).get(sid)
                      or rng.choice(allowed)["id"])
    colors_choices = {}
    for k, opts in reg.get("colorOptions", {}).items():
        colors_choices[k] = overrides.get("colors", {}).get(k) or rng.choice(opts)
    ch = {
        "schema": SCHEMA,
        "id": f"char-{seed}",
        "seed": seed,
        "assetVersion": reg["version"],
        "resolverVersion": RESOLVER_VERSION,
        "parts": combo,
        "colors": regmod.derive_colors(reg, colors_choices),
        "expression": copy.deepcopy(regmod.DEFAULT_EXPRESSION),
        "license": {"assets": reg.get("license", "unknown"), "output": "由所用部件许可决定"},
    }
    ch["expression"].update(overrides.get("expression", {}))
    ch["parameterSnapshot"] = _snapshot_hash(ch)
    return ch


def validate(reg: dict, ch: dict) -> list[str]:
    errors = []
    if ch.get("schema") != SCHEMA:
        errors.append("schema 版本不匹配")
    if ch.get("assetVersion") != reg["version"]:
        errors.append("assetVersion 与当前资产库不一致，角色可能无法复现")
    for sid, pid in ch.get("parts", {}).items():
        if not any(s["id"] == sid for s in regmod.slots(reg)):
            errors.append(f"未知槽位: {sid}")
        if regmod.part_by_id(reg, pid) is None:
            errors.append(f"未知部件: {pid}")
    for rule_id in regmod.violated_rules(reg, ch.get("parts", {})):
        errors.append(f"违反兼容规则 {rule_id}")
    for k, opts in reg.get("colorOptions", {}).items():
        if ch.get("colors", {}).get(k) not in opts:
            errors.append(f"色槽 {k} 的值不在受控色板内")
    for s in regmod.slots(reg):
        if s.get("required") and s["id"] not in ch.get("parts", {}):
            errors.append(f"必填槽位缺失: {s['id']}")
    if ch.get("parameterSnapshot") != _snapshot_hash(ch):
        errors.append("参数快照不一致（角色被外部改写）")
    return errors


def with_expression(ch: dict, **params) -> dict:
    out = copy.deepcopy(ch)
    out["expression"].update(params)
    out["parameterSnapshot"] = _snapshot_hash(out)
    return out


class History:
    """最小撤销栈：状态即角色 JSON 快照，可直接评测「撤销成功率」。"""

    def __init__(self, initial: dict):
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self.state = copy.deepcopy(initial)

    def apply(self, new_state: dict):
        self._undo.append(copy.deepcopy(self.state))
        self._redo.clear()
        self.state = copy.deepcopy(new_state)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(copy.deepcopy(self.state))
        self.state = self._undo.pop()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(copy.deepcopy(self.state))
        self.state = self._redo.pop()
        return True

    @property
    def depth(self):
        return len(self._undo)
