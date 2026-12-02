# -*- coding: utf-8 -*-
"""生成《便携化工具箱技术汇报》学术风格 PPTX。"""
from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.chart import XL_CHART_TYPE
from pptx.chart.data import CategoryChartData
from pptx.oxml.ns import qn
from pptx.oxml.xmlchemy import OxmlElement

# ---------- 设计令牌 ----------
NAVY      = RGBColor(0x1F, 0x38, 0x64)
NAVY_DK   = RGBColor(0x16, 0x2A, 0x4A)
BLUE      = RGBColor(0x2F, 0x5F, 0x8C)
BLUE_LT   = RGBColor(0xC9, 0xD6, 0xE5)
GOLD      = RGBColor(0xB8, 0x8A, 0x3B)
TEXT      = RGBColor(0x2B, 0x2F, 0x36)
GRAY      = RGBColor(0x6B, 0x74, 0x80)
BG_LIGHT  = RGBColor(0xF3, 0xF5, 0xF8)
BG_CARD   = RGBColor(0xF7, 0xF9, 0xFC)
WHITE     = RGBColor(0xFF, 0xFF, 0xFF)
LINE      = RGBColor(0xD5, 0xDC, 0xE5)

LATIN = "Times New Roman"
EA = "宋体"
EA_HEAD = "微软雅黑"

SW, SH = 13.333, 7.5
M = 0.75
CW = SW - 2 * M

prs = Presentation()
prs.slide_width = Inches(SW)
prs.slide_height = Inches(SH)
BLANK = prs.slide_layouts[6]


# ---------- 基础工具 ----------
def set_run_font(run, size=12, bold=False, color=TEXT, latin=LATIN, ea=EA, italic=False):
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    run.font.name = latin
    rPr = run._r.get_or_add_rPr()
    ea_el = rPr.find(qn('a:ea'))
    if ea_el is None:
        ea_el = OxmlElement('a:ea')
        rPr.append(ea_el)
    ea_el.set('typeface', ea)
    cs_el = rPr.find(qn('a:cs'))
    if cs_el is None:
        cs_el = OxmlElement('a:cs')
        rPr.append(cs_el)
    cs_el.set('typeface', latin)


def textbox(slide, x, y, w, h, text, size=12, bold=False, color=TEXT,
            align=PP_ALIGN.LEFT, valign=MSO_ANCHOR.TOP, latin=LATIN, ea=EA,
            line_spacing=1.18, space_after=0, margin=0):
    shp = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = shp.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(margin)
    tf.margin_top = tf.margin_bottom = 0
    tf.vertical_anchor = valign
    lines = text.split("\n")
    for i, line in enumerate(lines):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = line_spacing
        p.space_after = Pt(space_after)
        r = p.add_run()
        r.text = line
        set_run_font(r, size, bold, color, latin, ea)
    return shp


def bullets(slide, x, y, w, h, items, size=11, color=TEXT, gap=5,
            bullet="• ", sub_color=None):
    shp = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = shp.text_frame
    tf.clear()
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = 0
    tf.margin_top = tf.margin_bottom = 0
    for i, item in enumerate(items):
        if isinstance(item, tuple):
            txt, lvl = item
        else:
            txt, lvl = item, 0
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.line_spacing = 1.13
        p.space_after = Pt(gap)
        r = p.add_run()
        r.text = ("      " if lvl else "") + bullet + txt
        set_run_font(r, size if lvl == 0 else size - 0.5,
                     False, sub_color or color if lvl else color)
    return shp


def rect(slide, x, y, w, h, fill=None, line=None, lw=0.75, shape=MSO_SHAPE.RECTANGLE):
    shp = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if fill is None:
        shp.fill.background()
    else:
        shp.fill.solid()
        shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(lw)
    shp.shadow.inherit = False
    return shp


def line_h(slide, x, y, w, color=LINE, h=0.012):
    return rect(slide, x, y, w, h, fill=color)


def card(slide, x, y, w, h, title, items, title_size=13, body_size=10.5,
         accent=BLUE, fill=BG_CARD, gap=4):
    rect(slide, x, y, w, h, fill=fill, line=LINE, lw=0.6)
    rect(slide, x, y, 0.055, h, fill=accent)
    textbox(slide, x + 0.22, y + 0.16, w - 0.4, 0.34, title,
            title_size, True, NAVY, ea=EA_HEAD)
    line_h(slide, x + 0.22, y + 0.55, w - 0.44, LINE)
    bullets(slide, x + 0.22, y + 0.68, w - 0.44, h - 0.8, items,
            body_size, TEXT, gap=gap)


def set_cell_border(cell, edge='bottom', color='D5DCE5', width=6350):
    tcPr = cell._tc.get_or_add_tcPr()
    tag = 'a:ln' + edge.capitalize()
    for el in list(tcPr):
        if el.tag == qn(tag):
            tcPr.remove(el)
    ln = OxmlElement(tag)
    ln.set('w', str(width))
    sf = OxmlElement('a:solidFill')
    c = OxmlElement('a:srgbClr')
    c.set('val', color)
    sf.append(c)
    ln.append(sf)
    tcPr.append(ln)


def table(slide, x, y, w, h, headers, rows, widths=None,
          head_size=10.5, body_size=10, row_h=None, aligns=None):
    nrows, ncols = len(rows) + 1, len(headers)
    gf = slide.shapes.add_table(nrows, ncols, Inches(x), Inches(y), Inches(w), Inches(h))
    tbl = gf.table
    if widths:
        for i, cw in enumerate(widths):
            tbl.columns[i].width = Inches(cw)
    if row_h:
        for i, rh in enumerate(row_h):
            tbl.rows[i].height = Inches(rh)
    for j, txt in enumerate(headers):
        c = tbl.cell(0, j)
        c.fill.solid()
        c.fill.fore_color.rgb = NAVY
        c.margin_left = c.margin_right = Inches(0.08)
        c.margin_top = c.margin_bottom = Inches(0.03)
        c.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf = c.text_frame
        tf.word_wrap = True
        p = tf.paragraphs[0]
        p.alignment = (aligns[j] if aligns else PP_ALIGN.LEFT)
        r = p.add_run(); r.text = txt
        set_run_font(r, head_size, True, WHITE, EA_HEAD, EA_HEAD)
    for i, row in enumerate(rows):
        for j, txt in enumerate(row):
            c = tbl.cell(i + 1, j)
            c.fill.solid()
            c.fill.fore_color.rgb = WHITE if i % 2 == 0 else BG_LIGHT
            c.margin_left = c.margin_right = Inches(0.08)
            c.margin_top = c.margin_bottom = Inches(0.02)
            c.vertical_anchor = MSO_ANCHOR.MIDDLE
            set_cell_border(c, 'bottom')
            tf = c.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = (aligns[j] if aligns else PP_ALIGN.LEFT)
            p.line_spacing = 1.05
            r = p.add_run(); r.text = str(txt)
            set_run_font(r, body_size, j == 0, NAVY if j == 0 else TEXT)
    return tbl


PAGE = {'n': 0}


