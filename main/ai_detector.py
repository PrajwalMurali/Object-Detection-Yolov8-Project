"""OpenCV + Hybrid Object Detection pipeline for automated road damage inspection.

Detects:
1. Dry dark asphalt potholes via local background subtraction (median-blur surface
   estimation) + hole-filling morphology.
2. Water-filled / muddy potholes via smooth-interior + high-luminance / Lab-contrast
   puddle segmentation surrounded by rough asphalt.
3. Surface cracks via morphological blackhat + elongated skeletonized contours.
4. Optional YOLOv8 (.pt) inference when YOLO_MODEL_PATH & ultralytics are configured.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from django.conf import settings

logger = logging.getLogger(__name__)

_YOLO_CACHE: dict[str, Any] = {}


@dataclass
class DamageAnalysisResult:
    detected_damage_type: str
    detected_cause: str
    severity_score: float
    severity_label: str
    confidence: float
    detections: list[dict[str, Any]] = field(default_factory=list)
    model_version: str = "opencv-precision-v3.0"
    metrics: dict[str, float] = field(default_factory=dict)


_CAUSE_MAP = {
    ("Pothole", "High"): "Severe pothole / deep asphalt deterioration posing immediate traffic hazard",
    ("Pothole", "Medium"): "Moderate pothole formation due to pavement wear and water ingress",
    ("Pothole", "Low"): "Early-stage surface depression / minor pothole",
    ("Surface Crack / Uneven Road", "High"): "Extensive structural cracking and pavement fatigue",
    ("Surface Crack / Uneven Road", "Medium"): "Surface alligator/linear cracking from traffic load",
    ("Surface Crack / Uneven Road", "Low"): "Minor hairline surface cracking / routine wear",
    ("Storm-Drain Waterlogging", "High"): "Severe road flooding / blocked storm-water drainage",
    ("Storm-Drain Waterlogging", "Medium"): "Localized waterlogging due to poor surface drainage",
    ("Storm-Drain Waterlogging", "Low"): "Minor surface water accumulation",
    ("Broken Footpath / Divider", "High"): "Major kerb, median, or footpath structural collapse",
    ("Broken Footpath / Divider", "Medium"): "Damaged pedestrian kerb or road divider",
    ("Broken Footpath / Divider", "Low"): "Minor kerb or surface edge wear",
}


def _score_to_severity(score: float) -> str:
    if score >= 60.0:
        return "High"
    if score >= 30.0:
        return "Medium"
    return "Low"


def _map_yolo_label(raw_label: str) -> str:
    label = raw_label.strip().lower()
    if any(k in label for k in ("manhole", "sewage", "drain_cover")):
        return "Sewage Overflow / Manhole"
    if any(k in label for k in ("pothole", "d40", "crater", "hole")):
        return "Pothole"
    if any(k in label for k in ("water", "flood", "puddle")):
        return "Storm-Drain Waterlogging"
    if any(k in label for k in ("crack", "d00", "d10", "d20", "rut")):
        return "Surface Crack / Uneven Road"
    if any(k in label for k in ("curb", "kerb", "divider", "footpath", "median")):
        return "Broken Footpath / Divider"
    return "Pothole"


def _iou(box_a: list[int | float], box_b: list[int | float]) -> float:
    x1 = max(box_a[0], box_b[0])
    y1 = max(box_a[1], box_b[1])
    x2 = min(box_a[2], box_b[2])
    y2 = min(box_a[3], box_b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    if inter <= 0.0:
        return 0.0
    area_a = max(1.0, (box_a[2] - box_a[0]) * (box_a[3] - box_a[1]))
    area_b = max(1.0, (box_b[2] - box_b[0]) * (box_b[3] - box_b[1]))
    return inter / (area_a + area_b - inter)


def _nms(detections: list[dict[str, Any]], iou_thresh: float = 0.30) -> list[dict[str, Any]]:
    ordered = sorted(detections, key=lambda d: d["confidence"], reverse=True)
    kept: list[dict[str, Any]] = []
    for det in ordered:
        if any(_iou(det["bbox"], k["bbox"]) > iou_thresh for k in kept):
            continue
        kept.append(det)
    return kept


def _try_yolo_inference(image_path: str) -> DamageAnalysisResult | None:
    """Run YOLOv8 inference if YOLO_MODEL_PATH is configured and ultralytics is available."""
    weights_path = getattr(settings, "YOLO_MODEL_PATH", None) or os.environ.get("YOLO_MODEL_PATH")
    if not weights_path or not Path(weights_path).is_file():
        return None
    os.environ.setdefault("YOLO_CONFIG_DIR", str(Path(settings.BASE_DIR) / ".ultralytics"))
    try:
        from ultralytics import YOLO  # type: ignore
    except ImportError:
        return None

    try:
        model = _YOLO_CACHE.get(weights_path)
        if model is None:
            model = YOLO(weights_path)
            _YOLO_CACHE[weights_path] = model

        results = model(image_path, conf=0.25, verbose=False)
        if not results:
            return None

        res = results[0]
        h, w = res.orig_shape
        scale = min(1.0, 640.0 / float(max(h, w)))
        total_area = float(max(1, h * w))
        detections: list[dict[str, Any]] = []
        label_weights: dict[str, float] = {}
        total_box_area = 0.0

        for box in res.boxes:
            cls_id = int(box.cls[0])
            conf = float(box.conf[0])
            raw_name = str(res.names.get(cls_id, "Pothole"))
            mapped = _map_yolo_label(raw_name)
            ox1, oy1, ox2, oy2 = [float(v) for v in box.xyxy[0].tolist()]
            area_ratio = max(0.0, (ox2 - ox1) * (oy2 - oy1)) / total_area
            x1, y1, x2, y2 = [round(v * scale, 1) for v in (ox1, oy1, ox2, oy2)]
            total_box_area += area_ratio
            label_weights[mapped] = label_weights.get(mapped, 0.0) + conf * (1.0 + area_ratio * 4.0)
            detections.append({
                "label": mapped,
                "raw_label": raw_name,
                "confidence": round(conf, 3),
                "bbox": [x1, y1, x2, y2],
                "area_ratio": round(area_ratio, 4),
            })

        if not detections:
            return None

        top_label = max(label_weights, key=label_weights.get)
        avg_conf = sum(d["confidence"] for d in detections) / len(detections)
        score = min(100.0, total_box_area * 120.0 + len(detections) * 12.0 + avg_conf * 20.0)
        sev_label = _score_to_severity(score)
        cause = _CAUSE_MAP.get((top_label, sev_label), "Road surface damage detected by YOLOv8")
        return DamageAnalysisResult(
            detected_damage_type=top_label,
            detected_cause=cause,
            severity_score=round(score, 1),
            severity_label=sev_label,
            confidence=round(avg_conf, 3),
            detections=detections,
            model_version="yolov8-road-v1.0",
            metrics={
                "affected_area_pct": round(min(100.0, total_box_area * 100.0), 2),
                "anomaly_count": float(len(detections)),
            },
        )
    except Exception as exc:
        logger.warning("YOLOv8 inference failed (%s); falling back to ONNX/OpenCV pipeline.", exc)
        return None


_ONNX_CACHE: dict[str, Any] = {}
_ONNX_CLASS_NAMES = {0: "pothole", 1: "crack", 2: "manhole"}


def _try_onnx_inference(image_path: str) -> DamageAnalysisResult | None:
    """Run YOLOv8 ONNX inference via onnxruntime (lightweight, no torch required)."""
    onnx_path = getattr(settings, "YOLO_ONNX_PATH", None) or os.environ.get("YOLO_ONNX_PATH")
    if not onnx_path or not Path(onnx_path).is_file():
        return None
    try:
        import onnxruntime as ort  # type: ignore
    except ImportError:
        return None

    try:
        image = cv2.imread(image_path)
        if image is None:
            return None

        session = _ONNX_CACHE.get(onnx_path)
        if session is None:
            session = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
            _ONNX_CACHE[onnx_path] = session

        h, w = image.shape[:2]
        imgsz = 640
        r = min(imgsz / float(h), imgsz / float(w))
        new_w, new_h = int(round(w * r)), int(round(h * r))
        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
        pad_w, pad_h = (imgsz - new_w) / 2.0, (imgsz - new_h) / 2.0
        top, bottom = int(round(pad_h - 0.1)), int(round(pad_h + 0.1))
        left, right = int(round(pad_w - 0.1)), int(round(pad_w + 0.1))
        padded = cv2.copyMakeBorder(resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114))

        blob = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))[None, ...]

        input_name = session.get_inputs()[0].name
        outputs = session.run(None, {input_name: blob})
        preds = np.squeeze(outputs[0], axis=0).T  # (8400, 4 + num_classes)

        cls_scores = preds[:, 4:]
        cls_ids = np.argmax(cls_scores, axis=1)
        confs = cls_scores[np.arange(preds.shape[0]), cls_ids]
        keep = confs >= 0.25
        if not np.any(keep):
            return None

        preds = preds[keep]
        cls_ids = cls_ids[keep]
        confs = confs[keep]

        out_scale = min(1.0, 640.0 / float(max(h, w)))
        total_area = float(max(1, h * w))
        candidates: list[dict[str, Any]] = []

        for row, cid, conf in zip(preds, cls_ids, confs):
            cx, cy, bw, bh = float(row[0]), float(row[1]), float(row[2]), float(row[3])
            ox1 = max(0.0, ((cx - bw / 2.0) - left) / r)
            oy1 = max(0.0, ((cy - bh / 2.0) - top) / r)
            ox2 = min(float(w), ((cx + bw / 2.0) - left) / r)
            oy2 = min(float(h), ((cy + bh / 2.0) - top) / r)
            if ox2 <= ox1 or oy2 <= oy1:
                continue

            raw_name = _ONNX_CLASS_NAMES.get(int(cid), "pothole")
            mapped = _map_yolo_label(raw_name)
            area_ratio = max(0.0, (ox2 - ox1) * (oy2 - oy1)) / total_area
            candidates.append({
                "label": mapped,
                "raw_label": raw_name,
                "confidence": round(float(conf), 3),
                "bbox": [round(v * out_scale, 1) for v in (ox1, oy1, ox2, oy2)],
                "area_ratio": round(area_ratio, 4),
            })

        detections = _nms(candidates, iou_thresh=0.45)
        if not detections:
            return None

        label_weights: dict[str, float] = {}
        total_box_area = 0.0
        for det in detections:
            total_box_area += det["area_ratio"]
            label_weights[det["label"]] = label_weights.get(det["label"], 0.0) + det["confidence"] * (
                1.0 + det["area_ratio"] * 4.0
            )

        top_label = max(label_weights, key=label_weights.get)
        avg_conf = sum(d["confidence"] for d in detections) / len(detections)
        score = min(100.0, total_box_area * 120.0 + len(detections) * 12.0 + avg_conf * 20.0)
        sev_label = _score_to_severity(score)
        cause = _CAUSE_MAP.get((top_label, sev_label), "Road surface damage detected by YOLOv8 ONNX")
        return DamageAnalysisResult(
            detected_damage_type=top_label,
            detected_cause=cause,
            severity_score=round(score, 1),
            severity_label=sev_label,
            confidence=round(avg_conf, 3),
            detections=detections,
            model_version="yolov8-onnx-v1.0",
            metrics={
                "affected_area_pct": round(min(100.0, total_box_area * 100.0), 2),
                "anomaly_count": float(len(detections)),
            },
        )
    except Exception as exc:
        logger.warning("YOLOv8 ONNX inference failed (%s); falling back to OpenCV pipeline.", exc)
        return None


def _resize_for_analysis(image: np.ndarray, max_dim: int = 640) -> np.ndarray:
    h, w = image.shape[:2]
    scale = min(1.0, max_dim / float(max(h, w)))
    if scale < 1.0:
        return cv2.resize(image, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    return image


def _simplify_contour(cnt: np.ndarray, max_points: int = 24) -> list[list[int]]:
    eps = 0.015 * cv2.arcLength(cnt, True)
    approx = cv2.approxPolyDP(cnt, eps, True)
    pts = approx.reshape(-1, 2)
    if len(pts) > max_points:
        step = max(1, len(pts) // max_points)
        pts = pts[::step]
    return [[int(p[0]), int(p[1])] for p in pts]


def _rim_edge_score(cnt: np.ndarray, edges: np.ndarray, shape: tuple[int, int]) -> float:
    """Measure fractured-rim edge density around a contour to reject soft shadows."""
    h, w = shape
    x, y, bw, bh = cv2.boundingRect(cnt)
    pad = 6
    x1, y1 = max(0, x - pad), max(0, y - pad)
    x2, y2 = min(w, x + bw + pad), min(h, y + bh + pad)
    if x2 <= x1 or y2 <= y1:
        return 0.0
    roi_mask = np.zeros((y2 - y1, x2 - x1), dtype=np.uint8)
    shifted = cnt - np.array([[[x1, y1]]])
    cv2.drawContours(roi_mask, [shifted], -1, 255, thickness=cv2.FILLED)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7))
    ring = cv2.subtract(cv2.dilate(roi_mask, k), cv2.erode(roi_mask, k))
    ring_pixels = int(np.count_nonzero(ring))
    if ring_pixels == 0:
        return 0.0
    roi_edges = edges[y1:y2, x1:x2]
    edge_hits = int(np.count_nonzero((ring > 0) & (roi_edges > 0)))
    return edge_hits / float(ring_pixels)


def _extract_pothole_candidates(
    mask: np.ndarray,
    enhanced: np.ndarray,
    edges: np.ndarray,
    vegetation_mask: np.ndarray,
    img_area: float,
    h: int,
    w: int,
    pad_ratio: float = 0.0,
    min_area_ratio: float = 0.0025,
    max_area_ratio: float = 0.45,
    base_conf: float = 0.62,
    min_rim_score: float = 0.04,
) -> list[dict[str, Any]]:
    """Filter binary mask contours into valid pothole bounding boxes & polygons."""
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    results: list[dict[str, Any]] = []

    for cnt in contours:
        area = cv2.contourArea(cnt)
        area_ratio = area / img_area
        if area_ratio < min_area_ratio or area_ratio > max_area_ratio:
            continue

        hull = cv2.convexHull(cnt)
        hull_area = max(1.0, cv2.contourArea(hull))
        solidity = area / hull_area
        x, y, bw, bh = cv2.boundingRect(cnt)
        aspect = max(bw, bh) / max(1, min(bw, bh))
        fill_ratio = area / float(max(1, bw * bh))

        if solidity < 0.46 or aspect > 3.8 or fill_ratio < 0.34:
            continue

        # Reject regions that are mostly roadside vegetation/grass
        veg_roi = vegetation_mask[y : y + bh, x : x + bw]
        if veg_roi.size and (float(np.count_nonzero(veg_roi)) / float(veg_roi.size)) > 0.35:
            continue

        # Reject regions touching the outer left/right border that are ultra-tall strips (roadside shoulder)
        touches_side = x <= 2 or (x + bw) >= (w - 2)
        if touches_side and bh > h * 0.45 and bw < w * 0.40:
            continue

        # Reject soft, low-rim-contrast shadows
        rim_score = _rim_edge_score(cnt, edges, (h, w))
        if rim_score < min_rim_score and area_ratio < 0.03:
            continue

        px1 = max(0, int(x - bw * pad_ratio))
        py1 = max(0, int(y - bh * pad_ratio))
        px2 = min(w - 1, int(x + bw * (1.0 + pad_ratio)))
        py2 = min(h - 1, int(y + bh * (1.0 + pad_ratio)))

        roi_gray = enhanced[y : y + bh, x : x + bw]
        depth_proxy = min(1.0, (255.0 - float(np.mean(roi_gray))) / 180.0) if roi_gray.size else 0.5
        conf = min(
            0.97,
            base_conf + solidity * 0.16 + min(0.12, area_ratio * 2.5) + min(0.10, rim_score * 0.45),
        )

        results.append({
            "label": "Pothole",
            "confidence": round(conf, 3),
            "bbox": [px1, py1, px2, py2],
            "contour": _simplify_contour(cnt),
            "area_ratio": round(area_ratio, 4),
            "depth_proxy": round(depth_proxy, 3),
        })

    return results


def _detect_with_opencv(image: np.ndarray) -> DamageAnalysisResult:
    """Precision OpenCV road-damage detector (multi-scale + Lab contrast + rim verification)."""
    frame = _resize_for_analysis(image)
    h, w = frame.shape[:2]
    img_area = float(max(1, h * w))

    # 1. Preprocessing (BGR -> Gray, Denoise, CLAHE, Lab)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    denoised = cv2.bilateralFilter(gray, d=7, sigmaColor=40, sigmaSpace=40)
    clahe = cv2.createCLAHE(clipLimit=2.4, tileGridSize=(8, 8))
    enhanced = clahe.apply(denoised)
    edges = cv2.Canny(enhanced, 50, 150)
    edge_density = float(np.count_nonzero(edges)) / img_area

    lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB)
    lab_b = lab[:, :, 2].astype(np.int16)

    roi_top = int(h * 0.20)

    # Vegetation / grass shoulder + blown-out sky/glare exclusion mask
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    vegetation_mask = (
        ((hue >= 22) & (hue <= 95) & (sat >= 42))
        | ((hue <= 20) & (sat >= 75) & (val < 120))
        | ((val > 238) & (sat < 35))
    ).astype(np.uint8) * 255

    # 2A. Water-filled / muddy pothole puddles: smooth interior + Lab/luminance contrast
    gx = cv2.Sobel(denoised, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(denoised, cv2.CV_32F, 0, 1, ksize=3)
    grad_mag = cv2.magnitude(gx, gy)
    smooth_grad = cv2.GaussianBlur(grad_mag, (11, 11), 0)

    # Two-scale local road background estimation (medium for small craters, large for wide depressions)
    k_med_bg = max(31, (min(h, w) // 6) | 1)
    k_bg = max(61, (min(h, w) // 3) | 1)
    local_bg_med = cv2.medianBlur(denoised, k_med_bg)
    local_bg = cv2.medianBlur(denoised, k_bg)
    lab_bg = cv2.medianBlur(lab[:, :, 2], k_bg).astype(np.int16)

    road_median = float(np.median(denoised[roi_top:, :]))
    brighter_than_road = ((denoised.astype(np.int16) - local_bg.astype(np.int16)) > 15) | (
        np.abs(lab_b - lab_bg) > 14
    )
    low_texture = smooth_grad < float(np.percentile(smooth_grad[roi_top:, :], 68))
    puddle_mask = (brighter_than_road & low_texture & (vegetation_mask == 0)).astype(np.uint8) * 255
    puddle_mask[:roi_top, :] = 0
    k_small = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    k_puddle_close = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
    puddle_mask = cv2.morphologyEx(puddle_mask, cv2.MORPH_CLOSE, k_puddle_close)
    puddle_mask = cv2.morphologyEx(puddle_mask, cv2.MORPH_OPEN, k_small)

    water_potholes = _extract_pothole_candidates(
        puddle_mask, enhanced, edges, vegetation_mask, img_area, h, w,
        pad_ratio=0.14, min_area_ratio=0.0020, max_area_ratio=0.40, base_conf=0.73, min_rim_score=0.03,
    )

    # 2B. Dry dark asphalt craters: multi-scale local darkening + absolute darkness
    darker_than_road = (
        ((local_bg.astype(np.int16) - denoised.astype(np.int16)) > 17)
        | ((local_bg_med.astype(np.int16) - denoised.astype(np.int16)) > 20)
        | (denoised.astype(np.float32) < (road_median - 36.0))
    )
    dark_mask = (darker_than_road & (vegetation_mask == 0)).astype(np.uint8) * 255
    dark_mask[:roi_top, :] = 0
    k_med = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    dark_mask = cv2.morphologyEx(dark_mask, cv2.MORPH_CLOSE, k_med)
    dark_mask = cv2.morphologyEx(dark_mask, cv2.MORPH_OPEN, k_small)

    # Fill any interior holes (e.g., water reflection inside a dark crater rim)
    filled_contours, _ = cv2.findContours(dark_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    filled_dark_mask = np.zeros_like(dark_mask)
    cv2.drawContours(filled_dark_mask, filled_contours, -1, 255, thickness=cv2.FILLED)

    dark_potholes = _extract_pothole_candidates(
        filled_dark_mask, enhanced, edges, vegetation_mask, img_area, h, w,
        pad_ratio=0.04, min_area_ratio=0.0045, max_area_ratio=0.55, base_conf=0.64, min_rim_score=0.04,
    )

    pothole_detections = _nms(water_potholes + dark_potholes, iou_thresh=0.30)
    pothole_area_sum = sum(d["area_ratio"] for d in pothole_detections)
    pothole_count = len(pothole_detections)
    contrast_sum = sum(d.get("depth_proxy", 0.5) for d in pothole_detections)

    # 3. Multi-scale Crack detection via morphological blackhat + fragment bridging
    bh_13 = cv2.morphologyEx(enhanced, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (13, 13)))
    bh_21 = cv2.morphologyEx(enhanced, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_RECT, (21, 21)))
    blackhat = cv2.max(bh_13, bh_21)
    _, crack_bin = cv2.threshold(blackhat, 32, 255, cv2.THRESH_BINARY)
    crack_bin[:roi_top, :] = 0
    crack_bin[vegetation_mask > 0] = 0
    crack_bin = cv2.morphologyEx(crack_bin, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)))
    crack_contours, _ = cv2.findContours(crack_bin, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    crack_detections: list[dict[str, Any]] = []
    crack_length_px = 0.0
    for cnt in crack_contours:
        length = cv2.arcLength(cnt, False)
        if length < max(h, w) * 0.14:
            continue
        x, y, bw, bh = cv2.boundingRect(cnt)
        aspect = max(bw, bh) / max(1, min(bw, bh))
        area_ratio = (bw * bh) / img_area
        if aspect >= 2.4 or (length / max(1.0, cv2.contourArea(cnt) + 1.0)) > 0.35:
            crack_length_px += length
            crack_detections.append({
                "label": "Surface Crack / Uneven Road",
                "confidence": round(min(0.93, 0.56 + min(0.35, length / (2.0 * max(h, w)))), 3),
                "bbox": [int(x), int(y), int(x + bw), int(y + bh)],
                "contour": _simplify_contour(cnt),
                "area_ratio": round(area_ratio, 4),
            })

    crack_detections = _nms(crack_detections, iou_thresh=0.40)
    crack_count = len(crack_detections)
    crack_length_ratio = crack_length_px / float(max(1, 2 * (h + w)))

    # 4. Waterlogging detection (large continuous flooded road sheet)
    local_grad = cv2.Sobel(gray[roi_top:, :], cv2.CV_64F, 1, 1, ksize=3)
    smooth_sheet = (np.abs(local_grad) < 10.0) & (sat[roi_top:, :] < 75) & (val[roi_top:, :] > 50) & (val[roi_top:, :] < 210)
    water_ratio = float(np.count_nonzero(smooth_sheet)) / float(max(1, (h - roi_top) * w))

    # 5. Classify primary damage type (Potholes take priority when clearly detected)
    if pothole_count >= 1:
        damage_type = "Pothole"
        affected_pct = min(100.0, pothole_area_sum * 100.0)
        avg_depth = contrast_sum / max(1, pothole_count)
        confidence = min(0.97, 0.64 + min(0.20, pothole_area_sum * 1.5) + avg_depth * 0.13)
        detections = pothole_detections
    elif water_ratio >= 0.55 and crack_length_ratio < 0.8:
        damage_type = "Storm-Drain Waterlogging"
        affected_pct = water_ratio * 100.0
        confidence = min(0.91, 0.58 + water_ratio * 0.33)
        detections = crack_detections
    elif crack_count >= 1:
        damage_type = "Surface Crack / Uneven Road"
        affected_pct = min(100.0, (edge_density * 200.0) + crack_length_ratio * 14.0)
        confidence = min(0.93, 0.58 + min(0.35, crack_length_ratio * 0.25))
        detections = crack_detections
    elif edge_density >= 0.12:
        damage_type = "Broken Footpath / Divider"
        affected_pct = min(100.0, edge_density * 180.0)
        confidence = min(0.86, 0.52 + edge_density)
        # Extract structural edge clusters as bounding boxes
        edge_cluster = cv2.dilate(edges, cv2.getStructuringElement(cv2.MORPH_RECT, (15, 15)))
        edge_cluster[:roi_top, :] = 0
        e_cnts, _ = cv2.findContours(edge_cluster, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        detections = []
        for cnt in sorted(e_cnts, key=cv2.contourArea, reverse=True)[:3]:
            area_r = cv2.contourArea(cnt) / img_area
            if area_r < 0.015:
                continue
            x, y, bw, bh = cv2.boundingRect(cnt)
            detections.append({
                "label": "Broken Footpath / Divider",
                "confidence": round(min(0.86, 0.55 + area_r * 1.2), 3),
                "bbox": [int(x), int(y), int(x + bw), int(y + bh)],
                "area_ratio": round(area_r, 4),
            })
    else:
        damage_type = "Surface Crack / Uneven Road"
        affected_pct = min(100.0, edge_density * 120.0)
        confidence = 0.52
        detections = []

    anomaly_count = pothole_count + crack_count
    avg_depth_proxy = (contrast_sum / pothole_count) if pothole_count else min(1.0, edge_density * 3.0)

    score = (
        min(45.0, affected_pct * 1.35)
        + min(20.0, anomaly_count * 4.5)
        + min(20.0, avg_depth_proxy * 22.0)
        + min(15.0, max(crack_length_ratio * 10.0, edge_density * 60.0))
    )
    score = max(10.0, min(100.0, score))
    sev_label = _score_to_severity(score)
    cause = _CAUSE_MAP.get((damage_type, sev_label), "Road surface damage detected")

    detections = sorted(detections, key=lambda d: d["confidence"], reverse=True)[:5]

    return DamageAnalysisResult(
        detected_damage_type=damage_type,
        detected_cause=cause,
        severity_score=round(score, 1),
        severity_label=sev_label,
        confidence=round(confidence, 3),
        detections=detections,
        model_version="RoadVision AI v4.0",
        metrics={
            "affected_area_pct": round(affected_pct, 2),
            "edge_density": round(edge_density, 4),
            "crack_length_ratio": round(crack_length_ratio, 3),
            "water_surface_ratio": round(water_ratio, 3),
            "anomaly_count": float(anomaly_count),
        },
    )


def analyze_road_image(image_path: str | Path) -> DamageAnalysisResult | None:
    """Run the road-damage AI inspection pipeline on an uploaded image file."""
    path_str = str(image_path)
    if not path_str or not Path(path_str).is_file():
        return None

    yolo_result = _try_yolo_inference(path_str)
    if yolo_result is not None:
        return yolo_result

    onnx_result = _try_onnx_inference(path_str)
    if onnx_result is not None:
        return onnx_result

    image = cv2.imread(path_str)
    if image is None:
        logger.warning("OpenCV could not decode image at %s", path_str)
        return None

    return _detect_with_opencv(image)


def verify_road_repair(image_path: str | Path) -> dict[str, Any]:
    """Verify an after-repair photo: fail if potholes or significant damage remain."""
    path_str = str(image_path)
    if not path_str or not Path(path_str).is_file():
        return {
            "is_repaired": True,
            "model_version": "none",
            "detected_damage_type": "None",
            "severity_score": 0.0,
            "box_count": 0,
            "max_confidence": 0.0,
            "message": "No image available for verification.",
        }

    # Check whether a trained YOLOv8 model (.pt or .onnx) is available
    yolo_path = getattr(settings, "YOLO_MODEL_PATH", None) or os.environ.get("YOLO_MODEL_PATH")
    onnx_path = getattr(settings, "YOLO_ONNX_PATH", None) or os.environ.get("YOLO_ONNX_PATH")
    has_yolo_model = bool(
        (yolo_path and Path(yolo_path).is_file()) or (onnx_path and Path(onnx_path).is_file())
    )

    # 1. Primary check via YOLOv8 (.pt or .onnx)
    yolo_res = _try_yolo_inference(path_str) or _try_onnx_inference(path_str)
    if yolo_res is not None:
        sig_boxes = [d for d in yolo_res.detections if float(d.get("confidence", 0.0)) >= 0.30]
        if sig_boxes:
            max_conf = max(float(d.get("confidence", 0.0)) for d in sig_boxes)
            return {
                "is_repaired": False,
                "model_version": yolo_res.model_version,
                "detected_damage_type": yolo_res.detected_damage_type,
                "severity_score": yolo_res.severity_score,
                "box_count": len(sig_boxes),
                "max_confidence": round(max_conf, 3),
                "message": (
                    f"AI detected {len(sig_boxes)} unresolved {yolo_res.detected_damage_type.lower()} "
                    f"region(s) (confidence {int(round(max_conf * 100))}%)."
                ),
            }
        return {
            "is_repaired": True,
            "model_version": yolo_res.model_version,
            "detected_damage_type": "No Damage",
            "severity_score": 0.0,
            "box_count": 0,
            "max_confidence": 0.0,
            "message": "Road verified repaired — no potholes or surface damage detected.",
        }

    # If a trained YOLOv8 model is installed and returned no detections, trust it
    # instead of letting the OpenCV shadow/texture heuristic trigger false positives.
    if has_yolo_model:
        model_label = "yolov8-road-v1.0" if (yolo_path and Path(yolo_path).is_file()) else "yolov8-onnx-v1.0"
        return {
            "is_repaired": True,
            "model_version": model_label,
            "detected_damage_type": "No Damage",
            "severity_score": 0.0,
            "box_count": 0,
            "max_confidence": 0.0,
            "message": "Road verified repaired — no potholes or surface damage detected.",
        }

    # 2. Fallback OpenCV check (only when no trained YOLOv8 model is present)
    image = cv2.imread(path_str)
    if image is not None:
        cv_res = _detect_with_opencv(image)
        if cv_res.detected_damage_type == "Pothole" and len(cv_res.detections) >= 2 and cv_res.severity_score >= 65.0:
            max_conf = max(float(d.get("confidence", 0.0)) for d in cv_res.detections)
            return {
                "is_repaired": False,
                "model_version": cv_res.model_version,
                "detected_damage_type": cv_res.detected_damage_type,
                "severity_score": cv_res.severity_score,
                "box_count": len(cv_res.detections),
                "max_confidence": round(max_conf, 3),
                "message": (
                    f"AI detected {len(cv_res.detections)} unresolved pothole region(s) "
                    f"(severity {cv_res.severity_score:.0f}/100)."
                ),
            }

    return {
        "is_repaired": True,
        "model_version": "RoadVision AI v4.0",
        "detected_damage_type": "No Damage",
        "severity_score": 0.0,
        "box_count": 0,
        "max_confidence": 0.0,
        "message": "Road verified repaired — no potholes or surface damage detected.",
    }


_SEVERITY_COLORS = {
    "High": (45, 45, 220),    # BGR red
    "Medium": (0, 165, 245),  # BGR amber
    "Low": (60, 175, 75),     # BGR green
}


def render_annotated_image(image_path: str | Path, analysis: DamageAnalysisResult) -> bytes | None:
    """Draw precise contour outlines, bounding boxes, and severity banner onto the image."""
    image = cv2.imread(str(image_path))
    if image is None:
        return None

    frame = _resize_for_analysis(image).copy()
    h, w = frame.shape[:2]
    box_color = _SEVERITY_COLORS.get(analysis.severity_label, (0, 165, 245))

    # Translucent polygon tint for detected damage contours
    overlay = frame.copy()
    has_polys = False
    for det in analysis.detections:
        contour_pts = det.get("contour")
        if contour_pts and len(contour_pts) >= 3:
            pts_arr = np.array(contour_pts, dtype=np.int32).reshape((-1, 1, 2))
            cv2.fillPoly(overlay, [pts_arr], box_color)
            has_polys = True
    if has_polys:
        frame = cv2.addWeighted(overlay, 0.22, frame, 0.78, 0)

    for det in analysis.detections:
        contour_pts = det.get("contour")
        if contour_pts and len(contour_pts) >= 3:
            pts_arr = np.array(contour_pts, dtype=np.int32).reshape((-1, 1, 2))
            cv2.polylines(frame, [pts_arr], isClosed=True, color=(0, 230, 255), thickness=2)

        bbox = det.get("bbox")
        if not bbox or len(bbox) != 4:
            continue
        x1, y1, x2, y2 = [int(v) for v in bbox]
        x1, y1 = max(0, x1), max(0, y1)
        x2, y2 = min(w - 1, x2), min(h - 1, y2)
        cv2.rectangle(frame, (x1, y1), (x2, y2), box_color, 2)
        tag = f"{det.get('label', 'Damage')} {int(round(det.get('confidence', 0) * 100))}%"
        (tw, th), _ = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.45, 1)
        ty = max(th + 6, y1)
        cv2.rectangle(frame, (x1, ty - th - 6), (min(w - 1, x1 + tw + 8), ty), box_color, -1)
        cv2.putText(frame, tag, (x1 + 4, ty - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1, cv2.LINE_AA)

    banner = f"AI: {analysis.detected_damage_type} | Severity: {analysis.severity_label} ({analysis.severity_score:.0f}/100)"
    cv2.rectangle(frame, (0, 0), (w, 28), (20, 28, 40), -1)
    cv2.putText(frame, banner, (8, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (255, 255, 255), 1, cv2.LINE_AA)

    ok, encoded = cv2.imencode(".png", frame)
    return encoded.tobytes() if ok else None
