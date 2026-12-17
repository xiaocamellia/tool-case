"""
Application-level configuration and constants for the radar tool.
"""

from cycler import cycler

# ---------------------------------------------------------------------------
# 图表色板（UI 视觉规范 V2 §3.4）
# 与 ``ui_theme.CHART_COLORS`` 同源同值。此处保留一份自包含定义，避免
# 纯计算 / CLI 模块为了拿颜色而反向依赖 PyQt5（ui_theme 会 import QtWidgets）。
# 修改时必须两处同步。
# ---------------------------------------------------------------------------
CHART_PALETTE = [
    '#2F6A8C',  # 1 主序列 / 参考真值
    '#C4661F',  # 2 实测 / 测量值
    '#2E8A6E',  # 3 拟合 / 理论值
    '#A34A50',  # 4 超差 / 异常点
    '#6A5AA8',  # 5 仿真 / 第三组
    '#7A6B3F',  # 6 参考线 / 包络
    '#3E8BA6',  # 7 辅助 / 背景系列
    '#6E6259',  # 8 基准 / 网格标注
]

# 历史导出名：``plotting.py`` 仍按 COLORS / LINESTYLES 导入。
COLORS = CHART_PALETTE
LINESTYLES = ['-', '--', '-.', ':']

# 曲线绘制方式（数据绘图）：默认折线保持既有观感；散点仅画数据点；
# 折线+散点用于同时看趋势与原始观测点。
DRAW_MODE_LINE = 'line'
DRAW_MODE_SCATTER = 'scatter'
DRAW_MODE_LINE_MARKER = 'line_marker'
DRAW_MODE_ORDER = (
    DRAW_MODE_LINE,
    DRAW_MODE_SCATTER,
    DRAW_MODE_LINE_MARKER,
)
DRAW_MODE_LABELS = {
    DRAW_MODE_LINE: '折线',
    DRAW_MODE_SCATTER: '散点',
    DRAW_MODE_LINE_MARKER: '折线+散点',
}
#: 散点标记大小默认值（pt），与 matplotlib 默认 lines.markersize 一致。
DEFAULT_MARKER_SIZE = 6.0

# ---------------------------------------------------------------------------
# 出图字体（UI 视觉规范 V2 §4.14）
#
# 旧配置把 'Times New Roman' / 'SimSun' / 'STSong' 放在回退链前面，而这两款
# 中文衬线字体在目标机器上并不存在；matplotlib 逐级回退后落到 DejaVu Sans，
# 该字体无 CJK 字形，于是所有中文标题 / 轴标签渲染成方框 □□□□。
# 修复要点不是"再补一个字体名"，而是把**确定可用**的中文字体放到链首，
# 并让 font.family / font.sans-serif / font.serif 三者一致。
#
# 2026-11-14 回归修正：font.family 是**有序列表**，findfont 会遍历整条链。
# 链里只要有一个本机不存在的字体名，每渲染一段文字就会打一条
# "findfont: Font family 'X' not found"。单张三段文字的图实测 147 条，
# 多子图 / 重绘时直接刷屏。因此字体链不能写死，必须在运行时按本机
# 已安装字体裁剪，保证每个进入 rcParams 的名字都能被 findfont 命中。
# ---------------------------------------------------------------------------

# 候选按优先级排列。这里只登记"名字"，是否可用由 resolve_cjk_font_stack()
# 探测决定；未安装的项会被剔除，不会进入 rcParams。
_CJK_FONT_CANDIDATES = [
    'Microsoft YaHei',        # Windows 中文黑体（本机首选）
    'Microsoft YaHei UI',
    'SimHei',
    'Microsoft JhengHei',
    'DengXian',
    'PingFang SC',            # macOS
    'Heiti SC',
    'Noto Sans CJK SC',       # Linux / 思源黑体
    'Source Han Sans SC',
    'WenQuanYi Micro Hei',
    'WenQuanYi Zen Hei',
    'Arial Unicode MS',
    'SimSun',                 # 衬线兜底，仍含 CJK 字形
    'STSong',
    'DejaVu Sans',            # matplotlib 自带，最终兜底（无 CJK）
]

# 候选名全部落空时，从系统字体列表里捞任意中文字族用的关键字。
_CJK_NAME_HINTS = (
    'yahei', 'simhei', 'jhenghei', 'dengxian', 'pingfang', 'heiti',
    'noto sans cjk', 'source han', 'wenquanyi', 'cjk', 'simsun',
    'stsong', 'fangsong', 'kaiti', 'kai', 'song', 'hei', 'ming',
)


