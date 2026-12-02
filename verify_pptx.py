# -*- coding: utf-8 -*-
from pptx import Presentation
from pptx.util import Emu

PATH = r"C:\xiaoye\5.research_data\13.code_git\work_tool\tool\tool\便携化工具箱技术汇报.pptx"
p = Presentation(PATH)
W, H = p.slide_width, p.slide_height
print("slides:", len(p.slides._sldIdLst))
print("size(in):", round(W / 914400, 3), round(H / 914400, 3))

problems = []
for i, s in enumerate(p.slides, 1):
    for sh in s.shapes:
        if sh.left is None:
            continue
        if sh.left < -Emu(1000) or sh.top < -Emu(1000) or \
           sh.left + sh.width > W + Emu(1000) or sh.top + sh.height > H + Emu(1000):
            problems.append((i, sh.shape_type, sh.name,
                             round(sh.left / 914400, 2), round(sh.top / 914400, 2),
                             round(sh.width / 914400, 2), round(sh.height / 914400, 2)))
print("out-of-bounds shapes:", len(problems))
for x in problems[:10]:
    print(" ", x)

charts = []
for i, s in enumerate(p.slides, 1):
    for sh in s.shapes:
        if sh.has_chart:
            charts.append((i, list(sh.chart.plots[0].categories),
                           list(sh.chart.series[0].values)))
print("charts:", charts)

titles = []
for i, s in enumerate(p.slides, 1):
    cand = [sh.text_frame.text.strip() for sh in s.shapes
            if sh.has_text_frame and sh.text_frame.text.strip()]
    titles.append((i, cand[1] if len(cand) > 1 else cand[0]))
for i, t in titles:
    print(f"{i:02d}  {t}")
