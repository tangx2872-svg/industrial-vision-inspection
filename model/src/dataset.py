import csv
import hashlib
from PIL import Image
import numpy as np
from .config import ROOT
from .preprocessing import prep_image, AUG_LIST
from .feature_extractor import forward_frozen_batch


def splits():
    parts = {k: [] for k in ("train", "val", "test")}
    seen, objects = set(), {}
    with (ROOT/"manifest.csv").open(encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            k, obj, label = row["split"], row["object"], int(row["label"])
            if label not in (0, 1) or (k != "test" and label):
                raise ValueError("训练和验证仅允许正常图像")
            digest = hashlib.sha256((ROOT/row["file"]).read_bytes()).digest()
            if digest in seen or objects.setdefault(obj,k) != k:
                raise ValueError("图像重复或工件跨集合")
            seen.add(digest)
            parts[k].append(row)
    if not all(parts.values()):
        raise ValueError("存在空划分")
    return parts


def extract(model, path, device, augment=False):
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        batch = [prep_image(rgb)]
        if augment:
            batch.extend(prep_image(rgb, f, v) for f,v in AUG_LIST)
    return forward_frozen_batch(model, np.stack(batch), device, chunk=4)