def _installed_font_families():
    """返回 matplotlib 可见的字体族名集合；探测失败时返回空集合。"""
    try:
        from matplotlib import font_manager
        return {font.name for font in font_manager.fontManager.ttflist}
    except Exception:
        return set()


def resolve_cjk_font_stack():
    """按本机实际安装的字体裁剪回退链。

    链首西文用 **Segoe UI** 领排（与界面字体 :data:`radar_tool.ui_theme.FONT_UI`
    一致，2026-11-28 字体统一）：mpl 3.6+ 的 ``font.family`` 列表支持
    **逐字 fallback**，拉丁/数字取 Segoe UI，CJK 缺字形自动落到链内中文字体
    （同论文档 "Latin→Times，CJK→SimSun" 模式）。
    同时满足两个约束：链内全为本机已装字体（不刷 findfont 告警），
    且中文逐字落到可用中文字体（不出现 □□□□）。工具箱会在不同机器上运行，
    所以候选名全部落空时会退而求其次，从系统字体里找含 CJK 关键字的族名。
    """
    installed = _installed_font_families()
    if not installed:
        # fontManager 不可用（极少数精简环境）：只留 matplotlib 自带字体，
        # 宁可中文缺字形，也不要制造上百条 warning。
        return ['DejaVu Sans']

    stack = [name for name in _CJK_FONT_CANDIDATES if name in installed]
    if not any(name != 'DejaVu Sans' for name in stack):
        extras = sorted(
            name for name in installed
            if any(hint in name.lower() for hint in _CJK_NAME_HINTS)
        )
        stack = extras + stack
    if 'Segoe UI' in installed:
        stack = ['Segoe UI'] + stack
    return stack or ['DejaVu Sans']


_CJK_FONT_STACK = resolve_cjk_font_stack()
# 公开只读别名，便于测试与截图脚本查询实际生效的字体链。
CJK_FONT_STACK = _CJK_FONT_STACK

# ---------------------------------------------------------------------------
# 论文字体链（西文衬线 + 中文宋体），运行时按本机已安装字体裁剪。
# 目标：Latin → Times New Roman；CJK → SimSun。
# 注意：必须写成 font.family=具体字体列表（逐字 fallback），
# 不能写 family='serif' + font.serif=[...]——那样 findfont 只取链首，
# 中文会落成 Times 的缺字方框。
# ---------------------------------------------------------------------------
_PAPER_SERIF_CANDIDATES = [
    # 西文（期刊常规 Times 系）——链首
    'Times New Roman',
    'Times',
    # 中文衬线（宋体系）——紧跟西文，汉字在此命中
    'SimSun',
    'NSimSun',
    'STSong',
    'FangSong',
    'Source Han Serif SC',
    'Noto Serif CJK SC',
    # 西文备选（本机无 Times 时）
    'Nimbus Roman',
    'Liberation Serif',
    'DejaVu Serif',
    # 中文兜底：保证不方框（无衬线仅作最后手段）
    'Microsoft YaHei',
    'SimHei',
    'DejaVu Sans',
]


def resolve_paper_font_stack():
    """按本机已安装字体裁剪论文字体链（Times → SimSun → …）。"""
    installed = _installed_font_families()
    if not installed:
        return ['DejaVu Serif', 'DejaVu Sans']
    stack = [name for name in _PAPER_SERIF_CANDIDATES if name in installed]
    if not any(name in stack for name in ('Times New Roman', 'Times')):
        for name in ('DejaVu Serif', 'Liberation Serif'):
            if name in installed and name not in stack:
                stack.insert(0, name)
                break
    if not any(name in stack for name in ('SimSun', 'NSimSun', 'STSong', 'FangSong')):
        extras = sorted(
            name for name in installed
            if any(hint in name.lower() for hint in (
                'simsun', 'song', 'fangsong', 'serif cjk', 'source han serif',
                'noto serif cjk',
            ))
        )
        # 插到西文之后、无衬线兜底之前
        insert_at = 0
        for i, name in enumerate(stack):
            if name in ('Times New Roman', 'Times', 'Nimbus Roman',
                        'Liberation Serif', 'DejaVu Serif'):
                insert_at = i + 1
        stack[insert_at:insert_at] = extras
    return stack or ['DejaVu Serif']


_PAPER_FONT_STACK = resolve_paper_font_stack()
# 公开只读别名，便于测试查询论文字体链实际生效值。
PAPER_FONT_STACK = _PAPER_FONT_STACK

# ---------------------------------------------------------------------------
# 双样式 profile（方案 A · 步骤 ①）
# - UI_RC_PARAMS / MATPLOTLIB_RC_PARAMS：屏幕预览（SaaS UI 观感，全局 rcParams）
# - PAPER_RC_PARAMS：论文/报告导出（icarus paperfig chrome + Times/宋体）
# 单一源头：面板禁止再手写 rcParams / 字号 / 线宽字面量。
# ---------------------------------------------------------------------------

