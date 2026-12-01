"""Train YOLOv8 on the Kaggle Road Damage Dataset (potholes, cracks, manholes).

Usage:
    python train_yolo.py
"""
import os
import random
import shutil
from pathlib import Path

import kagglehub
import torch
from ultralytics import YOLO

BASE_DIR = Path(__file__).resolve().parent
WORK_DIR = BASE_DIR / "yolo_dataset"
MODEL_OUT = BASE_DIR / "models" / "road_damage_yolov8.pt"


def prepare_dataset(seed: int = 42, val_ratio: float = 0.15) -> Path:
    dataset_root = Path(
        kagglehub.dataset_download("lorenzoarcioni/road-damage-dataset-potholes-cracks-and-manholes")
    )
    data_dir = dataset_root / "data"
    images_dir = data_dir / "images"
    labels_dir = data_dir / "labels-YOLO"

    if not images_dir.is_dir() or not labels_dir.is_dir():
        raise FileNotFoundError(f"Expected images/ and labels-YOLO/ under {data_dir}")

    yaml_path = WORK_DIR / "data.yaml"
    if yaml_path.is_file():
        return yaml_path

    image_files = sorted(
        p for p in images_dir.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
    )
    rng = random.Random(seed)
    rng.shuffle(image_files)
    val_count = max(1, int(len(image_files) * val_ratio))
    splits = {
        "val": image_files[:val_count],
        "train": image_files[val_count:],
    }

    for split_name, files in splits.items():
        img_out = WORK_DIR / "images" / split_name
        lbl_out = WORK_DIR / "labels" / split_name
        img_out.mkdir(parents=True, exist_ok=True)
        lbl_out.mkdir(parents=True, exist_ok=True)
        for img_path in files:
            shutil.copy2(img_path, img_out / img_path.name)
            lbl_src = labels_dir / f"{img_path.stem}.txt"
            if lbl_src.is_file():
                shutil.copy2(lbl_src, lbl_out / lbl_src.name)

    yaml_path.write_text(
        "\n".join([
            f"path: {WORK_DIR.as_posix()}",
            "train: images/train",
            "val: images/val",
            "names:",
            "  0: pothole",
            "  1: crack",
            "  2: manhole",
        ]),
        encoding="utf-8",
    )
    return yaml_path


def main():
    yaml_path = prepare_dataset()
    device = 0 if torch.cuda.is_available() else "cpu"
    print(f"Training YOLOv8 on device={device} using {yaml_path}...")

    model = YOLO("yolov8s.pt")
    results = model.train(
        data=str(yaml_path),
        epochs=50,
        imgsz=640,
        batch=16 if device == 0 else 8,
        device=device,
        project=str(BASE_DIR / "runs"),
        name="road_damage_v1",
        exist_ok=True,
    )

    best_pt = Path(results.save_dir) / "weights" / "best.pt"
    if best_pt.is_file():
        MODEL_OUT.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(best_pt, MODEL_OUT)
        print(f"Saved trained weights to {MODEL_OUT}")
    else:
        print("Training finished, but best.pt was not found.")


if __name__ == "__main__":
    main()