def header(slide, section, title, page=True):
    PAGE['n'] += 1
    rect(slide, 0, 0, SW, 0.11, fill=NAVY)
    textbox(slide, M, 0.34, 9, 0.26, section, 10, True, BLUE, ea=EA_HEAD)
    textbox(slide, M, 0.63, CW, 0.56, title, 26, True, NAVY, ea=EA_HEAD)
    rect(slide, M, 1.29, 1.25, 0.035, fill=GOLD)
    line_h(slide, M + 1.25, 1.30, CW - 1.25, LINE, 0.012)
    if page:
        line_h(slide, M, 7.02, CW, LINE, 0.012)
        textbox(slide, M, 7.08, 8, 0.24, "便携化工具箱 V2.0.0  ·  技术汇报", 8.5, False, GRAY)
        textbox(slide, SW - M - 1.2, 7.08, 1.2, 0.24, f"{PAGE['n']:02d}",
                9, True, NAVY, align=PP_ALIGN.RIGHT, latin=LATIN)


def new_slide():
    return prs.slides.add_slide(BLANK)


def section_slide(num, title, subtitle):
    s = new_slide()
    PAGE['n'] += 1
    rect(s, 0, 0, SW, SH, fill=NAVY)
    rect(s, 0, 0, 0.16, SH, fill=GOLD)
    textbox(s, 1.15, 1.35, 3, 1.5, num, 62, True, GOLD, latin=LATIN)
    line_h(s, 1.2, 3.18, 2.0, GOLD, 0.035)
    textbox(s, 1.18, 3.5, 10.5, 0.9, title, 34, True, WHITE, ea=EA_HEAD)
    textbox(s, 1.2, 4.6, 10.5, 0.4, subtitle, 15, False, BLUE_LT)
    textbox(s, 1.2, 6.75, 8, 0.3, "PORTABLE RADAR TOOLBOX  ·  V2.0.0", 9.5, False, BLUE_LT, latin=LATIN)
    textbox(s, SW - 2.4, 6.75, 1.2, 0.3, f"{PAGE['n']:02d}", 10, True, WHITE,
            align=PP_ALIGN.RIGHT, latin=LATIN)
    return s


# =========================================================
# 01 封面
# =========================================================
s = new_slide()
PAGE['n'] += 1
rect(s, 0, 0, SW, SH, fill=WHITE)
rect(s, 0, 0, 0.3, SH, fill=NAVY)
rect(s, 0.3, 0, 0.045, SH, fill=GOLD)

# 雷达意象
for d, c, wd in [(3.6, BLUE_LT, 1.0), (2.7, BLUE_LT, 0.8), (1.8, BLUE_LT, 0.7), (0.9, LINE, 0.6)]:
    rect(s, 9.55 + (3.6 - d) / 2, 1.55 + (3.6 - d) / 2, d, d,
         fill=None, line=c, lw=wd, shape=MSO_SHAPE.OVAL)
line_h(s, 9.55, 3.35, 3.6, BLUE_LT, 0.01)
rect(s, 11.35, 1.55, 0.01, 3.6, fill=BLUE_LT)
rect(s, 11.35, 3.35, 1.8, 0.012, fill=GOLD)

textbox(s, 0.95, 1.05, 8, 0.3, "技 术 汇 报   /   T E C H N I C A L   B R I E F I N G",
        11, True, GOLD, ea=EA_HEAD)
textbox(s, 0.95, 1.85, 9.6, 0.95, "便携化工具箱", 46, True, NAVY, ea=EA_HEAD)
textbox(s, 0.98, 2.82, 9.6, 0.5, "Portable Radar Toolbox", 22, False, BLUE, latin=LATIN)
rect(s, 0.98, 3.5, 2.6, 0.04, fill=GOLD)
textbox(s, 0.98, 3.78, 10.5, 0.45, "功能体系  ·  性能表现  ·  应用场景  ·  演进规划",
        18, False, TEXT, ea=EA_HEAD)
textbox(s, 0.98, 4.38, 9.6, 0.8,
        "面向雷达工程师与信号处理研究人员的离线一体化桌面工程工具集\n"
        "将「读数 — 处理 — 计算 — 记录 — 交付」工作流收敛于单一可携带程序",
        12.5, False, GRAY, line_spacing=1.4)
line_h(s, 0.98, 6.35, 8.4, LINE, 0.012)
textbox(s, 0.98, 6.5, 11, 0.35,
        "版本 V2.0.0     技术栈 Python 3.12 · PyQt5 · matplotlib     汇报日期 2026 年 11 月",
        11, False, NAVY)

# =========================================================
# 02 汇报提纲
# =========================================================
s = new_slide()
header(s, "CONTENTS", "汇报提纲")
agenda = [
    ("01", "系统概述", "产品定位、代码规模、开发架构与版本演进"),
    ("02", "功能体系", "十二类工程模块的职责划分与核心数据流"),
    ("03", "性能与质量", "加载基准、质量门禁、安全与可靠性设计"),
    ("04", "应用场景", "外场挂飞、暗室标定、算法预演与坐标治理"),
    ("05", "工具界面图鉴", "十二个子工具的真实界面截图与逐项解读"),
    ("06", "演进规划", "阶段三整改、模板体系与长期功能路线"),
    ("07", "总结", "关键结论、量化指标与价值回顾"),
]
for i, (num, t, d) in enumerate(agenda):
    col, row = i % 2, i // 2
    x = M + col * 6.05
    y = 1.55 + row * 1.32
    rect(s, x, y, 5.72, 1.12, fill=BG_CARD, line=LINE, lw=0.6)
    rect(s, x, y, 0.82, 1.12, fill=NAVY)
    textbox(s, x, y + 0.36, 0.82, 0.42, num, 20, True, WHITE,
            align=PP_ALIGN.CENTER, latin=LATIN)
    textbox(s, x + 1.05, y + 0.16, 4.45, 0.36, t, 15, True, NAVY, ea=EA_HEAD)
    textbox(s, x + 1.05, y + 0.6, 4.45, 0.4, d, 10.5, False, GRAY)

# =========================================================
# 03 章节：系统概述
# =========================================================
section_slide("01", "系统概述", "产品定位 · 代码规模 · 开发架构 · 版本演进")

# =========================================================
# 04 系统定位与架构
# =========================================================
s = new_slide()
header(s, "01  系统概述", "产品定位与总体架构")
rect(s, M, 1.5, CW, 0.78, fill=BG_LIGHT, line=LINE, lw=0.6)
rect(s, M, 1.5, 0.055, 0.78, fill=GOLD)
textbox(s, M + 0.22, 1.66, CW - 0.45, 0.5,
        "一款基于 Python / PyQt5 / matplotlib 的桌面端工程工具集，将雷达外场试验中反复出现的"
        "「读数—处理—计算—记录—交付」工作流，收敛到可离线运行、可 U 盘携带的单一程序。",
        12.5, False, TEXT, line_spacing=1.3)

textbox(s, M, 2.52, 5.55, 0.35, "设计原则", 15, True, NAVY, ea=EA_HEAD)
line_h(s, M, 2.92, 5.55, LINE)
principles = [
    "离线单机：无网络依赖，数据全部落本地",
    "可携带：Nuitka standalone 目录型分发",
    "启动要快：主窗口页签懒加载",
    "计算要对：关键工程公式建立回归测试",
    "数据要安全：路径防护 / 损坏隔离 / 原子导出",
    "界面不卡：耗时计算统一走后台任务",
    "失败可诊断：领域异常 + 错误编号 + 滚动日志",
]
bullets(s, M, 3.05, 5.55, 3.4, principles, 11.5, TEXT, gap=9)

