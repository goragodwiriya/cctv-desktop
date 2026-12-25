"""ชื่อคลาส COCO และคำแปล — แยกจาก detector.py เพื่อให้หน้าต่างหลักเปิดเร็ว (ไม่ต้องโหลด numpy/onnxruntime)"""
from __future__ import annotations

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
