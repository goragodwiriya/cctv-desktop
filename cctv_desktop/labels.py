"""ชื่อคลาส COCO และคำแปล — แยกจาก detector.py เพื่อให้หน้าต่างหลักเปิดเร็ว (ไม่ต้องโหลด numpy/onnxruntime)"""
from __future__ import annotations

from .i18n import N_, tr

COCO = ['person', 'bicycle', 'car', 'motorcycle', 'airplane', 'bus', 'train', 'truck', 'boat', 'traffic light',
        'fire hydrant', 'stop sign', 'parking meter', 'bench', 'bird', 'cat', 'dog', 'horse', 'sheep', 'cow',
        'elephant', 'bear', 'zebra', 'giraffe', 'backpack', 'umbrella', 'handbag', 'tie', 'suitcase', 'frisbee',
        'skis', 'snowboard', 'sports ball', 'kite', 'baseball bat', 'baseball glove', 'skateboard', 'surfboard',
        'tennis racket', 'bottle', 'wine glass', 'cup', 'fork', 'knife', 'spoon', 'bowl', 'banana', 'apple',
        'sandwich', 'orange', 'broccoli', 'carrot', 'hot dog', 'pizza', 'donut', 'cake', 'chair', 'couch',
        'potted plant', 'bed', 'dining table', 'toilet', 'tv', 'laptop', 'mouse', 'remote', 'keyboard', 'cell phone',
        'microwave', 'oven', 'toaster', 'sink', 'refrigerator', 'book', 'clock', 'vase', 'scissors', 'teddy bear',
        'hair drier', 'toothbrush']

LABEL_TH = {'person': N_('คน'), 'car': N_('รถยนต์'), 'motorcycle': N_('มอเตอร์ไซค์'), 'bicycle': N_('จักรยาน'),
            'truck': N_('รถบรรทุก'),
            'bus': N_('รถบัส'), 'dog': N_('สุนัข'), 'cat': N_('แมว'), 'bird': N_('นก'), 'motion': N_('ความเคลื่อนไหว')}


def kind_label(name: str) -> str:
    """ชื่อที่แสดงของประเภทเหตุการณ์ ตามภาษาของโปรแกรม"""
    return tr(LABEL_TH.get(name, name))