textbox(s, 6.65, 2.52, 5.93, 0.35, "分层架构", 15, True, NAVY, ea=EA_HEAD)
line_h(s, 6.65, 2.92, 5.93, LINE)
layers = [
    ("UI 层 · PyQt5", "MainWindow 调度  /  工具首页  /  12 个功能面板", NAVY),
    ("服务层", "TaskRegistry · DataLoader · Schema 校验 · 原子导出", BLUE),
    ("领域计算层", "DOA 估计 · 校正优化 · 真值对齐 · 工程公式 · 坐标账本", BLUE),
    ("基础设施层", "路径治理 · 日志 · 异常脱敏 · 输入预检 · UI 主题令牌", GRAY),
]
for i, (t, d, c) in enumerate(layers):
    y = 3.05 + i * 0.88
    rect(s, 6.65, y, 5.93, 0.76, fill=BG_CARD, line=LINE, lw=0.6)
    rect(s, 6.65, y, 1.62, 0.76, fill=c)
    textbox(s, 6.75, y + 0.23, 1.45, 0.35, t, 10.5, True, WHITE, ea=EA_HEAD)
    textbox(s, 8.45, y + 0.16, 4.0, 0.5, d, 10.5, False, TEXT, line_spacing=1.15)
textbox(s, M, 6.55, CW, 0.3,
        "范围边界：单机桌面工具、本地文件读写与 Word / PNG / PDF / CSV / JSON 导出；不做服务端、多用户协同与在线升级。",
        10.5, False, GRAY)

# =========================================================
# 05 代码规模与工程构成
# =========================================================
s = new_slide()
header(s, "01  系统概述", "代码规模与工程构成")
metrics = [
    ("136", "Python 源文件", NAVY),
    ("5.21 万", "源码总行数", BLUE),
    ("4.11 万", "有效代码行", GOLD),
    ("376", "自动化测试函数", NAVY),
]
for i, (k, d, c) in enumerate(metrics):
    x = M + i * 3.03
    rect(s, x, 1.5, 2.82, 1.0, fill=BG_CARD, line=LINE, lw=0.6)
    rect(s, x, 1.5, 0.05, 1.0, fill=c)
    textbox(s, x + 0.18, 1.62, 2.5, 0.42, k, 19, True, c, latin=LATIN, ea=EA_HEAD)
    textbox(s, x + 0.18, 2.07, 2.5, 0.26, d, 10.5, False, GRAY)

rows = [
    ("主程序包  radar_tool", "88", "41,498", "33,190"),
    ("自动化测试  tests", "38", "9,168", "7,114"),
    ("构建校验  scripts", "10", "1,473", "809"),
    ("打包配置  packaging", "2", "551", "—"),
    ("设计文档  docs", "84", "32,537", "—"),
    ("协议字段  Config", "38", "1,365", "—"),
]
table(s, M, 2.72, 6.6, 3.5, ["工程构成", "文件数", "总行数", "代码行"], rows,
      widths=[3.05, 1.05, 1.25, 1.25], row_h=[0.45] + [0.5] * 6,
      body_size=10.5,
      aligns=[PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.CENTER, PP_ALIGN.CENTER])

textbox(s, 7.65, 2.72, 4.93, 0.32, "主程序包内部代码分布（有效代码行）",
        12.5, True, NAVY, ea=EA_HEAD)
data = CategoryChartData()
data.categories = ["顶层面板/模块", "coord_core", "dat2txt_core", "algorithms"]
data.add_series("代码行", (27694, 3208, 1705, 583))
gf = s.shapes.add_chart(XL_CHART_TYPE.BAR_CLUSTERED,
                        Inches(7.65), Inches(3.08), Inches(4.93), Inches(2.52), data)
chart = gf.chart
chart.has_legend = False
chart.has_title = False
plot = chart.plots[0]
plot.gap_width = 70
plot.has_data_labels = True
plot.data_labels.font.size = Pt(9)
plot.data_labels.font.color.rgb = NAVY
ser = plot.series[0]
ser.format.fill.solid()
ser.format.fill.fore_color.rgb = BLUE
ser.format.line.fill.background()
chart.value_axis.has_major_gridlines = False
chart.value_axis.tick_labels.font.size = Pt(8.5)
chart.category_axis.tick_labels.font.size = Pt(9)
textbox(s, 7.65, 5.68, 4.93, 0.6,
        "最大模块：visualization_panel.py（1906 行）、exp_recorder.py（1767 行）、ui_theme.py（1685 行）。",
        10, False, GRAY, line_spacing=1.2)
rect(s, M, 6.42, CW, 0.42, fill=BG_LIGHT, line=LINE, lw=0.6)
textbox(s, M + 0.18, 6.52, CW - 0.36, 0.24,
        "统计口径：仅项目自有源码，排除编译产物 artifacts/ 与虚拟环境 .venv-build/；测试为 37 个 test_*.py、9,156 行、376 个测试函数。",
        9.6, False, NAVY)

# =========================================================
# 06 开发架构与工程基础设施
# =========================================================
s = new_slide()
header(s, "01  系统概述", "开发架构与工程基础设施")
rect(s, M, 1.5, CW, 0.82, fill=BG_LIGHT, line=LINE, lw=0.6)
rect(s, M, 1.5, 0.055, 0.82, fill=GOLD)
textbox(s, M + 0.2, 1.6, CW - 0.4, 0.24, "技术栈", 11.5, True, NAVY, ea=EA_HEAD)
textbox(s, M + 0.2, 1.88, CW - 0.4, 0.3,
        "Python 3.11+（发布固定 3.12.7）  ·  PyQt5  ·  matplotlib / NumPy / Pandas / SciPy  ·  openpyxl / python-docx / xlrd  ·  PyVista（3D，可降级）",
        10.5, False, TEXT)

textbox(s, M, 2.52, 5.78, 0.32, "关键架构决策", 14, True, NAVY, ea=EA_HEAD)
line_h(s, M, 2.9, 5.78, LINE)
bullets(s, M, 3.02, 5.78, 2.65, [
    "主窗口瘦身为调度器：面板 + 工厂方法即可接入新模块",
    "页签懒加载：启动只建首页，其余首次切换时构建",
    "后台任务统一注册：进度 / 取消 / 同名任务版本作废",
    "领域异常 + 脱敏：未知异常只给编号，完整堆栈入日志",
    "导出原子化：临时目录 + os.replace，失败清理并报告",
    "公式回归测试：链路预算、测向精度、阵列与单位换算",
], 10.5, TEXT, gap=8)

