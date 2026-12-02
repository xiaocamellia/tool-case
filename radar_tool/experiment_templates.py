"""试验记录模板库：schema 校验、JSON 持久化、内置种子、实例化快照。

存储：`get_user_data_dir('试验数据')/templates.json`（与 experiments.json 平级）。
安全：复用 experiment_storage 的限额 / 损坏隔离 / .bak / 原子写模式。
"""
from __future__ import annotations

import copy
import datetime
import hashlib
import json
import os
import re
import tempfile
from typing import Dict, List, Optional

from . import exp_recorder as _context
from .experiment_storage import (
    _backup_valid_json,
    _quarantine_corrupt_file,
    _read_json_with_limits,
)
from .logger import get_logger

logger = get_logger('experiment_templates')

TEMPLATES_SCHEMA_VERSION = 1
TEMPLATES_SCHEMA_KEYS = {'schema_version', 'templates'}
TEMPLATE_ID_PATTERN = re.compile(r'[A-Za-z0-9_-]{1,128}')

# 条目类型白名单（MVP）
ITEM_TYPES = frozenset({
    'text', 'number', 'date', 'select', 'checklist',
    'images', 'step', 'timestamp',
})
SECTION_KINDS = frozenset({'report', 'steps', 'meta_only'})
TIME_MODES = frozenset({
    'none', 'manual', 'on_complete', 'on_open',
    'trial_start', 'trial_end',
})

# 与 exp_recorder 保持一致的 JSON 上限（避免循环导入时再取常量）
MAX_JSON_FILE_SIZE = 10 * 1024 * 1024
MAX_JSON_NESTING_DEPTH = 64


def _now_iso() -> str:
    return datetime.datetime.now().isoformat()


def templates_filepath(data_dir: Optional[str] = None) -> str:
    base = data_dir or _context.DATA_DIR
    return os.path.join(base, 'templates.json')


def validate_template_id(value, field_name: str = '模板 ID') -> str:
    if not isinstance(value, str) or not TEMPLATE_ID_PATTERN.fullmatch(value):
        raise ValueError(f'{field_name} 只能包含字母、数字、下划线或连字符')
    return value


def _normalize_time(time_obj) -> Optional[dict]:
    if time_obj is None:
        return None
    if not isinstance(time_obj, dict):
        raise ValueError('time 必须是对象或 null')
    mode = time_obj.get('mode', 'none')
    if mode not in TIME_MODES:
        raise ValueError(f'不支持的时间 mode: {mode}')
    value = time_obj.get('value')
    if value is not None and not isinstance(value, str):
        raise ValueError('time.value 必须是字符串或 null')
    source = time_obj.get('source')
    if source is not None and source not in ('manual', 'auto'):
        raise ValueError('time.source 必须是 manual/auto 或 null')
    return {
        'mode': mode,
        'label': str(time_obj.get('label') or ''),
        'value': value,
        'source': source,
        'granularity': str(time_obj.get('granularity') or 'second'),
    }


def _normalize_item(item: dict) -> dict:
    if not isinstance(item, dict):
        raise ValueError('条目必须是 JSON 对象')
    item_id = item.get('id')
    if not isinstance(item_id, str) or not item_id:
        raise ValueError('条目缺少 id')
    item_type = item.get('type', 'text')
    if item_type not in ITEM_TYPES:
        raise ValueError(f'不支持的条目类型: {item_type}')
    label = item.get('label', '')
    if not isinstance(label, str):
        raise ValueError('条目 label 必须是字符串')
    normalized = copy.deepcopy(item)
    normalized['type'] = item_type
    normalized['label'] = label
    normalized['time'] = _normalize_time(item.get('time'))
    if 'options' in normalized and normalized['options'] is not None:
        if not isinstance(normalized['options'], list):
            raise ValueError('options 必须是数组')
        normalized['options'] = [str(x) for x in normalized['options']]
    if 'images' in normalized and normalized['images'] is not None:
        from .experiment_images import _normalize_image_reference
        if not isinstance(normalized['images'], list):
            raise ValueError('images 必须是数组')
        normalized['images'] = [
            _normalize_image_reference(img) for img in normalized['images']
        ]
    if 'fields' in normalized and normalized['fields'] is not None:
        if not isinstance(normalized['fields'], list):
            raise ValueError('fields 必须是数组')
        fields = []
        for field in normalized['fields']:
            if not isinstance(field, dict):
                raise ValueError('子字段必须是对象')
            field = copy.deepcopy(field)
            field['time'] = _normalize_time(field.get('time'))
            fields.append(field)
        normalized['fields'] = fields
    if 'data' in normalized and normalized['data'] is not None:
        if not isinstance(normalized['data'], str):
            raise ValueError('条目 data 必须是字符串')
    return normalized


