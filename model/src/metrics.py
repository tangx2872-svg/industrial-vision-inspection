"""图像级排序指标。相同分数整组处理，AP 不做插值。"""
from itertools import groupby
from math import isfinite


def metrics(labels, scores):
    pairs = sorted(zip(scores, labels, strict=True), reverse=True)
    if any(y not in (0,1) or not isfinite(s) for s,y in pairs):
        raise ValueError("需要二元标签和有限分数")
    pos = sum(y for _,y in pairs)
    neg = len(pairs)-pos
    if not pos or not neg:
        raise ValueError("AUROC 需要两种标签")
    tp = fp = auc = ap = 0
    for _, group in groupby(pairs, key=lambda p:p[0]):
        ys = [y for _,y in group]
        p = sum(ys)
        n = len(ys)-p
        auc += (tp+p/2)*n
        tp += p
        fp += n
        ap += p*tp/(tp+fp)
    return {"AUROC": auc/(pos*neg), "AP": ap/pos}


def compare(rows):
    return {m: metrics([int(r["label"]) for r in rows], [float(r[m]) for r in rows])
            for m in ("F0","ICLRA")}