textbox(s, 6.8, 2.52, 5.78, 0.32, "进程与线程模型", 14, True, NAVY, ea=EA_HEAD)
line_h(s, 6.8, 2.9, 5.78, LINE)
bullets(s, 6.8, 3.02, 5.78, 2.65, [
    "单进程：入口 radar_tool/run.py:main()",
    "UI 主线程：所有控件操作，耗时计算不得直接在主线程执行",
    "后台 Worker：TaskRegistry 统一登记 QThread + worker",
    "线程池限流：RADAR_TOOL_MAX_THREADS=2，OMP/MKL/OpenBLAS=2",
    "关闭收敛：取消活动任务并有界等待 3 秒，超时拒绝关闭",
], 10.5, TEXT, gap=9)

textbox(s, M, 5.72, 4, 0.28, "启动流程", 12.5, True, NAVY, ea=EA_HEAD)
boot = ["线程环境\n变量固化", "路径解析\n数据迁移", "matplotlib\n配置", "创建\nMainWindow", "仅实例化\n首页", "app.exec_()\n事件循环", "首次切换\n懒加载"]
for i, t in enumerate(boot):
    x = M + i * 1.72
    rect(s, x, 6.02, 1.55, 0.48, fill=NAVY if i in (0, 6) else BLUE, line=None)
    textbox(s, x + 0.04, 6.09, 1.47, 0.36, t, 8.8, True, WHITE,
            align=PP_ALIGN.CENTER, line_spacing=1.0, ea=EA_HEAD)
    if i < 6:
        textbox(s, x + 1.55, 6.11, 0.17, 0.28, "›", 12, True, GOLD,
                align=PP_ALIGN.CENTER)
textbox(s, M, 6.64, CW, 0.28,
        "模块接入三步：实现 XxxPanel(parent) → 增加 _create_xxx_tab 工厂方法（函数内局部 import）→ 登记 _tab_factories / _tab_names 两表。",
        10, False, GRAY)

# =========================================================
# 07 版本演进
# =========================================================
s = new_slide()
header(s, "01  系统概述", "版本演进与开发历程")
rows = [
    ("2026-07", "架构解耦", "可视化模块拆分为独立面板；引入页签懒加载，改善冷启动"),
    ("2026-07", "仿真增强", "多目标信号源、非理想因素建模、蒙特卡洛后台线程化"),
    ("2026-08", "三大处理模块", "测向校正自动化、TR 幅相格式转换、数据真值复核相继落地"),
    ("2026-11", "数据体检", "路径穿越防护、JSON 损坏隔离、输入资源预检；确立 P0/P1/P2 整改优先级"),
    ("2026-11-08", "加载提速", "编码/分隔符检测共享样本，单次 Pandas 解析，加载耗时下降 54%–75%"),
    ("2026-11-14", "V1.2.1", "坐标系账新模块；39 项稳定性改点；UI 视觉规范 V2 全面重设计"),
    ("2026-11-16", "V1.2.2", "DAT→TXT 逐字节一致导出子页；数据绘图取消 512 MB 预检"),
    ("2026-11-25", "V2.0.0", "试验记录模板体系 MVP：模板快照实例化、章节化表单、Word 导航大纲"),
]
table(s, M, 1.55, CW, 5.15, ["时间", "里程碑", "关键交付"], rows,
      widths=[1.5, 2.05, 8.28], row_h=[0.56] + [0.57] * 8,
      body_size=10.5, aligns=[PP_ALIGN.LEFT, PP_ALIGN.LEFT, PP_ALIGN.LEFT])
textbox(s, M, 6.82, CW, 0.25, "注：版本节奏约为每两周一个功能迭代；全部变更记录见 CHANGELOG.md。",
        9.5, False, GRAY)

# =========================================================
# 06 章节：功能体系
# =========================================================
section_slide("02", "功能体系", "模块清单 · 数据链路 · 仿真标定 · 工程支撑")

# =========================================================
# 07 功能模块总览
# =========================================================
s = new_slide()
header(s, "02  功能体系", "功能模块总览")
rows = [
    ("01", "数据可视化处理", "数据处理", "多格式加载、切片过滤、多图绘制、600 dpi 导出、DAT→TXT"),
    ("02", "数据真值复核", "数据处理", "GPS 时间域插值、粗/精两阶段对齐、多维剔野、批次导出"),
    ("03", "干涉仪测向仿真", "仿真设计", "线阵/L 阵/圆阵、Bartlett/MUSIC/ESPRIT、蒙特卡洛分析"),
    ("04", "测向校正自动化", "校正计算", "四列标定导入、yy/zz 参数寻优、批次参数库与误差对比"),
    ("05", "阵列设计助手", "仿真设计", "均匀/非均匀阵列、方向图计算、阵元激励优化"),
    ("06", "指标计算器", "校正计算", "天线/雷达/链路/测向公式，内置单位换算与结果卡"),
    ("07", "格式转换", "数据处理", "TR 幅相 TXT/BIN 双向严格转换、逐帧累加和校验"),
    ("08", "频谱分析", "数据处理", "FFT、Welch/周期图/Lomb-Scargle、STFT、CWT、周期性诊断"),
    ("09", "校验计算", "校正计算", "校验和计算与核对，方案保存与复用"),
    ("10", "试验记录助手", "记录交付", "模板实例化、章节化表单、截图附件、Word 报告导出"),
    ("11", "坐标系账本", "记录交付", "变换登记、链路查询、设计/实测复核、误差预算与代码导出"),
    ("12", "摸鱼游戏", "辅助", "四款雷达主题小游戏；默认隐藏，可在设置中开启"),
]
table(s, M, 1.5, CW, 5.2, ["序号", "功能页签", "类别", "核心能力"], rows,
      widths=[0.7, 2.2, 1.35, 7.58], body_size=9.8,
      row_h=[0.42] + [0.398] * 12,
      aligns=[PP_ALIGN.CENTER, PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.LEFT])
textbox(s, M, 6.8, CW, 0.25,
        "注：页签名以 main_window.py 为准；首页 + 12 个功能页，其中摸鱼游戏由设置项 ui/show_game_tab 控制显隐。",
        9.5, False, GRAY)

# =========================================================
# 08 数据链路
# =========================================================
s = new_slide()
header(s, "02  功能体系", "核心数据链路：从原始记录到可信结论")
steps = ["多格式\n数据加载", "切片 / 过滤\n多图对比", "GPS 时间域\n重采样", "粗对齐 → 精对齐\n多维联合剔野", "指标评估\n批次导出"]
for i, t in enumerate(steps):
    x = M + i * 2.42
    rect(s, x, 1.6, 2.15, 0.92, fill=NAVY if i in (0, 4) else BLUE, line=None)
    textbox(s, x + 0.07, 1.78, 2.0, 0.6, t, 11.5, True, WHITE,
            align=PP_ALIGN.CENTER, line_spacing=1.12, ea=EA_HEAD)
    if i < 4:
        textbox(s, x + 2.16, 1.82, 0.27, 0.4, "→", 17, True, GOLD,
                align=PP_ALIGN.CENTER, latin=LATIN)