# 屏幕预览（历史名 MATPLOTLIB_RC_PARAMS 保留，避免破坏既有测试与入口）
UI_RC_PARAMS = {
    # 字体
    'font.family': _CJK_FONT_STACK,
    'font.sans-serif': _CJK_FONT_STACK,
    'font.serif': _CJK_FONT_STACK,
    'font.size': 9,
    'axes.titlesize': 10,
    'axes.labelsize': 9,
    'xtick.labelsize': 8.5,
    'ytick.labelsize': 8.5,
    'legend.fontsize': 8,
    'axes.unicode_minus': False,  # 负号用半角 U+002D，避免与中文族冲突
    # 色板与线条
    'axes.prop_cycle': cycler(color=CHART_PALETTE),
    'lines.linewidth': 1.4,
    'lines.antialiased': True,
    # 画布与坐标轴
    'figure.dpi': 160,
    'savefig.dpi': 600,
    'figure.facecolor': 'white',
    'axes.facecolor': 'white',
    'axes.edgecolor': '#D2DAE3',
    'axes.labelcolor': '#47525F',
    'axes.linewidth': 1.0,
    'text.color': '#2C353F',
    'xtick.color': '#5D6A78',
    'ytick.color': '#5D6A78',
    'axes.spines.top': False,
    'axes.spines.right': False,
    # 网格与图例
    'axes.grid': True,
    'grid.linestyle': '--',
    'grid.alpha': 0.28,
    'grid.color': '#E7ECF2',
    'legend.frameon': False,
    # 导出
    'pdf.fonttype': 42,
    'ps.fonttype': 42,
    'svg.fonttype': 'none',
}

MATPLOTLIB_RC_PARAMS = UI_RC_PARAMS

# 论文导出：chrome 参考 icarus `paperfig.mplstyle`；
# 字体为学术出版常规：西文 Times New Roman、中文宋体（SimSun），
# 数学用 STIX（与 Times 同族），字号按期刊最终尺寸 8–10 pt。
PAPER_RC_PARAMS = {
    # font.family 必须是**具体字体列表**（逐字 fallback：Latin→Times，CJK→SimSun）。
    # 写成 'serif' 时 findfont 只取 font.serif 链首，中文会变方框。
    'font.family': list(_PAPER_FONT_STACK),
    'font.serif': list(_PAPER_FONT_STACK),
    'font.sans-serif': list(_PAPER_FONT_STACK),
    # 出图物理字号（rc pt = 成品 pt）：标题/正文 10，轴标 9，刻度/图例 8
    'font.size': 10,
    'axes.titlesize': 10,
    'axes.titleweight': 'normal',
    'axes.titlepad': 6,
    'axes.labelsize': 9,
    'axes.labelpad': 3,
    'xtick.labelsize': 8,
    'ytick.labelsize': 8,
    'legend.fontsize': 8,
    'axes.unicode_minus': False,
    # 与 Times 匹配的衬线数学字体（避免 cm 与正文异体）
    'mathtext.fontset': 'stix',
    # 系列色与 UI 同源（color_idx 显式上色时以绘图项为准）
    'axes.prop_cycle': cycler(color=CHART_PALETTE),
    'lines.linewidth': 1.6,
    'lines.markersize': 4.0,
    'lines.solid_capstyle': 'round',
    'lines.antialiased': True,
    'patch.linewidth': 0.8,
    # 画布
    'figure.dpi': 150,
    'savefig.dpi': 600,
    'savefig.bbox': 'tight',
    'savefig.pad_inches': 0.04,
    'figure.facecolor': 'white',
    'savefig.facecolor': 'white',
    'axes.facecolor': 'white',
    # 近黑墨色（非纯 #000）
    'axes.edgecolor': '#3A3A3A',
    'axes.labelcolor': '#1A1A1A',
    'axes.titlecolor': '#111111',
    'axes.linewidth': 0.9,
    'text.color': '#1A1A1A',
    'xtick.color': '#3A3A3A',
    'ytick.color': '#3A3A3A',
    'axes.spines.top': False,
    'axes.spines.right': False,
    # 刻度向内 + 次刻度（icarus）
    'xtick.direction': 'in',
    'ytick.direction': 'in',
    'xtick.major.size': 3.5,
    'ytick.major.size': 3.5,
    'xtick.minor.visible': True,
    'ytick.minor.visible': True,
    'xtick.minor.size': 2.0,
    'ytick.minor.size': 2.0,
    # 网格在数据之下、实线低透明（论文常见）
    'axes.grid': True,
    'axes.axisbelow': True,
    'grid.linestyle': '-',
    'grid.alpha': 0.22,
    'grid.color': '#C2C2C2',
    'grid.linewidth': 0.55,
    # 图例：半透明描边框，利于叠在数据上
    'legend.frameon': True,
    'legend.framealpha': 0.85,
    'legend.facecolor': 'white',
    'legend.edgecolor': '#CCCCCC',
    'legend.fancybox': False,
    'legend.borderpad': 0.4,
    # 矢量导出：文字保持可编辑
    'pdf.fonttype': 42,
    'ps.fonttype': 42,
    'svg.fonttype': 'none',
}


