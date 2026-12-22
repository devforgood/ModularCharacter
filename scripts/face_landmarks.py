"""Find a face in each head render with MediaPipe Face Landmarker and draw region masks.

Runs in a Python environment that has mediapipe, numpy, opencv and Pillow (not
this repository's): `python face_landmarks.py --job job.json --result result.json`.
The job names the views, the model file and where to write. For every view in
which a face is found, one mask per region is written: white inside the region.
Left and right are the character's own, as MediaPipe names them. Nothing here
decides what a mesh face is; the masks are evidence that is projected onto the
mesh and fused with other views afterwards.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def indices(connections) -> list[int]:
    found = []
    for connection in connections:
        for index in (connection.start, connection.end):
            if index not in found:
                found.append(index)
    return found


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--job", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    args = parser.parse_args()
    job = json.loads(args.job.read_text(encoding="utf-8"))

    import cv2
    import mediapipe
    import numpy
    from mediapipe.tasks.python import BaseOptions, vision
    from PIL import Image

    model = Path(job["model"])
    started = time.perf_counter()
    links = vision.FaceLandmarksConnections
    parts = {
        "face_oval": indices(links.FACE_LANDMARKS_FACE_OVAL),
        "eyebrow_left": indices(links.FACE_LANDMARKS_LEFT_EYEBROW),
        "eyebrow_right": indices(links.FACE_LANDMARKS_RIGHT_EYEBROW),
        "eye_left": indices(links.FACE_LANDMARKS_LEFT_EYE),
        "eye_right": indices(links.FACE_LANDMARKS_RIGHT_EYE),
        "iris_left": indices(links.FACE_LANDMARKS_LEFT_IRIS),
        "iris_right": indices(links.FACE_LANDMARKS_RIGHT_IRIS),
        "lips": indices(links.FACE_LANDMARKS_LIPS),
    }
    options = vision.FaceLandmarkerOptions(
        base_options=BaseOptions(model_asset_path=str(model)),
        running_mode=vision.RunningMode.IMAGE, num_faces=1,
        min_face_detection_confidence=job["min_detection_confidence"],
        min_face_presence_confidence=job["min_presence_confidence"])
    view_dir, out_dir, size = Path(job["view_dir"]), Path(job["output_dir"]), job["size"]
    out_dir.mkdir(parents=True, exist_ok=True)
    views = []
    with vision.FaceLandmarker.create_from_options(options) as landmarker:
        for view in job["views"]:
            picture = numpy.array(Image.open(view_dir / f"{view}_color.png").convert("RGB"))
            found = landmarker.detect(mediapipe.Image(image_format=mediapipe.ImageFormat.SRGB,
                                                      data=numpy.ascontiguousarray(picture)))
            entry = {"view": view, "detected": bool(found.face_landmarks), "masks": [],
                     "landmark_count": 0, "face_box": None, "points": None}
            if found.face_landmarks:
                points = numpy.array([[mark.x * size, mark.y * size]
                                      for mark in found.face_landmarks[0]], dtype=numpy.float64)
                entry["landmark_count"] = len(points)
                entry["points"] = numpy.round(points, 2).tolist()
                low, high = points.min(axis=0), points.max(axis=0)
                entry["face_box"] = [round(float(value), 1) for value in (*low, *high)]
                drawn = {}
                for name, chosen in parts.items():
                    hull = cv2.convexHull(points[chosen].astype(numpy.float32))
                    mask = numpy.zeros((size, size), dtype=numpy.uint8)
                    cv2.fillConvexPoly(mask, hull.astype(numpy.int32), 255)
                    drawn[name] = mask > 0
                # The skin is the face's outline less every part inside it.
                skin = drawn.pop("face_oval")
                for mask in drawn.values():
                    skin &= ~mask
                drawn["face_skin"] = skin
                # An iris lies inside its eye: the eye keeps only the white around it.
                for side in ("left", "right"):
                    drawn[f"eye_{side}"] &= ~drawn[f"iris_{side}"]
                for name, mask in sorted(drawn.items()):
                    file = f"{view}_{name}.png"
                    Image.fromarray((mask * 255).astype(numpy.uint8), mode="L").save(
                        out_dir / file)
                    entry["masks"].append({"file": file, "region": name,
                                           "pixel_count": int(mask.sum())})
            views.append(entry)
    args.result.write_text(json.dumps({
        "adapter": "mediapipe_face_landmarker",
        "model": {"file_name": model.name, "sha256": sha256_file(model),
                  "size_bytes": model.stat().st_size},
        "versions": {"python": sys.version.split()[0], "mediapipe": mediapipe.__version__,
                     "opencv": cv2.__version__, "numpy": numpy.__version__},
        "thresholds": {"min_detection_confidence": job["min_detection_confidence"],
                       "min_presence_confidence": job["min_presence_confidence"]},
        "seconds": round(time.perf_counter() - started, 2),
        "views": views,
    }), encoding="utf-8")


if __name__ == "__main__":
    main()
