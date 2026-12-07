"""ONNX Runtime による 30 クラス軽量アイコン分類器推論。

`onnxruntime` と ONNX 重みファイル（明示パス / `VREPLAY_ICON_CLS_ONNX` / 既定パス）が
利用可能な場合に 32x32 アイコンパッチを 1 バッチで分類し、ロスターマスク付き softmax
確率を返す。未導入・未配置・推論失敗時は例外を出さず ``None`` を返し、呼び出し元が
現行の CCOEFF テンプレート照合へ安全にフォールバックできる。
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np

DEFAULT_CLASSES: tuple[str, ...] = (
    "astra",
    "breach",
    "brimstone",
    "chamber",
    "clove",
    "cypher",
    "deadlock",
    "fade",
    "gekko",
    "harbor",
    "hush",
    "iso",
    "jett",
    "kayo",
    "killjoy",
    "miks",
    "neon",
    "omen",
    "phoenix",
    "raze",
    "reyna",
    "sage",
    "skye",
    "sova",
    "tejo",
    "veto",
    "viper",
    "vyse",
    "waylay",
    "yoru",
)
DEFAULT_INPUT_SIZE = 32
DEFAULT_TARGET_DIAM_PX = 12.5
DEFAULT_TEMPERATURE = 0.685
DEFAULT_MEAN: tuple[float, float, float] = (0.45, 0.42, 0.40)
DEFAULT_STD: tuple[float, float, float] = (0.20, 0.20, 0.21)

DEFAULT_MODEL_PATH = Path(__file__).resolve().parent / "data" / "icon_cls.onnx"
_EXTRA_MODEL_PATHS = (
    Path("/content/drive/MyDrive/valorant-replay/icon_cls.onnx"),
)


def norm_agent_name(name: str) -> str:
    """エージェント名表記揺れ（KAY/O, Kayo 等）を ``vreplay.agents._norm`` と同一規則で正規化する。"""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _default_meta() -> dict[str, Any]:
    classes = list(DEFAULT_CLASSES)
    return {
        "classes": classes,
        "class_to_idx": {c: i for i, c in enumerate(classes)},
        "input_size": DEFAULT_INPUT_SIZE,
        "target_diam_px": DEFAULT_TARGET_DIAM_PX,
        "temperature": DEFAULT_TEMPERATURE,
        "normalization_in_model": True,
        "mean": list(DEFAULT_MEAN),
        "std": list(DEFAULT_STD),
    }


def resolve_model_path(model_path: str | Path | None = None) -> Path | None:
    """利用可能な分類器 ONNX パスを解決する。見つからなければ ``None``。"""
    if model_path is not None and str(model_path).strip():
        p = Path(model_path)
        return p if p.is_file() and p.stat().st_size > 0 else None

    candidates: list[Path] = []
    env_p = os.environ.get("VREPLAY_ICON_CLS_ONNX", "").strip()
    if env_p:
        candidates.append(Path(env_p))
    candidates.append(DEFAULT_MODEL_PATH)
    candidates.extend(_EXTRA_MODEL_PATHS)
    for p in candidates:
        if p.is_file() and p.stat().st_size > 0:
            return p
    return None


def _merge_meta_dict(meta: dict[str, Any], raw: dict[str, Any]) -> None:
    if isinstance(raw.get("classes"), (list, tuple)) and raw["classes"]:
        meta["classes"] = [norm_agent_name(str(c)) for c in raw["classes"]]
    if raw.get("input_size") is not None:
        meta["input_size"] = max(8, int(raw["input_size"]))
    if raw.get("target_diam_px") is not None:
        meta["target_diam_px"] = float(raw["target_diam_px"])
    if raw.get("temperature") is not None:
        meta["temperature"] = max(1e-6, float(raw["temperature"]))
    if raw.get("normalization_in_model") is not None:
        meta["normalization_in_model"] = bool(raw["normalization_in_model"])
    if isinstance(raw.get("mean"), (list, tuple)) and len(raw["mean"]) == 3:
        meta["mean"] = [float(v) for v in raw["mean"]]
    if isinstance(raw.get("std"), (list, tuple)) and len(raw["std"]) == 3:
        meta["std"] = [float(v) for v in raw["std"]]


def _load_meta(model_path: Path, sess: Any = None) -> dict[str, Any]:
    meta = _default_meta()
    for cand in (
        model_path.with_name("icon_cls_meta.json"),
        model_path.with_suffix(".meta.json"),
    ):
        if cand.is_file():
            try:
                raw = json.loads(cand.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    _merge_meta_dict(meta, raw)
                    break
            except Exception:
                pass
    if sess is not None:
        try:
            cmap = sess.get_modelmeta().custom_metadata_map
            if isinstance(cmap, dict) and cmap:
                parsed: dict[str, Any] = {}
                for k, v in cmap.items():
                    if isinstance(v, str):
                        try:
                            parsed[k] = json.loads(v)
                        except Exception:
                            parsed[k] = v
                    else:
                        parsed[k] = v
                _merge_meta_dict(meta, parsed)
        except Exception:
            pass
    meta["class_to_idx"] = {norm_agent_name(c): i for i, c in enumerate(meta["classes"])}
    return meta


@lru_cache(maxsize=4)
def _load_session_cached(path_str: str) -> tuple[Any, dict[str, Any]] | None:
    try:
        import onnxruntime as ort
    except Exception:
        return None
    try:
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.inter_op_num_threads = 1
        avail = set(ort.get_available_providers() or [])
        providers = ["CUDAExecutionProvider"] if "CUDAExecutionProvider" in avail else ["CPUExecutionProvider"]
        if "CPUExecutionProvider" in avail and "CPUExecutionProvider" not in providers:
            providers.append("CPUExecutionProvider")
        sess = ort.InferenceSession(path_str, opts, providers=providers)
        meta = _load_meta(Path(path_str), sess=sess)
        return sess, meta
    except Exception:
        return None


def load_session(model_path: str | Path | None = None) -> tuple[Any, dict[str, Any]] | None:
    """ONNX Runtime セッションとメタデータの組を返す。利用不可時は ``None``。"""
    p = resolve_model_path(model_path)
    if p is None:
        return None
    return _load_session_cached(str(p.resolve()))


def extract_crops(
    frame_bgr: np.ndarray,
    centers_px: Sequence[tuple[int, int]],
    D: float,
    *,
    patch_size: int = DEFAULT_INPUT_SIZE,
    target_diam: float = DEFAULT_TARGET_DIAM_PX,
    normalization_in_model: bool = True,
    mean: Sequence[float] = DEFAULT_MEAN,
    std: Sequence[float] = DEFAULT_STD,
) -> np.ndarray:
    """候補中心周りのミニマップパッチを切り出し、RGB ``[0, 1]`` の NCHW バッチ配列を返す。"""
    ps = max(8, int(patch_size))
    if not centers_px:
        return np.zeros((0, 3, ps, ps), dtype=np.float32)

    h, w = frame_bgr.shape[:2]
    bgr = frame_bgr[:, :, :3]
    side = max(16, int(round(ps * (float(D) / float(target_diam))))) if D > 0 and target_diam > 0 else ps
    padded = cv2.copyMakeBorder(bgr, side, side, side, side, cv2.BORDER_REPLICATE)
    half = side // 2

    patches: list[np.ndarray] = []
    for cx_raw, cy_raw in centers_px:
        cx = min(w - 1, max(0, int(round(float(cx_raw)))))
        cy = min(h - 1, max(0, int(round(float(cy_raw)))))
        y0 = cy + side - half
        x0 = cx + side - half
        patch = padded[y0 : y0 + side, x0 : x0 + side]
        if patch.shape[0] != ps or patch.shape[1] != ps:
            interp = cv2.INTER_AREA if side > ps else cv2.INTER_LINEAR
            patch = cv2.resize(patch, (ps, ps), interpolation=interp)
        rgb = cv2.cvtColor(patch, cv2.COLOR_BGR2RGB)
        patches.append(rgb)

    batch = np.stack(patches, axis=0).astype(np.float32) / 255.0
    batch = np.ascontiguousarray(batch.transpose(0, 3, 1, 2), dtype=np.float32)
    if not normalization_in_model:
        m = np.asarray(mean, dtype=np.float32).reshape(1, 3, 1, 1)
        s = np.maximum(1e-6, np.asarray(std, dtype=np.float32).reshape(1, 3, 1, 1))
        batch = np.ascontiguousarray((batch - m) / s, dtype=np.float32)
    return batch


def predict_logits(
    frame_bgr: np.ndarray | None,
    centers_px: Sequence[tuple[int, int]],
    D: float,
    *,
    session: Any = None,
    model_path: str | Path | None = None,
    meta: dict[str, Any] | None = None,
) -> tuple[np.ndarray, dict[str, Any]] | None:
    """全候補中心のパッチを 1 バッチ推論し ``(logits, meta)`` を返す。失敗時は ``None``。"""
    if frame_bgr is None or not isinstance(frame_bgr, np.ndarray) or frame_bgr.size == 0:
        return None
    if frame_bgr.ndim != 3 or frame_bgr.shape[2] < 3:
        return None

    sess: Any
    resolved_meta: dict[str, Any]
    if isinstance(session, tuple) and len(session) == 2:
        sess, resolved_meta = session
        if not isinstance(resolved_meta, dict):
            resolved_meta = _default_meta()
    elif session is not None:
        sess = session
        if isinstance(meta, dict):
            resolved_meta = _default_meta()
            _merge_meta_dict(resolved_meta, meta)
            resolved_meta["class_to_idx"] = {
                norm_agent_name(c): i for i, c in enumerate(resolved_meta["classes"])
            }
        else:
            resolved_meta = _default_meta()
    else:
        loaded = load_session(model_path)
        if loaded is None:
            return None
        sess, resolved_meta = loaded

    if sess is None:
        return None

    n_classes = len(resolved_meta["classes"])
    if not centers_px:
        return np.zeros((0, n_classes), dtype=np.float32), resolved_meta

    try:
        batch = extract_crops(
            frame_bgr,
            centers_px,
            D,
            patch_size=int(resolved_meta.get("input_size", DEFAULT_INPUT_SIZE)),
            target_diam=float(resolved_meta.get("target_diam_px", DEFAULT_TARGET_DIAM_PX)),
            normalization_in_model=bool(resolved_meta.get("normalization_in_model", True)),
            mean=resolved_meta.get("mean", DEFAULT_MEAN),
            std=resolved_meta.get("std", DEFAULT_STD),
        )
        inputs = sess.get_inputs()
        in_name = inputs[0].name if inputs else "input"
        outputs_meta = sess.get_outputs() if hasattr(sess, "get_outputs") else None
        out_names = [outputs_meta[0].name] if outputs_meta else None
        outputs = sess.run(out_names, {in_name: batch})
        if not outputs:
            return None
        logits = np.asarray(outputs[0], dtype=np.float32)
        if logits.ndim != 2 or logits.shape[0] != len(centers_px) or logits.shape[1] < n_classes:
            return None
        if not np.all(np.isfinite(logits)):
            return None
        return logits, resolved_meta
    except Exception:
        return None


def unmasked_softmax(logits_row: np.ndarray, *, temperature: float = 1.0) -> np.ndarray:
    """1 候補分の全クラス生ロジットへ温度スケーリング付き softmax を適用する。"""
    t = max(1e-6, float(temperature))
    z = np.asarray(logits_row, dtype=np.float64) / t
    z = z - np.max(z)
    e = np.exp(z)
    return e / np.sum(e)


def masked_softmax(
    logits_row: np.ndarray,
    class_to_idx: dict[str, int],
    allowed_agents: Sequence[str],
    *,
    temperature: float = 1.0,
) -> dict[str, float] | None:
    """``allowed_agents`` へロジットをマスクして softmax 確率辞書を返す。未知エージェント混入時は ``None``。"""
    if not allowed_agents:
        return {}
    norms: list[str] = []
    for a in allowed_agents:
        na = norm_agent_name(str(a))
        if na not in class_to_idx:
            return None
        norms.append(na)

    uniq_norms = list(dict.fromkeys(norms))
    idxs = [class_to_idx[na] for na in uniq_norms]
    row = np.asarray(logits_row, dtype=np.float64)
    t = max(1e-6, float(temperature))
    z = row[idxs] / t
    z = z - np.max(z)
    e = np.exp(z)
    probs = e / np.sum(e)
    p_by_norm = {na: float(p) for na, p in zip(uniq_norms, probs)}
    return {a: p_by_norm[na] for a, na in zip(allowed_agents, norms)}
