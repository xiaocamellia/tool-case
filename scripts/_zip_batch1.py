# -*- coding: utf-8 -*-
"""打包第一批交付物（ASCII 压缩包名，内部保留中文文件名）。"""
import os, zipfile

targets = [
    'reports/T1/UI评审落实-第一批P0-2026-12-03.md',
    'reports/T1/已落实14条-证据索引.md',
]
for d in ('artifacts/ui_shots17/shots', 'artifacts/ui_verify2', 'artifacts/ui_verify', 'artifacts/ui_color_compare'):
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(('.png', '.md')):
                targets.append(os.path.join(d, f).replace('\\', '/'))

out = 'artifacts/ui_review_batch1_20261203.zip'
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for t in targets:
        z.write(t, t)
with zipfile.ZipFile(out) as z:
    print('entries =', len(z.namelist()))
    print('size =', os.path.getsize(out))
print('ok')
