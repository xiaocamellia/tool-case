"""
试验记录助手 - Experiment Recording Assistant
基于 PyQt5，用于外场/暗室试验的结构化记录与报告导出
"""

import os
import json
import datetime
import hashlib
import shutil
import re
import tempfile
from typing import Any
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox,
    QPushButton, QLabel, QFileDialog, QComboBox, QMessageBox, QTextEdit, QTabWidget, QSplitter,
    QFrame, QListWidget, QListWidgetItem, QLineEdit, QDialog, QDialogButtonBox, QDateEdit,
    QScrollArea, QMenu, QAction, QInputDialog
)
from PyQt5.QtCore import Qt, QDate

Document: Any = None
Inches: Any = lambda value: value
Pt: Any = lambda value: value
Cm: Any = lambda value: value
Emu: Any = lambda value: value
RGBColor: Any = lambda red, green, blue: (red, green, blue)
WD_ALIGN_PARAGRAPH: Any = None
WD_LINE_SPACING: Any = None
WD_TABLE_ALIGNMENT: Any = None
WD_ORIENT: Any = None
qn: Any = None
OxmlElement: Any = None

try:
    from docx import Document as _Document
    from docx.shared import Inches as _Inches, Pt as _Pt, Cm as _Cm
    from docx.shared import RGBColor as _RGBColor, Emu as _Emu
    from docx.enum.text import (
        WD_ALIGN_PARAGRAPH as _WD_ALIGN_PARAGRAPH,
        WD_LINE_SPACING as _WD_LINE_SPACING,
    )
    from docx.enum.table import WD_TABLE_ALIGNMENT as _WD_TABLE_ALIGNMENT
    from docx.enum.section import WD_ORIENT as _WD_ORIENT
    from docx.oxml.ns import qn as _qn
    from docx.oxml import OxmlElement as _OxmlElement

    Document = _Document
    Inches, Pt, Cm, Emu = _Inches, _Pt, _Cm, _Emu
    RGBColor = _RGBColor
    WD_ALIGN_PARAGRAPH = _WD_ALIGN_PARAGRAPH
    WD_LINE_SPACING = _WD_LINE_SPACING
    WD_TABLE_ALIGNMENT = _WD_TABLE_ALIGNMENT
    WD_ORIENT = _WD_ORIENT
    qn, OxmlElement = _qn, _OxmlElement
except ModuleNotFoundError:
    pass

from .ui_theme import set_text_tone, set_variant, SPACING_PX
from .ui_layout import form_label, sync_form_label_width
from .ui_theme import (
    set_button_icon, style_primary_button, style_warning_button
)
from .errors import safe_exception_message
from .logger import get_logger
from .schemas import PROJECT_RECORD_SCHEMA_VERSION
from .runtime_paths import get_user_data_dir

logger = get_logger('exp_recorder')

DATA_DIR = get_user_data_dir('试验数据')
os.makedirs(DATA_DIR, exist_ok=True)
IMAGES_DIR = os.path.join(DATA_DIR, 'images')
os.makedirs(IMAGES_DIR, exist_ok=True)

# 试验记录独立 schema 目标版本（模板体系 v2）
EXPERIMENTS_SCHEMA_VERSION = PROJECT_RECORD_SCHEMA_VERSION
EXPERIMENTS_SCHEMA_KEYS = {'schema_version', 'projects'}
EXPERIMENT_ID_PATTERN = re.compile(r'[A-Za-z0-9_-]{1,128}')
SUPPORTED_IMAGE_FORMATS = {'.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'}
MAX_IMAGE_FILE_SIZE = 50 * 1024 * 1024
MAX_IMAGE_PIXELS = 50_000_000
MAX_IMAGE_HEADER_BYTES = 1024 * 1024
MAX_TIFF_DIRECTORY_ENTRIES = 4096
MAX_JSON_FILE_SIZE = 10 * 1024 * 1024

from . import experiment_images as _image_helpers
from . import experiment_schema as _schema_helpers
from . import experiment_storage as _storage_helpers
from . import experiment_templates as _template_helpers
from .experiment_form_builder import SectionsFormBuilder, bind_image_buttons

def _reject_json_constant(value):
    return _storage_helpers._reject_json_constant(value)

def _validate_json_depth(value, depth=1):
    return _storage_helpers._validate_json_depth(value, depth)

def _read_json_with_limits(filepath, validator=None):
    return _storage_helpers._read_json_with_limits(filepath, validator)

def _quarantine_corrupt_file(filepath):
    return _storage_helpers._quarantine_corrupt_file(filepath)

def _backup_valid_json(filepath, validator):
    return _storage_helpers._backup_valid_json(filepath, validator)

def validate_experiment_id(value, field_name=None):
    if field_name is None:
        field_name = "ID"
    return _schema_helpers.validate_experiment_id(value, field_name)

def _normalize_text_fields(record, fields):
    return _schema_helpers._normalize_text_fields(record, fields)

def _normalize_record(record):
    return _schema_helpers._normalize_record(record)

def _normalize_projects_payload(payload):
    return _schema_helpers._normalize_projects_payload(payload)

def _is_within_directory(*args, **kwargs):
    return _image_helpers._is_within_directory(*args, **kwargs)

def _contains_symlink_component(*args, **kwargs):
    return _image_helpers._contains_symlink_component(*args, **kwargs)

def _resolve_images_root():
    return _image_helpers._resolve_images_root()

def _resolve_inside_images_dir(path, must_exist=True):
    return _image_helpers._resolve_inside_images_dir(path, must_exist)

def _tiff_dimensions(*args, **kwargs):
    return _image_helpers._tiff_dimensions(*args, **kwargs)

def _image_dimensions_from_header(*args, **kwargs):
    return _image_helpers._image_dimensions_from_header(*args, **kwargs)

def _validate_image_file(*args, **kwargs):
    return _image_helpers._validate_image_file(*args, **kwargs)

def _safe_image_path(path, validate_image=False):
    return _image_helpers._safe_image_path(path, validate_image)

def _validate_source_image(path):
    return _image_helpers._validate_source_image(path)

def _normalize_stored_image_path(path):
    return _image_helpers._normalize_stored_image_path(path)

def _normalize_image_reference(value):
    return _image_helpers._normalize_image_reference(value)


MAX_JSON_NESTING_DEPTH = 64










































from .experiment_word_export import WordExportMixin