def _normalize_section(section: dict) -> dict:
    if not isinstance(section, dict):
        raise ValueError('章节必须是 JSON 对象')
    section_id = section.get('id')
    if not isinstance(section_id, str) or not section_id:
        raise ValueError('章节缺少 id')
    kind = section.get('kind', 'report')
    if kind not in SECTION_KINDS:
        raise ValueError(f'不支持的章节 kind: {kind}')
    title = section.get('title', '')
    if not isinstance(title, str):
        raise ValueError('章节 title 必须是字符串')
    items = section.get('items', [])
    if not isinstance(items, list):
        raise ValueError('章节 items 必须是数组')
    return {
        'id': section_id,
        'title': title,
        'kind': kind,
        'items': [_normalize_item(item) for item in items],
    }


def normalize_template(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError('模板必须是 JSON 对象')
    template_id = validate_template_id(payload.get('id', ''), '模板 ID')
    name = payload.get('name', '')
    if not isinstance(name, str) or not name.strip():
        raise ValueError('模板 name 不能为空')
    sections = payload.get('sections', [])
    if not isinstance(sections, list):
        raise ValueError('模板 sections 必须是数组')
    meta_fields = payload.get('meta_fields', [])
    if not isinstance(meta_fields, list):
        raise ValueError('模板 meta_fields 必须是数组')
    version = payload.get('version', 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError('模板 version 必须是 ≥1 的整数')
    normalized = copy.deepcopy(payload)
    normalized['id'] = template_id
    normalized['name'] = name.strip()
    normalized['version'] = version
    normalized['type'] = str(payload.get('type') or 'custom')
    normalized['category'] = str(payload.get('category') or '通用')
    normalized['description'] = str(payload.get('description') or '')
    normalized['builtin'] = bool(payload.get('builtin', False))
    normalized['status'] = str(payload.get('status') or 'active')
    if normalized['status'] not in ('active', 'archived'):
        raise ValueError('模板 status 必须是 active/archived')
    normalized['created_at'] = str(payload.get('created_at') or _now_iso())
    normalized['updated_at'] = str(payload.get('updated_at') or _now_iso())
    normalized['sections'] = [_normalize_section(s) for s in sections]
    # meta_fields 轻量校验
    meta = []
    for field in meta_fields:
        if not isinstance(field, dict):
            raise ValueError('meta_field 必须是对象')
        field = copy.deepcopy(field)
        if not isinstance(field.get('key'), str) or not field['key']:
            raise ValueError('meta_field 缺少 key')
        field['label'] = str(field.get('label') or field['key'])
        field['type'] = str(field.get('type') or 'text')
        field['time'] = _normalize_time(field.get('time'))
        meta.append(field)
    normalized['meta_fields'] = meta
    time_policy = payload.get('time_policy') or {}
    if not isinstance(time_policy, dict):
        raise ValueError('time_policy 必须是对象')
    normalized['time_policy'] = {
        'start': str(time_policy.get('start') or 'manual'),
        'end': str(time_policy.get('end') or 'manual'),
    }
    return normalized


def normalize_templates_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise ValueError('模板库必须是 JSON 对象')
    if set(payload) != TEMPLATES_SCHEMA_KEYS:
        # 允许缺省 schema_version 时按 v1 包装
        if set(payload) == {'templates'}:
            payload = {'schema_version': TEMPLATES_SCHEMA_VERSION, 'templates': payload['templates']}
        else:
            raise ValueError('模板库 Schema 字段不完整')
    version = payload.get('schema_version')
    if version != TEMPLATES_SCHEMA_VERSION:
        raise ValueError(f'不支持的模板库 schema_version: {version}')
    templates = payload.get('templates')
    if not isinstance(templates, dict):
        raise ValueError('templates 必须是 JSON 对象')
    normalized = {}
    for tid, tpl in templates.items():
        validate_template_id(tid, '模板 ID')
        if not isinstance(tpl, dict):
            raise ValueError('模板必须是 JSON 对象')
        if tpl.get('id') != tid:
            tpl = dict(tpl)
            tpl['id'] = tid
        normalized[tid] = normalize_template(tpl)
    return {'schema_version': TEMPLATES_SCHEMA_VERSION, 'templates': normalized}


def load_templates(data_dir: Optional[str] = None) -> Dict[str, dict]:
    """加载模板库；文件不存在返回空 dict；损坏则隔离并返回空 dict。"""
    filepath = templates_filepath(data_dir)
    if not os.path.lexists(filepath):
        return {}
    try:
        document = _read_json_with_limits(filepath, normalize_templates_payload)
    except Exception as exc:
        quarantined = _quarantine_corrupt_file(filepath)
        logger.error('加载模板库失败（%s），已隔离: %s', type(exc).__name__, quarantined)
        return {}
    return document.get('templates', {})


def save_templates(
    templates: Dict[str, dict],
    data_dir: Optional[str] = None,
) -> tuple[bool, str]:
    """原子保存模板库。返回 (ok, error)。"""
    filepath = templates_filepath(data_dir)
    try:
        normalized_map = {}
        for tid, tpl in templates.items():
            validate_template_id(tid, '模板 ID')
            tpl = dict(tpl)
            tpl['id'] = tid
            normalized_map[tid] = normalize_template(tpl)
        document = {
            'schema_version': TEMPLATES_SCHEMA_VERSION,
            'templates': normalized_map,
        }
        # 写前自检
        normalize_templates_payload(document)
    except (ValueError, TypeError) as exc:
        logger.error('模板库 Schema 校验失败: %s', exc)
        return False, f'Schema 校验失败: {exc}'

    temporary_path = ''
    try:
        backup_status = _backup_valid_json(filepath, normalize_templates_payload)
        if backup_status is False:
            if _quarantine_corrupt_file(filepath) is None and os.path.lexists(filepath):
                return False, '无法隔离损坏的模板库文件'
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        descriptor, temporary_path = tempfile.mkstemp(
            prefix=f'.{os.path.basename(filepath)}.',
            suffix='.tmp',
            dir=os.path.dirname(os.path.abspath(filepath)) or '.',
        )
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            json.dump(document, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, filepath)
        return True, ''
    except Exception as exc:
        logger.error('保存模板库失败: %s', type(exc).__name__)
        if temporary_path and os.path.exists(temporary_path):
            try:
                os.remove(temporary_path)
            except OSError:
                pass
        return False, str(exc)


# ---------------------------------------------------------------------------
# 内置种子（MVP：general + flight_field）
# ---------------------------------------------------------------------------

def _seed_general() -> dict:
    now = _now_iso()
    return {
        'id': 'tpl_general',
        'name': '通用试验记录',
        'type': 'general',
        'category': '通用',
        'description': '通用结构化试验：内容 / 步骤 / 数据 / 结论',
        'version': 1,
        'builtin': True,
        'status': 'active',
        'created_at': now,
        'updated_at': now,
        'meta_fields': [
            {'key': 'date', 'label': '试验日期', 'type': 'date', 'required': True, 'time': None},
            {'key': 'personnel', 'label': '试验人员', 'type': 'text', 'required': False, 'time': None},
            {'key': 'location', 'label': '试验地点', 'type': 'text', 'required': False, 'time': None},
            {'key': 'conditions', 'label': '环境条件', 'type': 'text', 'required': False, 'time': None},
        ],
        'time_policy': {'start': 'manual', 'end': 'manual'},
        'sections': [
            {
                'id': 'sec_content',
                'title': '一、试验内容',
                'kind': 'report',
                'items': [{
                    'id': 'it_purpose',
                    'label': '试验目的与内容',
                    'type': 'text',
                    'multiline': True,
                    'required': False,
                    'placeholder': '描述试验目的、测试项目、配置信息等…',
                    'time': {'mode': 'none', 'label': '', 'value': None, 'source': None},
                }],
            },
            {
                'id': 'sec_steps',
                'title': '二、试验步骤',
                'kind': 'steps',
                'items': [{
                    'id': 'it_step_default',
                    'label': '步骤',
                    'type': 'step',
                    'desc': '',
                    'data': '',
                    'images': [],
                    'fields': [],
                    'required': False,
                    'time': {'mode': 'manual', 'label': '操作时间', 'value': None, 'source': None},
                }],
            },
            {
                'id': 'sec_data',
                'title': '三、数据记录',
                'kind': 'report',
                'items': [{
                    'id': 'it_data',
                    'label': '测试数据',
                    'type': 'text',
                    'multiline': True,
                    'required': False,
                    'placeholder': '可粘贴表格数据…',
                    'time': {'mode': 'none', 'label': '', 'value': None, 'source': None},
                }],
            },
            {
                'id': 'sec_conclusion',
                'title': '四、结论与问题',
                'kind': 'report',
                'items': [{
                    'id': 'it_conclusion',
                    'label': '结论',
                    'type': 'text',
                    'multiline': True,
                    'required': False,
                    'placeholder': '试验结论、问题汇总、后续计划…',
                    'time': {'mode': 'none', 'label': '', 'value': None, 'source': None},
                }],
            },
        ],
    }


def _seed_flight_field() -> dict:
    now = _now_iso()
    return {
        'id': 'tpl_flight_field',
        'name': '挂飞试验记录',
        'type': 'flight_field',
        'category': '外场',
        'description': '外场/机载挂飞：航前准备 → 挂飞执行 → 数据回收',
        'version': 1,
        'builtin': True,
        'status': 'active',
        'created_at': now,
        'updated_at': now,
        'meta_fields': [
            {'key': 'date', 'label': '试验日期', 'type': 'date', 'required': True, 'time': None},
            {'key': 'personnel', 'label': '试验人员', 'type': 'text', 'required': False, 'time': None},
            {'key': 'location', 'label': '试验地点', 'type': 'text', 'required': False, 'time': None},
            {'key': 'conditions', 'label': '天气/环境', 'type': 'text', 'required': False, 'time': None},
        ],
        'time_policy': {'start': 'manual', 'end': 'manual'},
        'sections': [
            {
                'id': 'sec_prep',
                'title': '一、航前准备',
                'kind': 'report',
                'items': [
                    {
                        'id': 'it_weather',
                        'label': '环境与天气',
                        'type': 'text',
                        'multiline': True,
                        'required': False,
                        'placeholder': '风速/能见度/温度…',
                        'time': {'mode': 'manual', 'label': '记录时刻', 'value': None, 'source': None},
                    },
                    {
                        'id': 'it_checklist',
                        'label': '检查项确认',
                        'type': 'checklist',
                        'options': ['供电', '链路', '时统', '记录仪'],
                        'required': False,
                        'time': {'mode': 'on_complete', 'label': '完成时刻', 'value': None, 'source': None},
                    },
                    {
                        'id': 'it_prep_photo',
                        'label': '现场照片',
                        'type': 'images',
                        'required': False,
                        'time': {'mode': 'none', 'label': '', 'value': None, 'source': None},
                    },
                ],
            },
            {
                'id': 'sec_flight',
                'title': '二、挂飞执行',
                'kind': 'steps',
                'items': [
                    {
                        'id': 'it_route',
                        'label': '起飞与航线建立',
                        'type': 'step',
                        'desc': '',
                        'data': '',
                        'images': [],
                        'fields': [
                            {
                                'key': 'route',
                                'label': '航线',
                                'type': 'text',
                                'unit': '',
                                'value': '',
                                'time': None,
                            },
                            {
                                'key': 'alt',
                                'label': '高度',
                                'type': 'number',
                                'unit': 'm',
                                'value': None,
                                'time': {
                                    'mode': 'on_complete',
                                    'label': '到位时刻',
                                    'value': None,
                                    'source': None,
                                },
                            },
                        ],
                        'required': False,
                        'time': {'mode': 'manual', 'label': '试验时刻', 'value': None, 'source': None},
                    },
                    {
                        'id': 'it_track',
                        'label': '目标进入与跟踪',
                        'type': 'step',
                        'desc': '',
                        'data': '',
                        'images': [],
                        'fields': [],
                        'required': False,
                        'time': {'mode': 'manual', 'label': '试验时刻', 'value': None, 'source': None},
                    },
                    {
                        'id': 'it_record_on',
                        'label': '数据记录开启/关闭',
                        'type': 'step',
                        'desc': '',
                        'data': '',
                        'images': [],
                        'fields': [],
                        'required': False,
                        'time': {'mode': 'manual', 'label': '试验时刻', 'value': None, 'source': None},
                    },
                ],
            },
            {
                'id': 'sec_recover',
                'title': '三、飞行数据回收',
                'kind': 'report',
                'items': [
                    {
                        'id': 'it_sortie',
                        'label': '航次/架次号',
                        'type': 'text',
                        'required': False,
                        'time': None,
                    },
                    {
                        'id': 'it完整性',
                        'label': '数据完整性',
                        'type': 'checklist',
                        'options': ['原始数据', '落盘校验', '时间对齐'],
                        'required': False,
                        'time': {'mode': 'on_complete', 'label': '完成时刻', 'value': None, 'source': None},
                    },
                    {
                        'id': 'it_anomaly',
                        'label': '异常现象',
                        'type': 'text',
                        'multiline': True,
                        'required': False,
                        'time': None,
                    },
                ],
            },
            {
                'id': 'sec_conclusion',
                'title': '四、结论',
                'kind': 'report',
                'items': [{
                    'id': 'it_conclusion',
                    'label': '结论与问题',
                    'type': 'text',
                    'multiline': True,
                    'required': False,
                    'time': None,
                }],
            },
        ],
    }


def get_seed_templates() -> List[dict]:
    """MVP 种子：general + flight_field（D3）。"""
    return [_seed_general(), _seed_flight_field()]


def seed_templates_if_missing(data_dir: Optional[str] = None) -> bool:
    """templates.json 不存在时写入种子。返回是否执行了播种。"""
    filepath = templates_filepath(data_dir)
    if os.path.lexists(filepath):
        return False
    templates = {}
    for tpl in get_seed_templates():
        templates[tpl['id']] = tpl
    ok, err = save_templates(templates, data_dir=data_dir)
    if not ok:
        logger.warning('种子模板写入失败: %s', err)
        return False
    logger.info('已播种 %d 个内置试验模板', len(templates))
    return True


def restore_builtin_templates(data_dir: Optional[str] = None) -> tuple[bool, str]:
    """恢复内置种子（同 id 覆盖为 builtin 副本；D7 语义预留）。"""
    templates = load_templates(data_dir)
    for tpl in get_seed_templates():
        templates[tpl['id']] = tpl
    return save_templates(templates, data_dir=data_dir)


# ---------------------------------------------------------------------------
# 实例化（D2 快照）
# ---------------------------------------------------------------------------

def _reset_item_values(item: dict) -> dict:
    item = copy.deepcopy(item)
    item_type = item.get('type', 'text')
    if item_type in ('text', 'date', 'select'):
        item['value'] = ''
    elif item_type == 'number':
        item['value'] = None
    elif item_type == 'checklist':
        item['value'] = []
    elif item_type == 'images':
        item['images'] = []
    elif item_type == 'step':
        item['desc'] = ''
        item['data'] = ''
        item['images'] = []
        for field in item.get('fields') or []:
            ftype = field.get('type', 'text')
            field['value'] = '' if ftype in ('text', 'date', 'select') else (
                [] if ftype == 'checklist' else None
            )
            if field.get('time'):
                field['time'] = dict(field['time'])
                field['time']['value'] = None
                field['time']['source'] = None
    if item.get('time'):
        item['time'] = dict(item['time'])
        item['time']['value'] = None
        item['time']['source'] = None
    return item


def mirror_steps_from_sections(sections: List[dict]) -> List[dict]:
    """D4：由 sections 中 step 条目镜像出兼容 steps 数组。"""
    steps: List[dict] = []
    if not isinstance(sections, list):
        return steps
    for section in sections:
        if not isinstance(section, dict):
            continue
        for item in section.get('items') or []:
            if not isinstance(item, dict):
                continue
            if item.get('type') != 'step':
                continue
            desc = item.get('desc')
            if not desc and isinstance(item.get('value'), str):
                desc = item['value']
            steps.append({
                'title': str(item.get('label') or ''),
                'desc': str(desc or ''),
                'data': str(item.get('data') or ''),
                'images': copy.deepcopy(item.get('images') or []),
            })
    return steps


def instantiate_template(template: dict) -> dict:
    """从模板生成记录骨架（深拷贝，不共享引用）。返回可写入 record 的字段 dict。"""
    tpl = normalize_template(template)
    sections = []
    for section in tpl['sections']:
        section = copy.deepcopy(section)
        section['items'] = [_reset_item_values(item) for item in section['items']]
        sections.append(section)
    return {
        'template': tpl['name'],
        'template_ref': {
            'id': tpl['id'],
            'version': tpl['version'],
            'name': tpl['name'],
        },
        'sections': sections,
        'trial_time': {'start': None, 'end': None},
        'steps': mirror_steps_from_sections(sections),
        'content': '',
        'conclusion': '',
        'date': datetime.date.today().isoformat(),
        'personnel': '',
        'location': '',
        'conditions': '',
    }


def blank_record_skeleton() -> dict:
    """空白记录（无模板结构），与旧 _new_record 初始值对齐。"""
    return {
        'template': '通用试验记录',
        'template_ref': None,
        'sections': None,
        'trial_time': None,
        'steps': [],
        'content': '',
        'conclusion': '',
        'date': datetime.date.today().isoformat(),
        'personnel': '',
        'location': '',
        'conditions': '',
    }


def new_record_id(title: str) -> str:
    raw = f'{title}{datetime.datetime.now()}'
    return hashlib.md5(raw.encode('utf-8', 'ignore')).hexdigest()[:8]


def list_active_templates(data_dir: Optional[str] = None) -> List[dict]:
    templates = load_templates(data_dir)
    active = [t for t in templates.values() if t.get('status') == 'active']
    active.sort(key=lambda t: (not t.get('builtin'), t.get('category', ''), t.get('name', '')))
    return active
