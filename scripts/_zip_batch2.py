# -*- coding: utf-8 -*-
import os, zipfile
targets = [
    'reports/T1/UI评审落实-第一批P0-2026-12-03.md',
    'reports/T1/已落实14条-证据索引.md',
    'reports/T1/已落实21条-证据索引.md',
    'reports/T1/回退说明-第一批.md',
]
for d in ('artifacts/ui_shots20/shots', 'artifacts/ui_verify2', 'artifacts/ui_verify', 'artifacts/ui_color_compare'):
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.lower().endswith(('.png', '.md')):
                targets.append(os.path.join(d, f).replace('\\', '/'))
out = 'artifacts/ui_review_batch2_20261203.zip'
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for t in targets:
        if os.path.exists(t):
            z.write(t, t)
with zipfile.ZipFile(out) as z:
    print('entries =', len(z.namelist()))
print('size =', os.path.getsize(out))