card(s, M, 2.82, 5.78, 3.85, "数据可视化处理", [
    "TXT / CSV / DAT / LOG / XLSX / XLS 自动识别编码与分隔符",
    "多数据集管理、采样点切片、按列数值范围过滤",
    "多页签绘图与叠加对比；均值、标准差、极值、样本数统计",
    "PNG（600 dpi）/ PDF / SVG / TIFF 高清导出",
    "DAT 定长帧 → GBK 文本，与成熟软件逐字节一致",
], body_size=11, gap=9, accent=BLUE)
card(s, 6.8, 2.82, 5.78, 3.85, "数据真值复核", [
    "距离、速度、方位角、俯仰角四维可独立勾选复核",
    "GPS 按真实时间列插值；秒 / 毫秒 / 微秒单位可选",
    "粗对齐查零偏 → 精对齐联合剔野的两阶段流程",
    "手动阈值与自动 MAD 阈值；多维野点索引取并集",
    "RMSE / P95 / 相关系数；CSV + JSON + 9 张分析图",
], body_size=11, gap=9, accent=GOLD)

# =========================================================
# 09 仿真与标定
# =========================================================
s = new_slide()
header(s, "02  功能体系", "仿真、标定与阵列设计")
card(s, M, 1.55, 3.78, 5.15, "干涉仪测向仿真", [
    "线阵、L 阵、圆阵等多种构型",
    "Bartlett / MUSIC / ESPRIT DOA 估计",
    "1D / 2D 空间谱搜索与峰值标注",
    "多目标独立设置方位、俯仰、频率、幅度、SNR",
    "相位 / 幅度 / 位置误差与频率偏差建模",
    "多目标最近邻误差匹配，避免谱峰错配",
    "蒙特卡洛分析运行于后台线程",
], body_size=10.5, gap=8, accent=NAVY)
card(s, 4.78, 1.55, 3.78, 5.15, "测向校正自动化", [
    "Excel / CSV / TXT 四列标定数据导入校验",
    "自动优化 yy_r4_ZT 与 zz_r4_ZT",
    "方位与俯仰误差同时纳入目标函数",
    "优化前后均值、标准差、RMSE、最大绝对误差",
    "批次固定参数、3×3 矩阵与初值本地保存复用",
    "结果可一键作为下一次校正初值",
    "导出 JSON 指标、CSV 明细与 PNG 误差曲线",
], body_size=10.5, gap=8, accent=BLUE)
card(s, 8.81, 1.55, 3.78, 5.15, "阵列设计助手", [
    "均匀 / 非均匀线阵、面阵快速搭建",
    "方向图计算与可视化",
    "幅度加权、相位加权等阵元激励优化",
    "模板态与手工态分离，参数重建不覆盖手工修改",
    "十字阵按输入元数对称生成",
    "增益与无模糊范围公式统一（d=1λ 时为 30°）",
    "与干涉仪仿真共享阵列几何基础资产",
], body_size=10.5, gap=8, accent=GOLD)

# =========================================================
# 10 工程支撑与交付
# =========================================================
s = new_slide()
header(s, "02  功能体系", "工程支撑与成果交付")
mini = [
    ("指标计算器", ["天线增益 / 波束宽度 / 有效口径", "雷达方程 / SNR / 探测距离", "链路预算与相位差测向"]),
    ("格式转换", ["270 字节帧 TXT ⇄ BIN 严格互转", "1–24 参数块、逐帧累加和校验", "预览与覆盖确认，回读验证"]),
    ("频谱分析", ["FFT / Welch / 周期图 / Lomb-Scargle", "STFT 瀑布图与 CWT 小波", "自相关与周期性跳点诊断"]),
    ("校验计算", ["校验和计算与核对", "方案保存与复用", "结果卡呈现与单位规范"]),
    ("试验记录助手", ["模板快照实例化为章节", "文本/数值/选项/检查单/截图条目", "Word 报告含真实导航大纲"]),
    ("坐标系账本", ["矩阵/四元数/欧拉角登记", "变换链查询与矢量跨系转换", "设计/实测对比、误差预算、代码导出"]),
]
for i, (t, items) in enumerate(mini):
    col, row = i % 3, i // 3
    x = M + col * 3.99
    y = 1.55 + row * 2.42
    card(s, x, y, 3.75, 2.22, t, items, title_size=12.5, body_size=10,
         gap=6, accent=[NAVY, BLUE, GOLD][col])
textbox(s, M, 6.53, CW, 0.3,
        "补充：摸鱼游戏页包含频谱 2048、阵列贪吃蛇、信号源猎手、干扰源扫雷四款小游戏，默认隐藏（设置项 ui/show_game_tab）。",
        10, False, GRAY)

# =========================================================
# 11 章节：性能与质量
# =========================================================
section_slide("03", "性能与质量", "加载基准 · 质量门禁 · 安全与可靠性")

# =========================================================
# 12 性能基准
# =========================================================
s = new_slide()
header(s, "03  性能与质量", "性能基准：加载提速与运行效率")
textbox(s, M, 1.5, 6.6, 0.35, "数据加载耗时降幅（8 列数字 CSV 基准）", 14, True, NAVY, ea=EA_HEAD)
data = CategoryChartData()
data.categories = ["1 万行", "10 万行", "30 万行"]
data.add_series("耗时降幅", (54, 74, 75))
gf = s.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED,
                        Inches(M), Inches(1.95), Inches(6.55), Inches(4.45), data)
chart = gf.chart
chart.has_legend = False
chart.has_title = False
plot = chart.plots[0]
plot.gap_width = 110
plot.has_data_labels = True
plot.data_labels.font.size = Pt(12)
plot.data_labels.font.bold = True
plot.data_labels.font.color.rgb = NAVY
ser = plot.series[0]
ser.format.fill.solid()
ser.format.fill.fore_color.rgb = BLUE
ser.format.line.fill.background()
chart.value_axis.maximum_scale = 100
chart.value_axis.minimum_scale = 0
chart.value_axis.has_major_gridlines = True
chart.value_axis.tick_labels.font.size = Pt(9)
chart.category_axis.tick_labels.font.size = Pt(10.5)

textbox(s, 7.65, 1.5, 4.9, 0.35, "关键效率设计", 14, True, NAVY, ea=EA_HEAD)
line_h(s, 7.65, 1.92, 4.9, LINE)
perf = [
    ("54%–75%", "1 万 / 10 万 / 30 万行加载耗时降幅", BLUE),
    ("600 dpi", "PNG / PDF / SVG / TIFF 高清出图", NAVY),
    ("懒加载", "启动仅创建首页，其余页首次切换时构建", GOLD),
    ("后台线程", "TaskRegistry 统一注册；线程池默认限流 2", BLUE),
    ("无大小预检", "数据绘图取消 512 MB 上限，保留行列上限", NAVY),
]
for i, (k, d, c) in enumerate(perf):
    y = 2.08 + i * 0.92
    rect(s, 7.65, y, 4.9, 0.79, fill=BG_CARD, line=LINE, lw=0.6)
    rect(s, 7.65, y, 0.05, 0.79, fill=c)
    textbox(s, 7.85, y + 0.1, 1.65, 0.35, k, 14, True, c, latin=LATIN, ea=EA_HEAD)
    textbox(s, 9.55, y + 0.13, 2.85, 0.55, d, 10.5, False, TEXT, line_spacing=1.12)
textbox(s, M, 6.62, CW, 0.28,
        "基准条件：编码与分隔符检测共享同一样本，正常文本由两次 Pandas 解析降为一次；数据为项目内实测记录。",
        9.5, False, GRAY)

