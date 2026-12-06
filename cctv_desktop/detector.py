"""ตรวจจับวัตถุด้วย YOLOX (ONNX, Apache-2.0) บน ONNX Runtime

รับ av.VideoFrame แล้วให้ swscale ของ FFmpeg ย่อภาพ (เร็วกว่า numpy/PIL) → เติมขอบ 114 → BGR float32 ตามที่ YOLOX ต้องการ
คืนกล่องแบบพิกัด 0–1 ของภาพเดิม
"""
from __future__ import annotations

import threading

import numpy as np
import onnxruntime as ort

COCO = ['person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat', 'traffic light',
        'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog', 'horse', 'sheep', 'cow',
        'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella', 'handbag', 'tie', 'suitcase', 'frisbee',
        'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat', 'baseball glove', 'skateboard', 'surfboard',
        'tennis racket', 'bottle', 'wine glass', 'cup', 'fork', 'knife', 'spoon', 'bowl', 'banana', 'apple',
        'sandwich', 'orange', 'broccoli', 'carrot', 'hot dog', 'pizza', 'donut', 'cake', 'chair', 'couch',
        'potted plant', 'bed', 'dining table', 'toilet', 'tv', 'laptop', 'mouse', 'remote', 'keyboard', 'cell phone',
        'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book', 'clock', 'vase', 'scissors', 'teddy bear',
        'hair drier', 'toothbrush']

LABEL_TH = {'person': 'คน', 'car': 'รถยนต์', 'motorcycle': 'มอเตอร์ไซค์', 'bicycle': 'จักรยาน', 'truck': 'รถบรรทุก',
            'bus': 'รถบัส', 'dog': 'สุนัข', 'cat': 'แมว', 'bird': 'นก', 'motion': 'ความเคลื่อนไหว'}


def label_th(name: str) -> str:
    return LABEL_TH.get(name, name)


def nms(boxes: np.ndarray, scores: np.ndarray, thr: float = 0.45) -> list[int]:
    x1, y1, x2, y2 = boxes.T
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size:
        i = order[0]
        keep.append(int(i))
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = np.maximum(0, xx2 - xx1) * np.maximum(0, yy2 - yy1)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= thr]
    return keep


class Detector:
    def __init__(self, model_path: str, threads: int = 6, classes: list[str] | None = None, score: float = 0.5):
        so = ort.SessionOptions()
        so.intra_op_num_threads = max(1, int(threads))
        so.inter_op_num_threads = 1
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        # ไม่ให้ thread วนรอ (spin) หลังตรวจแต่ละภาพ: ค่าเริ่มต้นของ ORT เผา CPU ทุกคอร์ทั้งที่ไม่มีงาน
        so.add_session_config_entry('session.intra_op.allow_spinning', '0')
        so.add_session_config_entry('session.inter_op.allow_spinning', '0')
        self.sess = ort.InferenceSession(model_path, so, providers=['CPUExecutionProvider'])
        self.input = self.sess.get_inputs()[0].name
        self.size = int(self.sess.get_inputs()[0].shape[2])
        self.score = float(score)
        names = classes or ['person']
        self.class_ids = np.array([COCO.index(c) for c in names if c in COCO], dtype=np.int64)
        self.lock = threading.Lock()
        grids, strides = [], []
        for st in (8, 16, 32):
            n = self.size // st
            xv, yv = np.meshgrid(np.arange(n), np.arange(n))
            g = np.stack((xv, yv), 2).reshape(-1, 2)
            grids.append(g)
            strides.append(np.full((g.shape[0], 1), st))
        self.grid = np.concatenate(grids).astype(np.float32)
        self.stride = np.concatenate(strides).astype(np.float32)
        self.buf = np.full((self.size, self.size, 3), 114, np.uint8)

    def detect(self, frame) -> list[dict]:
        """frame = av.VideoFrame · คืน [{label, score, box:[x1,y1,x2,y2] (0–1)}]"""
        w, h = frame.width, frame.height
        r = min(self.size / w, self.size / h)
        nw, nh = max(2, int(w * r) // 2 * 2), max(2, int(h * r) // 2 * 2)
        img = frame.reformat(width=nw, height=nh, format='bgr24').to_ndarray()
        with self.lock:
            buf = self.buf
            buf[:] = 114
            buf[:nh, :nw] = img
            x = np.ascontiguousarray(buf.transpose(2, 0, 1)[None], dtype=np.float32)
            out = self.sess.run(None, {self.input: x})[0][0]
        cls_scores = out[:, 5:][:, self.class_ids] * out[:, 4:5]
        best = cls_scores.argmax(1)
        scores = cls_scores[np.arange(len(best)), best]
        m = scores >= self.score
        if not m.any():
            return []
        o = out[m]
        xy = (o[:, :2] + self.grid[m]) * self.stride[m]
        wh = np.exp(o[:, 2:4]) * self.stride[m]
        boxes = np.concatenate([xy - wh / 2, xy + wh / 2], 1) / r
        scores = scores[m]
        labels = self.class_ids[best[m]]
        res = []
        for cid in np.unique(labels):
            idx = np.where(labels == cid)[0]
            for k in nms(boxes[idx], scores[idx]):
                b = boxes[idx[k]]
                res.append({'label': COCO[int(cid)], 'score': round(float(scores[idx[k]]), 3),
                            'box': [round(float(np.clip(b[0] / w, 0, 1)), 4), round(float(np.clip(b[1] / h, 0, 1)), 4),
                                    round(float(np.clip(b[2] / w, 0, 1)), 4), round(float(np.clip(b[3] / h, 0, 1)), 4)]})
        res.sort(key=lambda d: -d['score'])
        return res