class ExpRecorderPanel(WordExportMixin, QWidget):
    """试验记录助手主面板"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.projects = {}      # project_id -> project data
        self.current_project_id = None
        self.current_task_id = None
        self.current_record_id = None
        self._record_dirty = False
        self._data_load_blocked = False
        self._load_data()
        try:
            _template_helpers.seed_templates_if_missing(DATA_DIR)
        except Exception as exc:  # 播种失败不阻断面板
            logger.warning('模板播种失败: %s', type(exc).__name__)
        self._init_ui()
        logger.info('试验记录助手已创建')

    def _init_ui(self):
        layout = QVBoxLayout()
        layout.setContentsMargins(SPACING_PX['sp4'], SPACING_PX['sp4'],
                                  SPACING_PX['sp4'], SPACING_PX['sp4'])
        layout.setSpacing(SPACING_PX['sp4'])
        self.setLayout(layout)

        # ===== 顶部工具栏 =====
        toolbar_card = QFrame()
        toolbar_card.setObjectName('toolbarCard')
        toolbar_layout = QVBoxLayout(toolbar_card)
        toolbar_layout.setContentsMargins(12, 8, 12, 8)
        toolbar_layout.setSpacing(SPACING_PX['sp2'])
        top_layout = QHBoxLayout()
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(SPACING_PX['sp2'])
        action_layout = QHBoxLayout()
        action_layout.setContentsMargins(0, 0, 0, 0)
        action_layout.setSpacing(SPACING_PX['sp2'])
        # 页面标题由工作区栏唯一承担（I7），面板内不再重复大标题。

        # 新建类按钮：移到左侧树顶部（评审 P1-2），与树上下文菜单「新建/删除」同区；
        # 顶栏只保留流程类按钮。原三颗与保存/起止混排两处，层级不清。
        self.btn_new_project = QPushButton('新建项目')
        set_button_icon(self.btn_new_project, 'add')
        self.btn_new_project.clicked.connect(self._new_project)
        set_variant(self.btn_new_project, 'secondary')

        self.btn_new_task = QPushButton('新建任务')
        set_button_icon(self.btn_new_task, 'add')
        self.btn_new_task.clicked.connect(self._new_task)

        self.btn_new_record = QPushButton('新建记录')
        set_button_icon(self.btn_new_record, 'add')
        self.btn_new_record.clicked.connect(self._new_record)
        set_variant(self.btn_new_record, 'secondary')

        new_row = QHBoxLayout()
        new_row.setContentsMargins(0, 0, 0, 0)
        new_row.setSpacing(SPACING_PX['sp2'])
        new_row.addWidget(self.btn_new_project)
        new_row.addWidget(self.btn_new_task)
        new_row.addWidget(self.btn_new_record)
        # 布局评审：新建类按钮不再单独挂在左栏树顶，与保存/起止/导出合成同一条工具栏
        # ——左「新建组」、右「流程组」，中间拉伸分隔；状态文字下沉为独立提示行。
        self.lbl_save_status = QLabel('')
        set_text_tone(self.lbl_save_status, 'hint')
        self.btn_save = QPushButton('保存')
        set_button_icon(self.btn_save, 'save')
        self.btn_save.clicked.connect(self._save_current_record)
        style_primary_button(self.btn_save)
        action_layout.addWidget(self.btn_save)

        # 试验起止（D6 trial_time）
        self.btn_trial_start = QPushButton('开始试验')
        set_button_icon(self.btn_trial_start, 'play')
        set_variant(self.btn_trial_start, 'secondary')
        self.btn_trial_start.clicked.connect(lambda: self._stamp_trial_time('start'))
        action_layout.addWidget(self.btn_trial_start)
        self.btn_trial_end = QPushButton('结束试验')
        set_button_icon(self.btn_trial_end, 'check')
        set_variant(self.btn_trial_end, 'secondary')
        self.btn_trial_end.clicked.connect(lambda: self._stamp_trial_time('end'))
        action_layout.addWidget(self.btn_trial_end)
        self.lbl_trial_time = QLabel('')
        set_text_tone(self.lbl_trial_time, 'hint')

        # 导出菜单
        self.btn_export_word = QPushButton('导出 ▼')
        set_button_icon(self.btn_export_word, 'export')
        self.btn_export_word.clicked.connect(self._show_export_menu)
        set_variant(self.btn_export_word, 'secondary')
        self.export_menu = QMenu(self)
        act_export_record = QAction('导出当前记录', self)
        act_export_record.triggered.connect(lambda: self._export_to_word('record'))
        self.export_menu.addAction(act_export_record)
        act_export_task = QAction('导出当前任务（含所有记录）', self)
        act_export_task.triggered.connect(lambda: self._export_to_word('task'))
        self.export_menu.addAction(act_export_task)
        act_export_project = QAction('导出当前项目（含所有任务和记录）', self)
        act_export_project.triggered.connect(lambda: self._export_to_word('project'))
        self.export_menu.addAction(act_export_project)
        action_layout.addWidget(self.btn_export_word)

        # 树右键菜单
        self.tree_context_menu = QMenu(self)
        act_export_rec = QAction('导出此记录', self)
        act_export_rec.triggered.connect(lambda: self._export_tree_selected('record'))
        self.tree_context_menu.addAction(act_export_rec)
        act_export_tsk = QAction('导出此任务', self)
        act_export_tsk.triggered.connect(lambda: self._export_tree_selected('task'))
        self.tree_context_menu.addAction(act_export_tsk)
        act_export_prj = QAction('导出此项目', self)
        act_export_prj.triggered.connect(lambda: self._export_tree_selected('project'))
        self.tree_context_menu.addAction(act_export_prj)
        self.tree_context_menu.addSeparator()
        act_delete_tree = QAction('删除', self)
        act_delete_tree.triggered.connect(self._delete_selected)
        self.tree_context_menu.addAction(act_delete_tree)
        # 一条工具栏：左侧新建组 + 拉伸 + 右侧流程组；第二行是状态提示（muted）。
        toolbar_row = QHBoxLayout()
        toolbar_row.setContentsMargins(0, 0, 0, 0)
        toolbar_row.setSpacing(SPACING_PX['sp2'])
        toolbar_row.addLayout(new_row)
        toolbar_row.addStretch(1)
        toolbar_row.addLayout(action_layout)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(SPACING_PX['sp2'])
        status_row.addWidget(self.lbl_save_status)
        status_row.addWidget(self.lbl_trial_time)
        status_row.addStretch(1)

        toolbar_layout.addLayout(toolbar_row)
        toolbar_layout.addLayout(status_row)
        layout.addWidget(toolbar_card)

        # ===== 主分割器 =====
        splitter = QSplitter(Qt.Horizontal)

        # ---- 左侧项目树 ----
        left_widget = QFrame()
        left_widget.setObjectName('card')
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(12, 12, 12, 12)
        left_layout.setSpacing(8)

        tree_title = QLabel('项目结构')
        tree_title.setObjectName('textStrong')
        left_layout.addWidget(tree_title)
        self.tree_projects = QListWidget()
        self.tree_projects.setFrameShape(QFrame.NoFrame)
        self.tree_projects.setMinimumWidth(200)
        self.tree_projects.currentItemChanged.connect(self._on_tree_selection)
        self.tree_projects.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree_projects.customContextMenuRequested.connect(self._show_tree_context_menu)
        left_layout.addWidget(self.tree_projects, 1)

        self.btn_delete_item = QPushButton('删除选中')
        set_variant(self.btn_delete_item, 'danger')
        set_button_icon(self.btn_delete_item, 'delete')
        self.btn_delete_item.clicked.connect(self._delete_selected)
        style_warning_button(self.btn_delete_item)
        left_layout.addWidget(self.btn_delete_item)

        splitter.addWidget(left_widget)

        # ---- 右侧编辑区 ----
        right_widget = QFrame()
        right_widget.setObjectName('card')
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(12, 12, 12, 12)

        # 页面切换
        self.stacked = QTabWidget()

        # 空状态页（SaaS 约定：一句说明 + 一个操作按钮；无欢迎语与功能墙）
        self.page_empty = QWidget()
        empty_layout = QVBoxLayout(self.page_empty)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.addStretch(1)

        empty_card = QFrame()
        empty_card.setObjectName('emptyState')
        empty_card.setMaximumWidth(560)
        card_layout = QVBoxLayout(empty_card)
        card_layout.setContentsMargins(24, 24, 24, 24)
        card_layout.setSpacing(8)
        card_layout.setAlignment(Qt.AlignCenter)

        empty_title = QLabel('尚未选择记录')
        empty_title.setObjectName('emptyTitle')
        empty_title.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(empty_title)

        empty_hint = QLabel('新建项目 / 任务 / 记录，或在左侧选择一条已有记录后在此编辑')
        empty_hint.setObjectName('emptyHint')
        empty_hint.setAlignment(Qt.AlignCenter)
        empty_hint.setWordWrap(True)
        # U-06 / A13：窄栏下这段说明会折成两行，而卡片布局按单行 sizeHint 分配高度，
        # 第二行会被下方按钮压掉（ui_audit A13 实测：高 26px < 文字需 36px）。
        # 这里按「两行行高 + 2px 容差」给最小高度（与 A13 规格的 U-06 口径一致：
        # 2×lineSpacing(17)+2 = 36），并与 36 取大，保证字体放大时也不会再被裁。
        empty_hint.setMinimumHeight(
            max(36, 2 * empty_hint.fontMetrics().lineSpacing() + 2)
        )
        card_layout.addWidget(empty_hint)

        card_layout.addSpacing(6)
        btn_new_from_empty = QPushButton('新建项目')
        set_button_icon(btn_new_from_empty, 'add')
        set_variant(btn_new_from_empty, 'primary')
        btn_new_from_empty.setFixedWidth(140)
        btn_new_from_empty.setCursor(Qt.PointingHandCursor)
        btn_new_from_empty.clicked.connect(self.btn_new_project.click)
        card_layout.addWidget(btn_new_from_empty, 0, Qt.AlignHCenter)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(empty_card, 2)
        row.addStretch(1)
        empty_layout.addLayout(row)
        empty_layout.addStretch(1)
        self.stacked.addTab(self.page_empty, '未选择记录')

        # 记录编辑页
        self.page_edit = QScrollArea()
        self.page_edit.setWidgetResizable(True)
        self.edit_container = QWidget()
        self.edit_layout = QVBoxLayout(self.edit_container)
        self._build_edit_form()
        self.page_edit.setWidget(self.edit_container)
        self.stacked.addTab(self.page_edit, '编辑记录')

        right_layout.addWidget(self.stacked, 1)
        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)

        layout.addWidget(splitter, 1)
        self._refresh_tree()
        sync_form_label_width(self)

    def _build_edit_form(self):
        """构建记录编辑表单"""
        self.edit_form_widgets = {}

        # 标题
        self.edit_title = QLineEdit()
        self.edit_title.setPlaceholderText('请输入试验记录标题')
        self.edit_title.setObjectName('pageTitle')
        self.edit_layout.addWidget(self.edit_title)
        self.edit_title.textChanged.connect(self._mark_record_dirty)

        # 基本信息
        info_group = QGroupBox('基本信息')
        info_layout = QGridLayout(info_group)

        info_layout.addWidget(QLabel('试验日期:'), 0, 0)
        self.edit_date = QDateEdit()
        self.edit_date.setDate(QDate.currentDate())
        self.edit_date.setCalendarPopup(True)
        self.edit_date.dateChanged.connect(self._mark_record_dirty)
        info_layout.addWidget(self.edit_date, 0, 1)

        info_layout.addWidget(form_label('试验人员:'), 0, 2)
        self.edit_personnel = QLineEdit()
        self.edit_personnel.setPlaceholderText('姓名1, 姓名2')
        self.edit_personnel.textChanged.connect(self._mark_record_dirty)
        info_layout.addWidget(self.edit_personnel, 0, 3)

        info_layout.addWidget(QLabel('试验地点:'), 1, 0)
        self.edit_location = QLineEdit()
        self.edit_location.setPlaceholderText('外场/暗室/实验室')
        self.edit_location.textChanged.connect(self._mark_record_dirty)
        info_layout.addWidget(self.edit_location, 1, 1)

        info_layout.addWidget(form_label('模板选择:'), 1, 2)
        self.combo_template = QComboBox()
        # 内置四选项 + 库内模板名（加载记录时再 _ensure_template_combo_value）
        self.combo_template.addItems(['暗室天线测试', '外场雷达试验', '系统联调测试', '通用试验记录'])
        try:
            for tpl in _template_helpers.list_active_templates(DATA_DIR):
                if self.combo_template.findText(tpl['name']) < 0:
                    self.combo_template.addItem(tpl['name'])
        except Exception as exc:
            logger.warning('加载模板下拉失败: %s', type(exc).__name__)
        self.combo_template.currentIndexChanged.connect(self._mark_record_dirty)
        info_layout.addWidget(self.combo_template, 1, 3)

        info_layout.addWidget(QLabel('环境条件:'), 2, 0)
        self.edit_conditions = QLineEdit()
        self.edit_conditions.setPlaceholderText('天气/温度/湿度等')
        self.edit_conditions.textChanged.connect(self._mark_record_dirty)
        info_layout.addWidget(self.edit_conditions, 2, 1, 1, 3)

        self.edit_layout.addWidget(info_group)

        # 试验内容 - 多行文本
        content_group = QGroupBox('试验内容')
        content_layout = QVBoxLayout(content_group)
        self.edit_content = QTextEdit()
        self.edit_content.setPlaceholderText('描述试验目的、测试项目、配置信息等…')
        self.edit_content.setMinimumHeight(100)
        self.edit_content.textChanged.connect(self._mark_record_dirty)
        content_layout.addWidget(self.edit_content)
        self.edit_layout.addWidget(content_group)

        # 模板章节区（M4：有 sections 时渲染；无则隐藏）
        self.sections_group = QGroupBox('模板章节')
        self.sections_layout = QVBoxLayout(self.sections_group)
        self.sections_layout.setContentsMargins(6, 6, 6, 6)
        self.sections_builder = SectionsFormBuilder(
            self.sections_layout, on_dirty=self._mark_record_dirty
        )
        self.sections_hint = QLabel('当前记录未使用模板章节')
        set_text_tone(self.sections_hint, 'hint')
        self.sections_layout.addWidget(self.sections_hint)
        self.edit_layout.addWidget(self.sections_group)
        self.sections_group.setVisible(False)

        # 试验步骤（循环添加）— 有 sections 时隐藏（由章节替代，保存时镜像 steps）
        self.steps_group = QGroupBox('试验步骤')
        self.steps_layout = QVBoxLayout(self.steps_group)
        self.step_widgets = []
        self._add_step()
        btn_add_step = QPushButton('添加步骤')
        set_button_icon(btn_add_step, 'add')
        btn_add_step.clicked.connect(self._add_step)
        self.steps_layout.addWidget(btn_add_step)
        self.edit_layout.addWidget(self.steps_group)

        # 结论
        concl_group = QGroupBox('结论与问题')
        concl_layout = QVBoxLayout(concl_group)
        self.edit_conclusion = QTextEdit()
        self.edit_conclusion.setPlaceholderText('试验结论、问题汇总、后续计划…')
        self.edit_conclusion.setMinimumHeight(80)
        self.edit_conclusion.textChanged.connect(self._mark_record_dirty)
        concl_layout.addWidget(self.edit_conclusion)
        self.edit_layout.addWidget(concl_group)

        self.edit_layout.addStretch()

    def _add_step(self):
        """添加一个试验步骤（含数据记录和截图管理）"""
        step_id = len(self.step_widgets)
        frame = QFrame()
        frame.setFrameShape(QFrame.StyledPanel)
        frame.setObjectName('stepCard')
        step_layout = QVBoxLayout(frame)

        # 步骤标题行
        top_row = QHBoxLayout()
        lbl = QLabel(f'步骤 {step_id + 1}:')
        set_text_tone(lbl, '')
        top_row.addWidget(lbl)

        title_edit = QLineEdit()
        title_edit.setPlaceholderText('步骤名称（可选）')
        top_row.addWidget(title_edit, 1)

        btn_del = QPushButton('\u2715')
        btn_del.setFixedSize(24, 24)
        btn_del.setObjectName('dangerIconButton')
        btn_del.clicked.connect(lambda: self._remove_step(frame))
        top_row.addWidget(btn_del)

        step_layout.addLayout(top_row)

        # 操作描述
        desc_edit = QTextEdit()
        desc_edit.setPlaceholderText('操作描述和现象…')
        desc_edit.setMaximumHeight(60)
        step_layout.addWidget(desc_edit)

        # ---- 步骤内数据记录 ----
        data_edit = QTextEdit()
        data_edit.setPlaceholderText('此步骤的测试数据、观测结果...（可粘贴Excel表格数据）')
        data_edit.setMaximumHeight(80)
        step_layout.addWidget(data_edit)

        # ---- 步骤内截图管理 ----
        img_row = QHBoxLayout()
        btn_add_img = QPushButton('添加截图')
        set_button_icon(btn_add_img, 'add')
        from .ui_theme import style_primary_button, style_warning_button
        # clicked(bool) 信号会向单参 lambda 传入 checked 布尔值，
        # 必须用零参 lambda 闭包捕获 frame，否则 frame 被覆盖导致静默失效
        btn_add_img.clicked.connect(lambda: self._add_step_screenshot(frame))
        style_primary_button(btn_add_img)
        img_row.addWidget(btn_add_img)
        btn_remove_img = QPushButton('移除选中')
        set_button_icon(btn_remove_img, 'delete')
        btn_remove_img.clicked.connect(lambda: self._remove_step_screenshot(frame))
        style_warning_button(btn_remove_img)
        img_row.addWidget(btn_remove_img)
        img_row.addStretch()
        step_layout.addLayout(img_row)

        img_list = QListWidget()
        img_list.setMaximumHeight(80)
        step_layout.addWidget(img_list)

        self.steps_layout.insertWidget(self.steps_layout.count() - 1, frame)
        self.step_widgets.append({
            'frame': frame,
            'title': title_edit,
            'desc': desc_edit,
            'data': data_edit,
            'img_list': img_list,
        })
        self._renumber_steps()

    def _remove_step(self, frame):
        """删除步骤"""
        for sw in self.step_widgets[:]:
            if sw['frame'] == frame:
                self.steps_layout.removeWidget(frame)
                frame.deleteLater()
                self.step_widgets.remove(sw)
        self._renumber_steps()


    def _add_step_screenshot(self, frame):
        """向指定步骤添加截图"""
        filepath, _ = QFileDialog.getOpenFileName(
            self, '选择截图', '',
            '图片文件 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;所有文件 (*.*)')
        if not filepath:
            return
        try:
            _validate_source_image(filepath)
        except Exception as exc:
            logger.warning('截图校验失败: %s', safe_exception_message(exc))
            QMessageBox.warning(self, '图片无法加载', f'所选图片不能使用：\n{exc}')
            return
        # 找到对应步骤的 widget
        for sw in self.step_widgets:
            if sw['frame'] is frame:
                caption, ok = QInputDialog.getText(self, '添加截图', '图注说明（可选）:')
                if not ok:
                    caption = ''
                try:
                    # 添加时即复制到后台图片目录，便于统一管理，也防止源文件丢失
                    item_data = self._normalize_image_item({'path': filepath, 'caption': caption})
                    if item_data is None:
                        item_data = {'path': filepath, 'caption': caption}
                        stored_note = '（源文件待保存时入库）'
                    else:
                        stored_note = ''
                except Exception as exc:
                    logger.warning('截图入库失败: %s', safe_exception_message(exc))
                    item_data = {'path': filepath, 'caption': caption}
                    stored_note = '（源文件待保存时入库）'
                stored_path = item_data.get('path', filepath)
                basename = os.path.basename(stored_path)
                display = f'{basename}'
                if caption:
                    display += f' → {caption}'
                item = QListWidgetItem(display)
                item.setData(Qt.UserRole, item_data)
                item.setToolTip(f'{stored_path}\n图注: {caption if caption else "（无）"}{stored_note}')
                sw['img_list'].addItem(item)
                self._mark_record_dirty()
                self.lbl_save_status.setText(f'已添加截图 {basename}')
                break
        else:
            QMessageBox.warning(self, '添加失败', '未找到对应试验步骤，请重新添加步骤后再试。')

    def _remove_step_screenshot(self, frame):
        """移除指定步骤的选中截图"""
        for sw in self.step_widgets:
            if sw['frame'] is frame:
                items = sw['img_list'].selectedItems()
                if not items:
                    self.lbl_save_status.setText('未选中任何截图')
                    return
                for item in items:
                    sw['img_list'].takeItem(sw['img_list'].row(item))
                self._mark_record_dirty()
                self.lbl_save_status.setText(f'已移除 {len(items)} 张截图')
                break

    def _renumber_steps(self):
        """重新编号步骤"""
        for i, sw in enumerate(self.step_widgets):
            label = sw['frame'].layout().itemAt(0).layout().itemAt(0).widget()
            if isinstance(label, QLabel):
                label.setText(f'步骤 {i + 1}:')

    # ==================== 项目/任务/记录管理 ====================

    def _refresh_tree(self):
        """刷新项目树（保留当前选中项）"""
        current = self.tree_projects.currentItem()
        current_data = current.data(Qt.UserRole) if current is not None else None

        self.tree_projects.blockSignals(True)
        self.tree_projects.clear()

        for pid, proj in sorted(self.projects.items(), key=lambda x: x[1].get('name', '')):
            proj_item = QListWidgetItem(f'{proj.get("name", "未命名")}')
            proj_item.setData(Qt.UserRole, ('project', pid))
            font = proj_item.font()
            font.setBold(True)
            proj_item.setFont(font)
            self.tree_projects.addItem(proj_item)

            for tid, task in sorted(proj.get('tasks', {}).items(), key=lambda x: x[1].get('name', '')):
                task_item = QListWidgetItem(f'  {task.get("name", "未命名")}')
                task_item.setData(Qt.UserRole, ('task', pid, tid))
                self.tree_projects.addItem(task_item)

                for rid, rec in sorted(task.get('records', {}).items(), key=lambda x: x[1].get('title', '')):
                    rec_item = QListWidgetItem(f'    {rec.get("title", "未命名")}')
                    rec_item.setData(Qt.UserRole, ('record', pid, tid, rid))
                    self.tree_projects.addItem(rec_item)

        if current_data is not None:
            for row in range(self.tree_projects.count()):
                item = self.tree_projects.item(row)
                if item.data(Qt.UserRole) == current_data:
                    self.tree_projects.setCurrentItem(item)
                    break
        self.tree_projects.blockSignals(False)

    def _on_tree_selection(self, current, previous):
        """树节点选择事件"""
        if not current:
            return
        data = current.data(Qt.UserRole)
        if not data:
            return

        if data[0] == 'record':
            validate_experiment_id(data[1], '项目 ID')
            validate_experiment_id(data[2], '任务 ID')
            validate_experiment_id(data[3], '记录 ID')
            _, pid, tid, rid = data
            if self._has_current_record() and (pid, tid, rid) != (self.current_project_id, self.current_task_id, self.current_record_id):
                self._save_current_record(quiet=True)
            self._load_record(pid, tid, rid)
        elif data[0] in ('project', 'task'):
            if self._has_current_record():
                self._save_current_record(quiet=True)
            self.stacked.setCurrentIndex(0)

    def _new_project(self):
        """新建项目"""
        name, ok = QInputDialog.getText(self, '新建项目', '项目名称:')
        if not ok or not name.strip():
            return
        desc, ok = QInputDialog.getText(self, '新建项目', '项目描述（可选）:')
        if not ok:
            desc = ''

        pid = hashlib.md5((name + str(datetime.datetime.now())).encode()).hexdigest()[:8]
        self.projects[pid] = {
            'name': name.strip(),
            'description': desc,
            'tasks': {}
        }
        self._save_data()
        self._refresh_tree()
        logger.info(f'新建项目: {name.strip()}')

    def _new_task(self):
        """新建任务"""
        if not self.projects:
            QMessageBox.information(self, '提示', '请先创建项目')
            return

        proj_names = [p['name'] for p in self.projects.values()]
        proj_name, ok = QInputDialog.getItem(self, '选择项目', '选择所属项目:', proj_names, 0, False)
        if not ok:
            return

        pid = None
        for k, v in self.projects.items():
            if v['name'] == proj_name:
                pid = k
                break
        if not pid:
            return
        validate_experiment_id(pid, '项目 ID')

        name, ok = QInputDialog.getText(self, '新建任务', '任务名称:')
        if not ok or not name.strip():
            return

        tid = hashlib.md5((name + str(datetime.datetime.now())).encode()).hexdigest()[:8]
        self.projects[pid].setdefault('tasks', {})[tid] = {
            'name': name,
            'records': {}
        }
        self._save_data()
        self._refresh_tree()
        logger.info(f'新建任务: {name}')

    def _new_record(self):
        """新建记录。ER-03: 先保存当前 dirty 记录；M7: 从模板创建（可空白）。"""
        # ER-03: 有 dirty 记录先保存
        if self._has_current_record() and getattr(self, '_record_dirty', False):
            if not self._save_current_record(quiet=False):
                return  # 保存失败，中止新建
        # 找到第一个有task的项目
        pid = None
        tid = None
        # 尝试获取当前选中的task
        current = self.tree_projects.currentItem()
        if current:
            data = current.data(Qt.UserRole)
            if data and data[0] == 'task':
                _, pid, tid = data
            elif data and data[0] == 'record':
                _, pid, tid, _ = data

        if not pid or not tid:
            QMessageBox.information(self, '提示', '请先在左侧选中一个任务（或展开项目下的任务）')
            return
        validate_experiment_id(pid, '项目 ID')
        validate_experiment_id(tid, '任务 ID')

        # M7：选模板（空白记录兜底）
        picked = self._pick_template_for_new_record()
        if picked is None:
            return  # 取消

        title, ok = QInputDialog.getText(self, '新建记录', '记录标题:')
        if not ok or not title.strip():
            return

        rid = hashlib.md5((title + str(datetime.datetime.now())).encode()).hexdigest()[:8]

        if picked == 'blank':
            skeleton = _template_helpers.blank_record_skeleton()
        else:
            try:
                skeleton = _template_helpers.instantiate_template(picked)
            except Exception as exc:
                logger.error('模板实例化失败: %s', type(exc).__name__)
                QMessageBox.warning(self, '模板错误', f'模板实例化失败：\n{exc}')
                return

        record = {
            'title': title,
            'date': skeleton.get('date') or datetime.date.today().isoformat(),
            'personnel': skeleton.get('personnel', ''),
            'location': skeleton.get('location', ''),
            'template': skeleton.get('template', '通用试验记录'),
            'template_ref': skeleton.get('template_ref'),
            'conditions': skeleton.get('conditions', ''),
            'content': skeleton.get('content', ''),
            'steps': skeleton.get('steps', []),
            'sections': skeleton.get('sections'),
            'trial_time': skeleton.get('trial_time'),
            'conclusion': skeleton.get('conclusion', ''),
            'created': datetime.datetime.now().isoformat(),
        }

        self.projects[pid].setdefault('tasks', {}).setdefault(tid, {}).setdefault(
            'records', {}
        )[rid] = record
        self._save_data()
        self._refresh_tree()
        self._load_record(pid, tid, rid)
        logger.info(f'新建记录: {title} (template={record.get("template")})')

    def _pick_template_for_new_record(self):
        """返回 'blank' / 模板 dict / None（取消）。"""
        templates = _template_helpers.list_active_templates(DATA_DIR)
        if not templates:
            reply = QMessageBox.question(
                self, '新建记录',
                '模板库为空（将使用空白记录）。\n是否继续？',
                QMessageBox.Yes | QMessageBox.No,
            )
            return 'blank' if reply == QMessageBox.Yes else None

        dlg = QDialog(self)
        dlg.setWindowTitle('从模板创建记录')
        dlg.setMinimumWidth(420)
        layout = QVBoxLayout(dlg)
        hint = QLabel('选择试验模板（或创建空白记录）')
        set_text_tone(hint, 'hint')
        layout.addWidget(hint)

        lst = QListWidget()
        for tpl in templates:
            badge = '内置' if tpl.get('builtin') else '自定义'
            item = QListWidgetItem(f'{tpl["name"]}  ·  {tpl.get("category", "")}  ·  {badge}')
            item.setData(Qt.UserRole, tpl)
            lst.addItem(item)
        if lst.count():
            lst.setCurrentRow(0)
        layout.addWidget(lst, 1)

        buttons = QHBoxLayout()
        blank_flag = {'v': False}

        def _choose_blank():
            blank_flag['v'] = True
            dlg.accept()

        btn_blank = QPushButton('空白记录')
        set_button_icon(btn_blank, 'file')
        btn_blank.clicked.connect(_choose_blank)
        buttons.addWidget(btn_blank)
        buttons.addStretch()
        btn_box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btn_box.accepted.connect(dlg.accept)
        btn_box.rejected.connect(dlg.reject)
        buttons.addWidget(btn_box)
        layout.addLayout(buttons)

        if dlg.exec_() != QDialog.Accepted:
            return None
        if blank_flag['v']:
            return 'blank'
        item = lst.currentItem()
        if item is None:
            return 'blank'
        return item.data(Qt.UserRole)

    def _load_record(self, pid, tid, rid):
        """加载记录到编辑表单"""
        validate_experiment_id(pid, '项目 ID')
        validate_experiment_id(tid, '任务 ID')
        validate_experiment_id(rid, '记录 ID')
        try:
            rec = self.projects[pid]['tasks'][tid]['records'][rid]
        except KeyError:
            return

        self.current_project_id = pid
        self.current_task_id = tid
        self.current_record_id = rid

        self.edit_title.setText(rec.get('title', ''))
        try:
            self.edit_date.setDate(QDate.fromString(rec.get('date', datetime.date.today().isoformat()), 'yyyy-MM-dd'))
        except Exception as exc:
            # 记录里的日期字段损坏时回退为今天；不阻断加载，但要让用户/日志看到这份记录日期不可信
            logger.warning('记录日期解析失败，已回退为今天：%s', type(exc).__name__)
            self.edit_date.setDate(QDate.currentDate())
        self.edit_personnel.setText(rec.get('personnel', ''))
        self.edit_location.setText(rec.get('location', ''))
        self._ensure_template_combo_value(rec.get('template', '通用试验记录'))
        idx = self.combo_template.findText(rec.get('template', '通用试验记录'))
        if idx >= 0:
            self.combo_template.setCurrentIndex(idx)
        self.edit_conditions.setText(rec.get('conditions', ''))
        self.edit_content.setText(rec.get('content', ''))
        self.edit_conclusion.setText(rec.get('conclusion', ''))
        self._refresh_trial_time_label(rec.get('trial_time'))

        # 步骤（含步骤内数据记录和截图）
        for sw in self.step_widgets[:]:
            self.steps_layout.removeWidget(sw['frame'])
            sw['frame'].deleteLater()
        self.step_widgets = []

        # 模板章节（M4）
        sections = rec.get('sections')
        if sections:
            self.sections_hint.setVisible(False)
            self.sections_builder.build(sections)
            self.sections_group.setVisible(True)
            bind_image_buttons(
                self.sections_builder,
                self._add_section_image,
                self._remove_section_image,
            )
            self.steps_group.setVisible(False)
            steps = []  # 步骤由章节承载
        else:
            self.sections_builder.clear()
            self.sections_hint.setVisible(True)
            self.sections_group.setVisible(False)
            self.steps_group.setVisible(True)
            steps = rec.get('steps', [])

        skipped_images = 0
        if steps:
            for s in steps:
                self._add_step()
                if self.step_widgets:
                    sw = self.step_widgets[-1]
                    sw['title'].setText(s.get('title', ''))
                    sw['desc'].setText(s.get('desc', ''))
                    sw['data'].setText(s.get('data', ''))
                    # 加载步骤内截图
                    for img_data in s.get('images', []):
                        if isinstance(img_data, dict):
                            ipath = img_data.get('path', '')
                            icaption = img_data.get('caption', '')
                        elif isinstance(img_data, str):
                            ipath = img_data
                            icaption = ''
                        else:
                            continue
                        try:
                            ipath = _safe_image_path(ipath, validate_image=True)
                        except ValueError as exc:
                            skipped_images += 1
                            logger.warning('记录 %s 图片加载失败: %s', rid, exc)
                            continue
                        display = f'{os.path.basename(ipath)}'
                        if icaption:
                            display += f' → {icaption}'
                        item = QListWidgetItem(display)
                        item.setData(Qt.UserRole, {'path': ipath, 'caption': icaption})
                        item.setToolTip(f'{ipath}\n图注: {icaption if icaption else "（无）"}')
                        sw['img_list'].addItem(item)
        elif not sections:
            self._add_step()


        self.stacked.setCurrentIndex(1)
        if skipped_images:
            self.lbl_save_status.setText(f'{skipped_images} 张图片加载失败（已跳过）')
            QMessageBox.warning(
                self,
                '图片加载失败',
                f'有 {skipped_images} 张图片无法加载（文件缺失或格式不支持），已跳过。\n'
                '注意：若此时保存，失败的图片引用将被移除。',
            )
        else:
            self.lbl_save_status.setText('已加载')
        self._record_dirty = False

    def _save_current_record(self, quiet=False):
        """保存当前记录（含图注信息）"""
        if not all([self.current_project_id, self.current_task_id, self.current_record_id]):
            if not quiet:
                QMessageBox.information(self, '提示', '没有正在编辑的记录')
            return False
        validate_experiment_id(self.current_project_id, '项目 ID')
        validate_experiment_id(self.current_task_id, '任务 ID')
        validate_experiment_id(self.current_record_id, '记录 ID')

        steps_data = []
        dropped_images = 0
        for sw in self.step_widgets:
            step_images = []
            for i in range(sw['img_list'].count()):
                item = sw['img_list'].item(i)
                data = item.data(Qt.UserRole)
                if data:
                    normalized = self._normalize_image_item(data)
                    if normalized:
                        step_images.append(normalized)
                    else:
                        dropped_images += 1
            steps_data.append({
                'title': sw['title'].text(),
                'desc': sw['desc'].toPlainText(),
                'data': sw['data'].toPlainText(),
                'images': step_images,
            })

        try:
            rec = self.projects[self.current_project_id]['tasks'][self.current_task_id]['records'][self.current_record_id]
        except KeyError:
            # ER-02: 提示"当前记录已不存在"
            if not quiet:
                QMessageBox.warning(self, '保存失败', '当前记录已不存在，可能已被删除。')
            return False

        rec['title'] = self.edit_title.text()
        rec['date'] = self.edit_date.date().toString('yyyy-MM-dd')
        rec['personnel'] = self.edit_personnel.text()
        rec['location'] = self.edit_location.text()
        rec['template'] = self.combo_template.currentText()
        rec['conditions'] = self.edit_conditions.text()
        rec['content'] = self.edit_content.toPlainText()

        # 模板章节：回收 + 镜像 steps（D2/D4）
        if self.sections_group.isVisible() and rec.get('sections') is not None:
            try:
                sections_out = self.sections_builder.collect()
            except Exception as exc:
                logger.error('章节回收失败: %s', type(exc).__name__)
                if not quiet:
                    QMessageBox.warning(self, '保存失败', f'章节数据回收失败：{exc}')
                return False
            # 截图入库
            dropped_images += self._normalize_section_images(sections_out)
            rec['sections'] = sections_out
            rec['steps'] = _template_helpers.mirror_steps_from_sections(sections_out)
        else:
            rec['steps'] = steps_data

        rec['conclusion'] = self.edit_conclusion.toPlainText()
        rec['updated'] = datetime.datetime.now().isoformat()

        ok, error = self._save_data()
        self._refresh_tree()
        if not ok:
            # ER-01: 保存失败不写 
            self.lbl_save_status.setText(f'保存失败：{error}')
            set_text_tone(self.lbl_save_status, 'danger')
            if not quiet:
                QMessageBox.warning(self, '保存失败', f'保存失败：{error}\n请检查数据目录权限后重试。')
            return False
        set_text_tone(self.lbl_save_status, '')
        saved_note = '已保存 ' + datetime.datetime.now().strftime('%H:%M')
        if dropped_images:
            saved_note += f'（{dropped_images} 张截图入库失败）'
            logger.warning('保存记录时 %s 张截图入库失败', dropped_images)
            if not quiet:
                QMessageBox.warning(
                    self,
                    '部分截图未保存',
                    f'有 {dropped_images} 张截图无法复制到图片目录，本次保存未包含这些截图。\n'
                    '请检查源图片是否仍然存在，然后重新添加。',
                )
        self.lbl_save_status.setText(saved_note)
        self._record_dirty = False
        logger.info(f'保存记录: {rec["title"]}')
        return True

    def _delete_selected(self):
        """删除选中的项目/任务/记录"""
        current = self.tree_projects.currentItem()
        if not current:
            return
        data = current.data(Qt.UserRole)
        if not data:
            return
        if data[0] == 'record':
            validate_experiment_id(data[1], '项目 ID')
            validate_experiment_id(data[2], '任务 ID')
            validate_experiment_id(data[3], '记录 ID')
        elif data[0] == 'task':
            validate_experiment_id(data[1], '项目 ID')
            validate_experiment_id(data[2], '任务 ID')
        elif data[0] == 'project':
            validate_experiment_id(data[1], '项目 ID')

        reply = QMessageBox.question(self, '确认删除', '确定要删除吗？\n此操作不可恢复！',
                                     QMessageBox.Yes | QMessageBox.No)
        if reply != QMessageBox.Yes:
            return

        if data[0] == 'record':
            _, pid, tid, rid = data
            del self.projects[pid]['tasks'][tid]['records'][rid]
            if self.current_record_id == rid:
                self.current_record_id = None
                self.stacked.setCurrentIndex(0)
        elif data[0] == 'task':
            _, pid, tid = data
            del self.projects[pid]['tasks'][tid]
            # ER-02: 删任务后清理 current_*
            if self.current_task_id == tid:
                self.current_task_id = None
                self.current_record_id = None
                self.stacked.setCurrentIndex(0)
        elif data[0] == 'project':
            pid = data[1]
            del self.projects[pid]
            if self.current_project_id == pid:
                self.current_project_id = None
                self.current_task_id = None
                self.current_record_id = None
                self.stacked.setCurrentIndex(0)

        self._save_data()
        self._refresh_tree()
        logger.info('删除成功')

    def closeEvent(self, event):
        if self._has_current_record():
            self._save_current_record(quiet=True)
        super().closeEvent(event)

    def _has_current_record(self):
        return all([self.current_project_id, self.current_task_id, self.current_record_id])

    # ==================== 模板 / 章节截图 / 试验时间（MVP） ====================

    def _ensure_template_combo_value(self, name):
        """保证当前模板名出现在下拉中（含库外旧标签）。"""
        if not name:
            return
        if self.combo_template.findText(name) < 0:
            self.combo_template.addItem(name)

    def _refresh_trial_time_label(self, trial_time):
        parts = []
        if isinstance(trial_time, dict):
            if trial_time.get('start'):
                parts.append(f'开始 {trial_time["start"]}')
            if trial_time.get('end'):
                parts.append(f'结束 {trial_time["end"]}')
        self.lbl_trial_time.setText(' · '.join(parts))

    def _stamp_trial_time(self, which):
        """记录级试验起止（D6）。"""
        if not self._has_current_record():
            QMessageBox.information(self, '提示', '请先选择一条记录')
            return
        try:
            rec = self.projects[self.current_project_id]['tasks'][self.current_task_id]['records'][self.current_record_id]
        except KeyError:
            return
        trial = rec.get('trial_time') or {'start': None, 'end': None}
        stamp = datetime.datetime.now().isoformat(timespec='seconds')
        if which == 'start':
            trial['start'] = stamp
        else:
            trial['end'] = stamp
        rec['trial_time'] = trial
        self._refresh_trial_time_label(trial)
        self._mark_record_dirty()
        self.lbl_save_status.setText(f'已记录试验{("开始" if which == "start" else "结束")} {stamp}')

    def _add_section_image(self, img_list):
        """章节/步骤截图添加（零参闭包由 form_builder 调用）。"""
        if img_list is None:
            return
        filepath, _ = QFileDialog.getOpenFileName(
            self, '选择截图', '',
            '图片文件 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp);;所有文件 (*.*)')
        if not filepath:
            return
        try:
            _validate_source_image(filepath)
        except Exception as exc:
            logger.warning('截图校验失败: %s', safe_exception_message(exc))
            QMessageBox.warning(self, '图片无法加载', f'所选图片不能使用：\n{exc}')
            return
        caption, ok = QInputDialog.getText(self, '添加截图', '图注说明（可选）:')
        if not ok:
            caption = ''
        try:
            item_data = self._normalize_image_item({'path': filepath, 'caption': caption})
            if item_data is None:
                item_data = {'path': filepath, 'caption': caption}
        except Exception as exc:
            logger.warning('截图入库失败: %s', safe_exception_message(exc))
            item_data = {'path': filepath, 'caption': caption}
        stored_path = item_data.get('path', filepath)
        display = os.path.basename(stored_path)
        if caption:
            display += f' → {caption}'
        item = QListWidgetItem(display)
        item.setData(Qt.UserRole, item_data)
        img_list.addItem(item)
        self._mark_record_dirty()
        self.lbl_save_status.setText(f'已添加截图 {os.path.basename(stored_path)}')

    def _remove_section_image(self, img_list):
        if img_list is None:
            return
        items = img_list.selectedItems()
        if not items:
            self.lbl_save_status.setText('未选中任何截图')
            return
        for item in items:
            img_list.takeItem(img_list.row(item))
        self._mark_record_dirty()
        self.lbl_save_status.setText(f'已移除 {len(items)} 张截图')

    def _normalize_section_images(self, sections):
        """章节内截图统一入库；返回失败计数。"""
        dropped = 0

        def _walk_images(container):
            nonlocal dropped
            images = container.get('images')
            if not isinstance(images, list):
                return
            out = []
            for img in images:
                normalized = self._normalize_image_item(img)
                if normalized:
                    out.append(normalized)
                else:
                    dropped += 1
            container['images'] = out

        for section in sections or []:
            for item in section.get('items') or []:
                _walk_images(item)
                for field in item.get('fields') or []:
                    if isinstance(field, dict):
                        _walk_images(field)
        return dropped

    def _mark_record_dirty(self, *args):
        if self._has_current_record():
            self._record_dirty = True
            self.lbl_save_status.setText('未保存')

    def _image_storage_dir(self, pid, tid, rid):
        validate_experiment_id(pid, '项目 ID')
        validate_experiment_id(tid, '任务 ID')
        validate_experiment_id(rid, '记录 ID')
        root = _resolve_images_root()
        candidate = os.path.join(root, pid, tid, rid)
        path = _resolve_inside_images_dir(candidate, must_exist=False)
        os.makedirs(path, exist_ok=True)
        if not os.path.isdir(path) or os.path.islink(path):
            raise ValueError('图片存储目录创建失败')
        return path

    def _normalize_image_item(self, data):
        if isinstance(data, str):
            data = {'path': data, 'caption': ''}
        if not isinstance(data, dict):
            return None
        src = data.get('path', '')
        caption = data.get('caption', '')
        if not isinstance(src, str) or not isinstance(caption, str):
            return None
        try:
            src = _validate_source_image(src)
        except ValueError as exc:
            logger.warning('拒绝无效截图: %s', exc)
            return None
        pid = self.current_project_id or 'unknown_project'
        tid = self.current_task_id or 'unknown_task'
        rid = self.current_record_id or 'unknown_record'
        storage_dir = self._image_storage_dir(pid, tid, rid)
        # 已经存放在本记录存储目录中的图片直接沿用，避免每次保存都重复复制
        src_abs = os.path.abspath(src)
        if os.path.dirname(src_abs) == os.path.abspath(storage_dir):
            return {
                'path': os.path.relpath(src_abs, _resolve_images_root()),
                'caption': caption,
            }
        base = os.path.basename(src_abs)
        stem, ext = os.path.splitext(base)
        digest = hashlib.md5(
            (src_abs + str(os.path.getmtime(src_abs))).encode('utf-8', 'ignore')
        ).hexdigest()[:8]
        dst = os.path.join(storage_dir, f'{stem}_{digest}{ext}')
        try:
            if src_abs != os.path.abspath(dst):
                shutil.copy2(src_abs, dst)
            dst = _safe_image_path(dst, validate_image=True)
            return {
                'path': os.path.relpath(dst, _resolve_images_root()),
                'caption': caption,
            }
        except Exception as exc:
            logger.warning('复制截图失败: %s', exc)
            return None

    # ==================== 工科报告内置样式模板 - 方案B（全黑/灰军工规范）====================

    # ---- 全局样式常量（修改此处即可全局调整，无需改动业务代码） ----
    _REPORT_STYLES = {
        # ── 页面 ──
        'page_top_margin': Cm(2.5),
        'page_bottom_margin': Cm(2.5),
        'page_left_margin': Cm(2.8),    # 左侧装订预留
        'page_right_margin': Cm(2.5),

        # ── 封面 ──
        'cover_title_font': '黑体',
        'cover_title_size': Pt(22),     # 二号
        'cover_title_color': RGBColor(0x00, 0x00, 0x00),  # 纯黑
        'cover_title_space_before': Pt(240),  # ≈12行间距
        'cover_subtitle_font': '黑体',
        'cover_subtitle_size': Pt(15),   # 小三号
        'cover_subtitle_color': RGBColor(0x66, 0x66, 0x66),  # 深灰
        'cover_subtitle_space_before': Pt(20),
        'cover_info_font': '宋体',
        'cover_info_size': Pt(12),       # 小四
        'cover_info_color': RGBColor(0x99, 0x99, 0x99),  # 浅灰
        'cover_info_space_before': Pt(60),

        # ── 一级标题 H1（项目总章节）黑体四号纯黑 ──
        'h1_font': '黑体',
        'h1_size': Pt(16),
        'h1_color': RGBColor(0x00, 0x00, 0x00),
        'h1_bold': True,
        'h1_space_before': Pt(18),
        'h1_space_after': Pt(12),

        # ── 二级标题 H2（单条记录）黑体小四纯黑 ──
        'h2_font': '黑体',
        'h2_size': Pt(14),
        'h2_color': RGBColor(0x00, 0x00, 0x00),
        'h2_bold': True,
        'h2_space_before': Pt(12),
        'h2_space_after': Pt(6),

        # ── 三级标题 H3（内容/步骤/数据/结论）黑体12pt纯黑 ──
        'h3_font': '黑体',
        'h3_size': Pt(12),
        'h3_color': RGBColor(0x00, 0x00, 0x00),
        'h3_bold': True,
        'h3_space_before': Pt(8),
        'h3_space_after': Pt(4),

        # ── 正文 Body（宋体小四、1.5倍行距、首行缩进2字符） ──
        'body_font': '宋体',
        'body_size': Pt(11),               # 小四
        'body_color': RGBColor(0x00, 0x00, 0x00),
        'body_line_spacing': 1.5,
        'body_first_line_indent': Cm(0.74), # ≈2字符
        'body_space_before': Pt(0),
        'body_space_after': Pt(0),

        # ── 试验基础信息字段（标签加粗、内容常规、无缩进紧凑） ──
        'field_font': '宋体',
        'field_size': Pt(11),
        'field_label_color': RGBColor(0x00, 0x00, 0x00),
        'field_value_color': RGBColor(0x00, 0x00, 0x00),
        'field_space_before': Pt(2),
        'field_space_after': Pt(2),

        # ── 图片题注（小五居中、灰色） ──
        'fig_caption_font': '宋体',
        'fig_caption_size': Pt(9),          # 小五
        'fig_caption_color': RGBColor(0x66, 0x66, 0x66),

        # ── 页眉（小五、居中、中度灰） ──
        'header_font': '宋体',
        'header_size': Pt(9),
        'header_color': RGBColor(0x99, 0x99, 0x99),

        # ── 页脚页码（小五、居中、中度灰） ──
        'footer_font': '宋体',
        'footer_size': Pt(9),
        'footer_color': RGBColor(0x99, 0x99, 0x99),

        # ── 尾注（浅灰小五居中） ──
        'endnote_font': '宋体',
        'endnote_size': Pt(9),
        'endnote_color': RGBColor(0x99, 0x99, 0x99),

        # ── 水印（浅灰色） ──
        'watermark_color': RGBColor(0xcc, 0xcc, 0xcc),
    }

    _IMG_WIDTH_MAP = {'高清': Inches(5.5), '标准': Inches(5.0), '压缩': Inches(4.0)}

    # ---- 内置命名样式创建（批量建立，后续全部引用样式名，无零散硬编码） ----
    @staticmethod
    def _set_cn_font(run, font_name):
        """设置中文字体（兼容WPS+Office）"""
        rPr = run._element.get_or_add_rPr()
        rFonts = rPr.find(qn('w:rFonts'))
        if rFonts is None:
            rFonts = OxmlElement('w:rFonts')
            rPr.insert(0, rFonts)
        rFonts.set(qn('w:eastAsia'), font_name)
        rFonts.set(qn('w:ascii'), 'Arial')
        rFonts.set(qn('w:hAnsi'), 'Arial')

    @staticmethod
    def _create_named_styles(doc):
        """在文档中批量创建预定义命名样式"""
        S = ExpRecorderPanel._REPORT_STYLES
        styles = doc.styles

        # CoverTitle 封面主标题
        s = styles.add_style('CoverTitle', 1)
        s.font.name = S['cover_title_font']
        s.font.size = S['cover_title_size']
        s.font.bold = True
        s.font.color.rgb = S['cover_title_color']
        s.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        s.paragraph_format.space_before = S['cover_title_space_before']
        ExpRecorderPanel._set_font_rpr(s.element, S['cover_title_font'])

        # CoverSubtitle 封面子标题
        s = styles.add_style('CoverSubtitle', 1)
        s.font.name = S['cover_subtitle_font']
        s.font.size = S['cover_subtitle_size']
        s.font.color.rgb = S['cover_subtitle_color']
        s.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        s.paragraph_format.space_before = S['cover_subtitle_space_before']
        ExpRecorderPanel._set_font_rpr(s.element, S['cover_subtitle_font'])

        # CoverInfo 封面附属信息
        s = styles.add_style('CoverInfo', 1)
        s.font.name = S['cover_info_font']
        s.font.size = S['cover_info_size']
        s.font.color.rgb = S['cover_info_color']
        s.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        s.paragraph_format.space_before = S['cover_info_space_before']
        ExpRecorderPanel._set_font_rpr(s.element, S['cover_info_font'])

        # Report_H1 一级标题（Heading1 + outlineLvl=0，D9 导航窗格）
        s = styles.add_style('Report_H1', 1)
        _apply_heading_visual(s, S['h1_font'], S['h1_size'], S['h1_bold'], S['h1_color'],
                              S['h1_space_before'], S['h1_space_after'])
        _set_style_outline_level(s, 0)
        _set_style_based_on(s, 'Heading1')

        # Report_H2 二级标题
        s = styles.add_style('Report_H2', 1)
        _apply_heading_visual(s, S['h2_font'], S['h2_size'], S['h2_bold'], S['h2_color'],
                              S['h2_space_before'], S['h2_space_after'])
        _set_style_outline_level(s, 1)
        _set_style_based_on(s, 'Heading2')

        # Report_H3 三级标题
        s = styles.add_style('Report_H3', 1)
        _apply_heading_visual(s, S['h3_font'], S['h3_size'], S['h3_bold'], S['h3_color'],
                              S['h3_space_before'], S['h3_space_after'])
        _set_style_outline_level(s, 2)
        _set_style_based_on(s, 'Heading3')

        # Report_H4 四级标题（多记录导出步骤层，D9-A）
        s = styles.add_style('Report_H4', 1)
        _apply_heading_visual(s, S['h3_font'], Pt(11), True, S['h3_color'], Pt(6), Pt(4))
        _set_style_outline_level(s, 3)
        _set_style_based_on(s, 'Heading4')

        # Report_Body 正文通用
        s = styles.add_style('Report_Body', 1)
        s.font.name = S['body_font']
        s.font.size = S['body_size']
        s.font.color.rgb = S['body_color']
        s.paragraph_format.first_line_indent = S['body_first_line_indent']
        s.paragraph_format.line_spacing = S['body_line_spacing']
        s.paragraph_format.space_before = S['body_space_before']
        s.paragraph_format.space_after = S['body_space_after']
        ExpRecorderPanel._set_font_rpr(s.element, S['body_font'])

        # Report_Field_Info 试验基础信息
        s = styles.add_style('Report_Field_Info', 1)
        s.font.name = S['field_font']
        s.font.size = S['field_size']
        s.font.color.rgb = S['field_value_color']
        s.paragraph_format.space_before = S['field_space_before']
        s.paragraph_format.space_after = S['field_space_after']
        ExpRecorderPanel._set_font_rpr(s.element, S['field_font'])

        # Report_Image_Caption 图片题注
        s = styles.add_style('Report_Image_Caption', 1)
        s.font.name = S['fig_caption_font']
        s.font.size = S['fig_caption_size']
        s.font.color.rgb = S['fig_caption_color']
        s.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        ExpRecorderPanel._set_font_rpr(s.element, S['fig_caption_font'])

        # Report_Endnote 尾注
        s = styles.add_style('Report_Endnote', 1)
        s.font.name = S['endnote_font']
        s.font.size = S['endnote_size']
        s.font.color.rgb = S['endnote_color']
        s.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        ExpRecorderPanel._set_font_rpr(s.element, S['endnote_font'])

        return {
            'CoverTitle': 'CoverTitle',
            'CoverSubtitle': 'CoverSubtitle',
            'CoverInfo': 'CoverInfo',
            'Report_H1': 'Report_H1',
            'Report_H2': 'Report_H2',
            'Report_H3': 'Report_H3',
            'Report_H4': 'Report_H4',
            'Report_Body': 'Report_Body',
            'Report_Field_Info': 'Report_Field_Info',
            'Report_Image_Caption': 'Report_Image_Caption',
            'Report_Endnote': 'Report_Endnote',
        }

    @staticmethod
    def _set_font_rpr(style_element, font_name):
        """为样式element设置中文字体rPr"""
        rPr = style_element.find(qn('w:rPr'))
        if rPr is None:
            rPr = OxmlElement('w:rPr')
            style_element.insert(0, rPr)
        rFonts = rPr.find(qn('w:rFonts'))
        if rFonts is None:
            rFonts = OxmlElement('w:rFonts')
            rPr.insert(0, rFonts)
        rFonts.set(qn('w:eastAsia'), font_name)
        rFonts.set(qn('w:ascii'), 'Arial')
        rFonts.set(qn('w:hAnsi'), 'Arial')

    # ---- 导出内容生成方法（全部调用命名样式，无零散硬编码） ----

    # ---- 导出辅助 ----

    def _show_tree_context_menu(self, pos):
        """显示树右键菜单"""
        item = self.tree_projects.itemAt(pos)
        if item:
            self.tree_projects.setCurrentItem(item)
            self.tree_context_menu.exec_(self.tree_projects.mapToGlobal(pos))

    def _show_export_menu(self):
        """显示导出下拉菜单"""
        self.export_menu.exec_(self.btn_export_word.mapToGlobal(
            self.btn_export_word.rect().bottomLeft()))

    def _export_tree_selected(self, level):
        """从树右键菜单触发导出"""
        current = self.tree_projects.currentItem()
        if not current:
            QMessageBox.information(self, '提示', '请在左侧选择要导出的项目/任务/记录')
            return
        data = current.data(Qt.UserRole)
        if not data:
            return

        if level == 'record' and data[0] == 'record':
            _, pid, tid, rid = data
            # ER-04: 不调 _load_record，直接从 self.projects 取数据导出
            self._export_to_word('record', pid, tid, rid)
        elif level == 'task' and data[0] == 'task':
            _, pid, tid = data
            self._export_to_word('task', pid, tid)
        elif level == 'project' and data[0] == 'project':
            pid = data[1]
            self._export_to_word('project', pid)
        elif data[0] in ('record', 'task', 'project') and data[0] != level:
            QMessageBox.information(self, '提示', f'请选择对应的层级：\n当前选中的是{data[0]}，但您点击了{level}')
        else:
            QMessageBox.information(self, '提示', '请先在左侧选择对应的项目/任务/记录')


    # ==================== 数据持久化 ====================

    def _save_data(self):
        """保存数据到本地JSON文件。ER-01: 返回 (ok, error)。"""
        if self.__dict__.get('_data_load_blocked', False):
            return False, '试验数据文件尚未成功隔离，禁止覆盖'
        try:
            projects = _normalize_projects_payload(self.projects)
        except ValueError as exc:
            logger.error('试验数据 Schema 校验失败: %s', exc)
            return False, f'Schema 校验失败: {exc}'
        payload = {
            'schema_version': EXPERIMENTS_SCHEMA_VERSION,
            'projects': projects,
        }
        filepath = os.path.join(DATA_DIR, 'experiments.json')
        temporary_path = ''
        try:
            backup_status = _backup_valid_json(
                filepath, _normalize_projects_payload
            )
            if backup_status is False:
                if (
                    _quarantine_corrupt_file(filepath) is None
                    and os.path.lexists(filepath)
                ):
                    self._data_load_blocked = True
                    return False, '无法隔离损坏的试验数据文件'
            os.makedirs(DATA_DIR, exist_ok=True)
            descriptor, temporary_path = tempfile.mkstemp(
                prefix=f'.{os.path.basename(filepath)}.',
                suffix='.tmp',
                dir=DATA_DIR,
            )
            with os.fdopen(descriptor, 'w', encoding='utf-8') as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporary_path, filepath)
            return True, ''
        except Exception as e:
            logger.error(f'保存数据失败: {safe_exception_message(e)}')
            if temporary_path and os.path.exists(temporary_path):
                try:
                    os.remove(temporary_path)
                except OSError:
                    pass
            return False, safe_exception_message(e)

    def _load_data(self):
        """从本地JSON文件加载数据；失败时隔离损坏文件并保留内存数据"""
        filepath = os.path.join(DATA_DIR, 'experiments.json')
        if os.path.lexists(filepath):
            try:
                projects = _read_json_with_limits(
                    filepath, _normalize_projects_payload
                )
            except Exception as exc:
                quarantined = _quarantine_corrupt_file(filepath)
                blocked = quarantined is None and os.path.lexists(filepath)
                self._data_load_blocked = blocked
                logger.error(
                    '加载试验数据失败（%s），已保留当前内存数据',
                    type(exc).__name__,
                )
                if not isinstance(self.__dict__.get('projects'), dict):
                    self.projects = {}
                # ER-05: 加载失败红色常驻横幅
                self._show_load_failure_banner(quarantined)
            else:
                self._data_load_blocked = False
                self.projects = projects
                logger.info(f'已加载试验数据 ({len(self.projects)} 个项目)')
        else:
            self._data_load_blocked = False
            if not isinstance(self.__dict__.get('projects'), dict):
                self.projects = {}

    def _show_load_failure_banner(self, quarantined_path):
        """ER-05: 顶部红色常驻横幅提示加载失败。"""
        if self.__dict__.get('_load_failure_banner'):
            return
        try:
            from PyQt5.QtWidgets import QLabel, QHBoxLayout, QPushButton
            from PyQt5.QtCore import QUrl
            from PyQt5.QtGui import QDesktopServices
            from .logger import LOG_DIR
            banner = QWidget()
            banner.setObjectName('errorBanner')
            layout = QHBoxLayout(banner)
            layout.setContentsMargins(8, 4, 8, 4)
            backup_name = os.path.basename(quarantined_path) if quarantined_path else '(未能隔离)'
            msg = QLabel(f'试验数据加载失败，原文件已备份为 `{backup_name}`，当前列表为空。')
            set_text_tone(msg, 'danger')
            layout.addWidget(msg, 1)
            btn_dir = QPushButton('打开数据目录')
            set_button_icon(btn_dir, 'open')
            btn_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(LOG_DIR)))
            layout.addWidget(btn_dir)
            btn_close = QPushButton('✕')
            btn_close.setFixedWidth(28)
            btn_close.clicked.connect(banner.hide)
            layout.addWidget(btn_close)
            parent_layout = self.layout()
            if parent_layout is not None:
                parent_layout.insertWidget(0, banner)
            self._load_failure_banner = banner
        except Exception as exc:
            # 横幅只是提示手段，创建失败不能影响数据加载主流程；但必须留痕
            logger.warning(
                '创建「试验数据加载失败」横幅失败：%s', type(exc).__name__
            )
            pass

    def statusBar(self):
        parent = self.parent()
        while parent is not None:
            if hasattr(parent, 'statusBar'):
                return parent.statusBar()
            parent = parent.parent()
        return None


# ---- Word 标题大纲辅助（模块级，供 _create_named_styles 调用） ----

def _apply_heading_visual(style, font_name, size, bold, color, space_before, space_after):
    """标题视觉（沿用 _REPORT_STYLES 字体规范）。"""
    style.font.name = font_name
    style.font.size = size
    style.font.bold = bold
    style.font.color.rgb = color
    style.paragraph_format.space_before = space_before
    style.paragraph_format.space_after = space_after
    if qn is not None:
        ExpRecorderPanel._set_font_rpr(style.element, font_name)


def _set_style_outline_level(style, level: int):
    """写入 w:outlineLvl，使 Word 导航窗格识别自定义标题样式（D9 硬需求）。"""
    if qn is None or OxmlElement is None:
        return
    element = style.element
    pPr = element.find(qn('w:pPr'))
    if pPr is None:
        pPr = OxmlElement('w:pPr')
        rPr = element.find(qn('w:rPr'))
        if rPr is not None:
            rPr.addprevious(pPr)
        else:
            element.append(pPr)
    outline = pPr.find(qn('w:outlineLvl'))
    if outline is None:
        outline = OxmlElement('w:outlineLvl')
        pPr.insert(0, outline)
    outline.set(qn('w:val'), str(int(level)))


def _set_style_based_on(style, style_id: str):
    """基于内置 Heading N，继承导航/目录行为。"""
    if qn is None or OxmlElement is None:
        return
    element = style.element
    for existing in element.findall(qn('w:basedOn')):
        element.remove(existing)
    based = OxmlElement('w:basedOn')
    based.set(qn('w:val'), style_id)
    name_el = element.find(qn('w:name'))
    if name_el is not None:
        name_el.addnext(based)
    else:
        element.insert(0, based)