# =========================================================
# 13 质量保障
# =========================================================
s = new_slide()
header(s, "03  性能与质量", "质量保障与工程门禁")
rows = [
    ("自动化测试", "349 passed / 1 skipped", "覆盖 Schema、路径安全、DOA、校正、协议、坐标账本、发布链路等"),
    ("几何审计", "0 error / 10 warn", "10 条均为 A11 配置栏滚动；实机 1646×981 下为 0 error / 4 warn"),
    ("静态检查", "ruff 602 → 146", "509 项 autofix；引入 pyqt5-stubs，mypy 类型债立基线"),
    ("对比度复测", "26 对 · 0 FAIL", "正文 ≥4.5:1、控件边界 ≥3:1（WCAG 2.1）"),
    ("依赖供应链", "锁定文件 + SHA256", "requirements.lock 校验；pip-audit 持续扫描"),
    ("发布门禁", "全链路签名验证", "Authenticode 签名、离线冒烟、资源检查、SBOM、杀毒扫描"),
]
table(s, M, 1.55, CW, 4.6, ["维度", "当前基线", "说明"], rows,
      widths=[1.9, 2.75, 7.18], row_h=[0.45] + [0.69] * 6, body_size=10.5)
rect(s, M, 6.35, CW, 0.55, fill=BG_LIGHT, line=LINE, lw=0.6)
textbox(s, M + 0.2, 6.48, CW - 0.4, 0.3,
        "计算正确性：链路预算、测向精度、阵列参数、单位换算等关键公式均建立回归测试，防止界面改动误伤公式。",
        11, False, NAVY)

# =========================================================
# 14 安全设计
# =========================================================
s = new_slide()
header(s, "03  性能与质量", "安全设计与可靠性约束")
rows = [
    ("路径穿越 / 越界读写", "ID 字符白名单；_safe_join + realpath 边界校验；图片仅存相对路径", "runtime_paths / exp_recorder / schemas"),
    ("JSON 炸弹与文件损坏", "嵌套深度 ≤64、大小上限；损坏文件改名隔离，保存前保留 .bak", "schemas / experiment_storage"),
    ("恶意图片", "限制大小、像素与格式；校验魔数；仅允许图片目录内路径", "experiment_images"),
    ("超大输入导致资源耗尽", "行数 100 万 / 列数 1 万 / BIN 帧 24 / Excel 解压 200 MB 预检", "input_limits·全部导入入口"),
    ("CSV 公式注入", "对 = + - @ 起始单元格与表头加前缀转义", "export_safety"),
    ("敏感信息泄露", "路径与原始数据序列脱敏；未知异常只显示错误编号，堆栈入日志", "errors / logger / error_ui"),
    ("导出中途失败留半成品", "临时目录写入 + os.replace 原子替换；失败清理并列出残留", "export_safety"),
]
table(s, M, 1.55, CW, 4.95, ["风险", "主要对策", "落点"], rows,
      widths=[2.35, 6.85, 2.63], row_h=[0.44] + [0.64] * 7, body_size=10)
textbox(s, M, 6.65, CW, 0.28,
        "威胁模型面向「内网工程软件被误用 / 误操作」；程序无网络功能，所有运行时写入统一经 get_user_data_dir。",
        9.8, False, GRAY)

# =========================================================
# 15 章节：应用场景
# =========================================================
section_slide("04", "应用场景", "外场试验 · 暗室标定 · 算法预演 · 坐标治理")

# =========================================================
# 16 应用场景
# =========================================================
s = new_slide()
header(s, "04  应用场景", "典型应用场景与工作流")
scenes = [
    ("外场挂飞数据处理", [
        "场景：机载/外场挂飞多列时序数据与 GPS 真值",
        "流程：加载 → 真值复核 → 误差评估 → 批次导出",
        "交付：中文表头 CSV + 配置 JSON + 9 张分析图",
    ], NAVY),
    ("暗室标定与参数寻优", [
        "场景：天线/测向系统四列标定数据",
        "流程：导入 → yy/zz 寻优 → 前后误差对比",
        "交付：批次参数库 + JSON 指标 + PNG 误差曲线",
    ], BLUE),
    ("算法预演与教学", [
        "场景：测向方案实装前的性能与敏感度预演",
        "流程：阵列构型 → DOA 仿真 → 蒙特卡洛 → 非理想建模",
        "交付：1D/2D 空间谱、误差统计与评估图",
    ], GOLD),
    ("坐标治理与报告交付", [
        "场景：卫星载荷多坐标系关系的设计与验证",
        "流程：变换登记 → 链路查询 → 闭环/限值复核 → 误差预算",
        "交付：Word/Markdown 报告与 C/Python/MATLAB 常量",
    ], NAVY),
]
for i, (t, items, c) in enumerate(scenes):
    col, row = i % 2, i // 2
    x = M + col * 6.05
    y = 1.55 + row * 2.6
    card(s, x, y, 5.72, 2.3, t, items, title_size=14, body_size=10.8,
         gap=9, accent=c)
rect(s, M, 6.55, CW, 0.38, fill=BG_LIGHT, line=LINE, lw=0.6)
textbox(s, M + 0.18, 6.62, CW - 0.36, 0.24,
        "统一价值：全部流程在离线单机的同一程序内闭环，数据不离开本地，适合外场笔记本与 U 盘携带作业。",
        10.5, False, NAVY)

# =========================================================
# 17 章节：工具界面图鉴
# =========================================================
section_slide("05", "工具界面图鉴", "十二个子工具 · 真实界面截图 · 逐项解读")

SHOT_DIR = r"C:\xiaoye\5.research_data\13.code_git\work_tool\tool\tool\artifacts\ui_audit_175\shots"
GAME_SHOT = r"C:\xiaoye\5.research_data\13.code_git\work_tool\tool\tool\artifacts\ui_audit_game\摸鱼游戏_1646x981.png"

