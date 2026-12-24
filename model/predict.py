"""同一组原始参考特征分别用于基线与适配后的记忆库。"""
import argparse
from pathlib import Path
import numpy as np
import torch
from PIL import Image
from src.config import ROOT, backbone
from src.dataset import extract, splits
from src.anomaly_scoring import anomaly_map
from src.metrics import compare


class Detector:
    def __init__(self, model, device, folder):
        self.model, self.device = model, device
        self.w = torch.from_numpy(np.load(folder/"adapter.npy", allow_pickle=False)).to(device)
        reference = np.load(folder/"reference.npy", allow_pickle=False)
        if self.w.shape != (768,768) or reference.shape[1:] != (1024,768):
            raise ValueError("适配器或参考特征形状不匹配")
        self.banks = self.transform(reference)

    @torch.inference_mode()
    def transform(self, features):
        x = torch.from_numpy(features.reshape(-1,768)).to(self.device)
        return {name: torch.nn.functional.normalize(z, dim=1).cpu().numpy()
                for name,z in (("F0",x),("ICLRA",x+x@self.w.T))}

    def predict(self, path):
        query = self.transform(extract(self.model, path, self.device))
        return {name: anomaly_map(self.banks[name], z, self.device).reshape(32,32)
                for name,z in query.items()}


def save_maps(maps, out, name):
    out.mkdir(parents=True, exist_ok=True)
    np.savez(out/(name+".npz"), **maps)
    for method, grid in maps.items():
        # 两种方法使用同一显示范围，定量分析读取原始数组。
        gray = (grid.clip(0,1)*255).astype("uint8")
        Image.fromarray(gray).resize((448,448),Image.Resampling.BILINEAR).save(out/f"{name}_{method}.png")


def test_set(detector, out):
    import csv, json
    rows = []
    for r in splits()["test"]:
        path = ROOT/r["file"]
        maps = detector.predict(path)
        save_maps(maps,out/"maps",path.stem)
        rows.append(dict(file=r["file"],label=r["label"],**{m:float(g.max()) for m,g in maps.items()}))
    with (out/"scores.csv").open("w",newline="",encoding="utf8") as f:
        w = csv.DictWriter(f,fieldnames=rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    result = compare(rows)
    (out/"metrics.json").write_text(json.dumps(result,indent=2),encoding="utf8")
    print(result)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--image",type=Path,help="省略时评估示例测试集")
    p.add_argument("--model",type=Path,default=ROOT/"demo")
    p.add_argument("--out",type=Path,default=ROOT/"predictions")
    p.add_argument("--device",default="cuda" if torch.cuda.is_available() else "cpu")
    a = p.parse_args()
    detector = Detector(backbone(a.device),a.device,a.model)
    if a.image:
        maps = detector.predict(a.image)
        save_maps(maps,a.out,a.image.stem)
        print({m:float(g.max()) for m,g in maps.items()})
    else:
        test_set(detector,a.out)