# ---------------------------------------------------------------------------
# 紧凑出图档（移植自挂飞试验数据处理项目，用户指定的“更好看”风格）
#
# 面向挂飞/外场数据的快速判读：小字号、细线、内向刻度、浅灰网格、
# 无边框图例、只保留左/下轴线，单图 7.2×4.2 英寸，接近 MATLAB 默认观感。
# 与 UI/论文档一样，字号/线宽只在这里定义，面板不得手写。
# ---------------------------------------------------------------------------
COMPACT_RC_PARAMS = {
    'font.family': list(_CJK_FONT_STACK),
    'font.sans-serif': list(_CJK_FONT_STACK),
    'font.serif': list(_CJK_FONT_STACK),
    'font.size': 9,
    'axes.titlesize': 9.5,
    'axes.titleweight': 'normal',
    'axes.labelsize': 9,
    'xtick.labelsize': 8,
    'ytick.labelsize': 8,
    'legend.fontsize': 8,
    'axes.unicode_minus': False,
    'axes.prop_cycle': cycler(color=CHART_PALETTE),
    'lines.linewidth': 1.1,
    'lines.antialiased': True,
    'figure.dpi': 160,
    'savefig.dpi': 600,
    'figure.facecolor': 'white',
    'axes.facecolor': 'white',
    'axes.edgecolor': '#4A4A4A',
    'axes.labelcolor': '#222222',
    'axes.titlecolor': '#111111',
    'axes.linewidth': 0.8,
    'text.color': '#222222',
    'xtick.color': '#333333',
    'ytick.color': '#333333',
    'axes.spines.top': False,
    'axes.spines.right': False,
    'xtick.direction': 'in',
    'ytick.direction': 'in',
    'xtick.major.size': 3.0,
    'ytick.major.size': 3.0,
    'axes.grid': True,
    'axes.axisbelow': True,
    'grid.linestyle': '-',
    'grid.alpha': 0.35,
    'grid.color': '#B0B0B0',
    'grid.linewidth': 0.5,
    'legend.frameon': False,
    'pdf.fonttype': 42,
    'ps.fonttype': 42,
    'svg.fonttype': 'none',
}

# ---------------------------------------------------------------------------
# 论文·紧凑档（2026-12-14 用户指定）：
# 「紧凑 MATLAB 版式 + 论文西文字体」——保留紧凑档的小字号/细线/内向刻度/
# 浅网格，同时把西文换成 Times、中文换成宋体，导出的图直接可用于报告。
# ---------------------------------------------------------------------------
PAPER_COMPACT_RC_PARAMS = dict(COMPACT_RC_PARAMS)
PAPER_COMPACT_RC_PARAMS.update({
    'font.family': list(_PAPER_FONT_STACK),
    'font.serif': list(_PAPER_FONT_STACK),
    'font.sans-serif': list(_PAPER_FONT_STACK),
    'mathtext.fontset': 'stix',
    'savefig.bbox': 'tight',
    'savefig.pad_inches': 0.04,
    'lines.solid_capstyle': 'round',
})

#: 出图档中文名 → profile 键。面板只使用中文名，不散落英文字面量。
STYLE_PROFILE_LABELS = {
    '论文·紧凑': 'paper_compact',
    '紧凑': 'compact',
    '界面': 'ui',
    '论文': 'paper',
}

#: 新建图窗的默认样式档（用户指定：紧凑版式 + 论文西文）。
DEFAULT_STYLE_LABEL = '论文·紧凑'


def get_style_params(profile: str = 'ui'):
    """按 profile 返回 rcParams 副本：compact / paper_compact / ui / paper。"""
    if profile == 'paper_compact':
        return dict(PAPER_COMPACT_RC_PARAMS)
    if profile == 'compact':
        return dict(COMPACT_RC_PARAMS)
    if profile == 'paper':
        return dict(PAPER_RC_PARAMS)
    if profile == 'ui':
        return dict(UI_RC_PARAMS)
    raise ValueError(f'未知样式 profile: {profile!r}')