TOOLS = [
    ("数据可视化处理", f"{SHOT_DIR}\\数据可视化处理_1646x981.png", NAVY,
     "挂飞 / 试验多列时序数据的加载、切片、过滤与多图对比入口。", [
         "左侧「数据控制」：加载数据集 / 列名、移除与清空",
         "「数据范围与过滤」：起止采样点 + 按列阈值过滤",
         "「参数与绘图项」：全选 / 添加曲线，新建图与叠加绘制",
         "右侧多图页签与 matplotlib 画布，支持缩放、平移与高清导出",
     ], "加载 XLSX → 勾选参数 → 绘制 → 导出高清图；「DAT 导出 TXT」为页内并行子页。"),
    ("数据真值复核", f"{SHOT_DIR}\\数据真值复核_1646x981.png", BLUE,
     "雷达测量与 GPS 真值在时间域对齐后定量评估精度。", [
         "分别导入雷达数据与 GPS / 惯导真值，自动识别四维测量",
         "「复核项目与字段映射」显式指定字段，不依赖列顺序",
         "设置四频率与时间来源：粗对齐查零偏、精对齐联合剔野",
         "输出 RMSE / P95 / 相关系数，并导出 9 张分析图与批次 CSV/JSON",
     ], "加载真值 CSV → 选主参考维度 → 粗对齐 → 距离零偏 → 精对齐 → 导出批次结果。"),
    ("干涉仪测向仿真", f"{SHOT_DIR}\\干涉仪测向仿真_1646x981.png", GOLD,
     "阵列构型与 DOA 算法在实装前的过程预演与误差敏感度评估。", [
         "左侧「阵列配置」：阵型 / 阵元数 / 间距，信号参数与目标表",
         "「非理想因素」：相位 / 幅度 / 位置误差与频率偏差",
         "右侧「阵列布局(3D) / 空间谱 / ESPRIT 估计 / 蒙特卡洛分析」页签",
         "多目标最近邻匹配误差；仿真与蒙特卡洛在后台线程执行",
     ], "选均匀圆阵 → 设目标方位 / 俯仰 / SNR → 开始仿真 → 查看空间谱与误差统计。"),
    ("测向校正自动化", f"{SHOT_DIR}\\测向校正自动化_1646x981.png", NAVY,
     "从四列标定数据自动寻优校正参数，并按批次沉淀复用。", [
         "导入 Excel / CSV / TXT 四列标定数据并校验",
         "自动优化 yy_r4_ZT / zz_r4_ZT，同时纳入方位与俯仰误差",
         "展示优化前后均值、标准差、RMSE 与最大绝对误差",
         "批次固定参数、3×3 变换矩阵与初值本地保存、复用",
     ], "新建批次 → 导入标定数据 → 执行优化 → 导出 JSON 指标 / CSV 明细 / PNG 曲线。"),
    ("阵列设计助手", f"{SHOT_DIR}\\阵列设计助手_1646x981.png", BLUE,
     "阵列构型、方向图与阵元激励加权的快速设计评估。", [
         "均匀 / 非均匀线阵、面阵快速搭建",
         "模板态与手工态分离，参数重建不覆盖手工修改",
         "方向图计算与可视化，幅度 / 相位加权优化",
         "增益与无模糊范围公式统一（d=1λ 时为 30°）",
     ], "选择模板 → 恢复默认参数 → 调整阵元 → 绘制方向图并读取关键指标。"),
    ("指标计算器", f"{SHOT_DIR}\\指标计算器_1646x981.png", GOLD,
     "天线、雷达、链路预算与测向工程公式的统一入口。", [
         "四类公式分组：天线 / 雷达 / 链路预算 / 测向",
         "参数录入区，内置物理常数与单位换算",
         "结果卡呈现：数值与单位分离、等宽数字对齐",
         "关键公式建立回归测试，防止界面改动误伤计算",
     ], "选择「天线增益」→ 录入口径与效率 → 查看结果卡；同类结果统一格式。"),
    ("格式转换", f"{SHOT_DIR}\\格式转换_1646x981.png", NAVY,
     "TR 幅相参数 TXT 与设备 BIN 帧之间的严格互转与校验。", [
         "TXT 严格校验：1–24 参数块、每块 64 行、通道 1–64",
         "按 0.1 量化为大端 int16，配置收发 / 温度 / 包计数 / 累加和",
         "右侧「帧预检」「数据预览」表展示帧摘要与幅相数据",
         "BIN 回读 TXT 并逐帧校验协议字段与累加和",
     ], "选择 TXT → 预检帧摘要 → 执行转换 → 回读验证；已有输出需确认后覆盖。"),
    ("频谱分析", f"{SHOT_DIR}\\频谱分析_1646x981.png", BLUE,
     "任意列 FFT、功率谱、时频分析与周期性跳点诊断。", [
         "FFT 与功率谱：Welch / 周期图 / Lomb-Scargle",
         "STFT 瀑布图、CWT 小波、自相关与周期性诊断",
         "左侧参数栏选择数据列、窗函数与 FFT 点数等",
         "右侧多图页签展示谱图、瀑布图与诊断结论",
     ], "加载数据 → 选列与窗函数 → 开始分析 → 查看谱图 / 瀑布图 / 小波图。"),
    ("校验计算", f"{SHOT_DIR}\\校验计算_1646x981.png", GOLD,
     "校验和计算与核对，支持方案保存复用。", [
         "输入数据与校验参数，输出校验结果",
         "方案保存 / 复用，避免重复录入",
         "结果卡呈现，配置栏采用有界滚动",
         "与指标计算器共用同一套设计令牌与信息呈现规范",
     ], "录入数据与参数 → 计算校验结果 → 保存方案供下次直接调用。"),
    ("试验记录助手", f"{SHOT_DIR}\\试验记录助手_1646x981.png", NAVY,
     "外场 / 暗室试验的项目—任务—记录结构化留痕与 Word 交付。", [
         "左侧项目树：项目 / 任务 / 记录三级结构",
         "记录从模板快照实例化为章节，本批次可自由增删",
         "文本 / 数值 / 选项 / 检查单 / 步骤 / 截图条目动态渲染",
         "一键导出 Word，标题带真实 Heading / outlineLvl 大纲",
     ], "新建记录 → 选模板 → 填写章节 → 保存 → 导出带导航大纲的 Word 报告。"),
    ("坐标系账本", f"{SHOT_DIR}\\坐标系账本_1646x981.png", BLUE,
     "坐标系与变换关系的单一事实源，面向卫星载荷研制与验证。", [
         "账本化管理：状态（设计值 / 实测值）与来源可追溯",
         "矩阵 / 四元数 / 欧拉角三种姿态录入与变换链查询",
         "设计 / 实测对比、环路闭合、限值检查与误差预算分解",
         "3D 视图（PyVista，不可用时降级）与代码常量导出",
     ], "登记变换 → 查询两系变换链 → 对比复核 → 导出报告 / C/Python/MATLAB 常量。"),
    ("摸鱼游戏", GAME_SHOT, GOLD,
     "四款雷达主题休闲小游戏，默认隐藏、可在设置中开启。", [
         "频谱 2048：频段标签 2.4G → … → 82T",
         "阵列贪吃蛇：雷达主题贪吃蛇",
         "信号源猎手：在网格中搜索隐藏信号源",
         "干扰源扫雷：扫雷玩法，干扰源主题",
     ], "由设置项 ui/show_game_tab 控制显隐，当前默认不显示；入口恢复与令牌化列入长期规划。"),
]

for i, (name, img, accent, position, points, tip) in enumerate(TOOLS, 1):
    s = new_slide()
    header(s, "05  工具界面图鉴", f"{i:02d}  {name}")
    # 左侧：真实界面截图
    rect(s, M - 0.03, 1.59, 7.41, 4.09, fill=WHITE, line=LINE, lw=0.8)
    s.shapes.add_picture(img, Inches(M), Inches(1.62), width=Inches(7.35))
    rect(s, M, 5.75, 7.35, 0.34, fill=BG_LIGHT, line=LINE, lw=0.6)
    textbox(s, M + 0.12, 5.82, 7.1, 0.22,
            f"图 {i}  {name} 默认界面（实机 1646×981，系统缩放 175%）",
            9.2, False, GRAY)
    # 右侧：图文解读
    RX, RW = 8.35, 4.23
    rect(s, RX - 0.16, 1.55, RW + 0.32, 5.2, fill=BG_CARD, line=LINE, lw=0.6)
    rect(s, RX - 0.16, 1.55, RW + 0.32, 0.055, fill=accent)
    textbox(s, RX, 1.72, RW, 0.3, "功能定位", 12.5, True, NAVY, ea=EA_HEAD)
    textbox(s, RX, 2.06, RW, 0.72, position, 10.5, False, TEXT, line_spacing=1.32)
    line_h(s, RX, 2.86, RW, LINE)
    textbox(s, RX, 2.98, RW, 0.3, "界面要点", 12.5, True, NAVY, ea=EA_HEAD)
    bullets(s, RX, 3.32, RW, 1.9, points, 9.6, TEXT, gap=7)
    line_h(s, RX, 5.34, RW, LINE)
    textbox(s, RX, 5.45, RW, 0.28, "典型操作", 12.5, True, NAVY, ea=EA_HEAD)
    textbox(s, RX, 5.78, RW, 0.8, tip, 10, False, TEXT, line_spacing=1.28)

# =========================================================
# 30 章节：演进规划
# =========================================================
section_slide("06", "演进规划", "阶段三整改 · 功能增量 · 长期路线")

# =========================================================
# 18 演进路线图
# =========================================================
s = new_slide()
header(s, "06  演进规划", "分阶段演进路线图")
phases = [
    ("近期", "阶段三 · 数据正确性优先", "24 条整改分三批：5 条数据/交付物正确性、4 条卡死白等、15 条解释与健壮性；先修不可逆的数据错误。", NAVY),
    ("并行", "阶段四 · 体验一致性", "22 条候选中 13 条属低成本高收益；首批 8 条约 4.3 人时：错误文案、状态栏双信道、空态、配置栏有界滚动。", BLUE),
    ("中期", "P1 · 功能增量", "试验记录模板库与编辑器、暗室/联调种子、另存为模板、完整时间策略；真值复核 Mixin → 独立面板。", GOLD),
    ("长期", "P2/P3 · 架构与交付", "模板 JSON 导入导出、附件与自动时间、摸鱼游戏令牌化与入口决策、发布流程固化与各模块操作手册。", NAVY),
]
for i, (tag, t, d, c) in enumerate(phases):
    y = 1.58 + i * 1.28
    rect(s, M, y, CW, 1.1, fill=BG_CARD, line=LINE, lw=0.6)
    rect(s, M, y, 1.28, 1.1, fill=c)
    textbox(s, M, y + 0.38, 1.28, 0.4, tag, 16, True, WHITE,
            align=PP_ALIGN.CENTER, ea=EA_HEAD)
    textbox(s, M + 1.5, y + 0.14, 10.1, 0.35, t, 13.5, True, NAVY, ea=EA_HEAD)
    textbox(s, M + 1.5, y + 0.55, 10.1, 0.45, d, 10.8, False, TEXT, line_spacing=1.15)
    if i < 3:
        textbox(s, M + 0.52, y + 1.1, 0.24, 0.18, "↓", 11, True, GOLD,
                align=PP_ALIGN.CENTER)

# =========================================================
# 19 下一步重点功能
# =========================================================
s = new_slide()
header(s, "06  演进规划", "下一步重点功能规划")
card(s, M, 1.55, 5.78, 4.95, "试验记录模板体系（P1 完整版）", [
    "模板库页 + 可视化模板编辑器（章节/条目/属性）",
    "另存为模板、恢复模板结构、归档与恢复内置",
    "补全暗室试验与系统联调两份种子模板",
    "模板 JSON 导入导出、附件类型、on_open / trial_* 时间策略",
    "「更新模板」显式回写与版本号管理提示",
    "从坐标账本 / 指标计算器写入试验记录的接入探索",
], body_size=11, gap=10, accent=NAVY)
card(s, 6.8, 1.55, 5.78, 4.95, "架构、体验与工程能力", [
    "真值复核 Mixin → 独立面板，延续主窗口瘦身路线",
    "多实例并发写保护；超大文件超限的友好提示",
    "133 处模态弹窗按「前置条件类 → 失败类」分批治理",
    "摸鱼游戏：入口恢复决策与 UI 令牌化（单独排期）",
    "打包发布操作流程固化；各模块用户操作手册建设",
    "175% 缩放下字体锐度与 matplotlib 出图清晰度实测",
], body_size=11, gap=10, accent=BLUE)
rect(s, M, 6.62, CW, 0.34, fill=BG_LIGHT, line=LINE, lw=0.6)
textbox(s, M + 0.15, 6.68, CW - 0.3, 0.22,
        "已锁定决策 D1–D9：独立 templates.json、快照实例化、真 Heading 导航大纲、本地合并 main 不开 PR。",
        10, False, NAVY)

# =========================================================
# 20 总结
# =========================================================
s = new_slide()
header(s, "07  总结", "关键结论")
concl = [
    ("一体化", "12 类工程模块覆盖雷达数据处理全链路；离线单机、U 盘可携带。"),
    ("可信", "加载耗时下降 54%–75%；349 项测试通过；签名、冒烟与 SBOM 构成发布闭环。"),
    ("演进", "以数据正确性为最高优先级，模板体系与面板化引领下一阶段迭代。"),
]
for i, (t, d) in enumerate(concl):
    y = 1.62 + i * 1.42
    rect(s, M, y, 6.9, 1.2, fill=BG_CARD, line=LINE, lw=0.6)
    rect(s, M, y, 0.06, 1.2, fill=[NAVY, BLUE, GOLD][i])
    textbox(s, M + 0.25, y + 0.15, 1.5, 0.4, f"0{i+1}  {t}", 15, True, NAVY, ea=EA_HEAD)
    textbox(s, M + 0.25, y + 0.62, 6.4, 0.45, d, 11, False, TEXT, line_spacing=1.2)

textbox(s, 8.05, 1.62, 4.5, 0.35, "关键量化指标", 14, True, NAVY, ea=EA_HEAD)
line_h(s, 8.05, 2.05, 4.5, LINE)
figures = [
    ("12", "功能页签"), ("349", "测试通过"), ("54–75%", "加载提速"),
    ("600 dpi", "高清出图"), ("24", "整改条目"), ("8", "版本里程碑"),
]
for i, (k, d) in enumerate(figures):
    col, row = i % 2, i // 2
    x = 8.05 + col * 2.28
    y = 2.2 + row * 1.32
    rect(s, x, y, 2.12, 1.1, fill=BG_LIGHT, line=LINE, lw=0.6)
    textbox(s, x, y + 0.16, 2.12, 0.45, k, 18, True, NAVY,
            align=PP_ALIGN.CENTER, latin=LATIN, ea=EA_HEAD)
    textbox(s, x, y + 0.7, 2.12, 0.25, d, 10, False, GRAY, align=PP_ALIGN.CENTER)
line_h(s, M, 6.42, CW, LINE, 0.012)
textbox(s, M, 6.6, CW, 0.4, "谢谢  ·  敬请指正", 16, True, GOLD,
        align=PP_ALIGN.CENTER, ea=EA_HEAD)

# ---------- 保存 ----------
out = "便携化工具箱技术汇报.pptx"
prs.save(out)
print(f"已生成：{out}，共 {len(prs.slides.__iter__.__self__._sldIdLst)} 页")
