"""Experiment record schema validation and normalization."""
import copy

from . import exp_recorder as _context
from .experiment_images import _normalize_image_reference
from .schemas import ProjectRecord, migrate_schema, PROJECT_RECORD_SCHEMA_VERSION

def validate_experiment_id(value, field_name='ID'):
    """Validate identifiers used as path and JSON mapping keys."""
    if not isinstance(value, str) or not _context.EXPERIMENT_ID_PATTERN.fullmatch(value):
        raise ValueError(f'{field_name} 只能包含字母、数字、下划线或连字符')
    return value
def _normalize_text_fields(record, fields):
    for field in fields:
        if field in record and not isinstance(record[field], str):
            raise ValueError(f'记录字段 {field} 必须是字符串')
def _normalize_template_ref(ref):
    if ref is None:
        return None
    if not isinstance(ref, dict):
        raise ValueError('template_ref 必须是对象或 null')
    out = copy.deepcopy(ref)
    if 'id' in out:
        validate_experiment_id(out['id'], '模板 ID')
    out['name'] = str(out.get('name') or '')
    version = out.get('version', 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError('template_ref.version 必须是 ≥1 的整数')
    out['version'] = version
    return out
def _normalize_trial_time(trial):
    if trial is None:
        return None
    if not isinstance(trial, dict):
        raise ValueError('trial_time 必须是对象或 null')
    out = {}
    for key in ('start', 'end'):
        value = trial.get(key)
        if value is not None and not isinstance(value, str):
            raise ValueError(f'trial_time.{key} 必须是字符串或 null')
        out[key] = value
    return out
def _normalize_sections(sections):
    if sections is None:
        return None
    if not isinstance(sections, list):
        raise ValueError('记录 sections 必须是数组')
    # 结构深校验交给 experiment_templates.normalize_section（延迟导入避免环）
    from .experiment_templates import _normalize_section
    return [_normalize_section(s) for s in sections]
def _normalize_record(record):
    if not isinstance(record, dict):
        raise ValueError('记录必须是 JSON 对象')
    _normalize_text_fields(
        record,
        (
            'title', 'date', 'personnel', 'location', 'template',
            'conditions', 'content', 'conclusion', 'data', 'created', 'updated',
        ),
    )
    if 'steps' in record and not isinstance(record['steps'], list):
        raise ValueError('记录 steps 必须是数组')
    for step in record.get('steps', []):
        if not isinstance(step, dict):
            raise ValueError('试验步骤必须是 JSON 对象')
        _normalize_text_fields(step, ('title', 'desc', 'data'))
        if 'images' in step and not isinstance(step['images'], list):
            raise ValueError('步骤 images 必须是数组')
        if 'images' in step:
            step['images'] = [
                _normalize_image_reference(image) for image in step['images']
            ]
    if 'images' in record:
        if not isinstance(record['images'], list):
            raise ValueError('记录 images 必须是数组')
        record['images'] = [_normalize_image_reference(image) for image in record['images']]
    if 'template_ref' in record:
        record['template_ref'] = _normalize_template_ref(record['template_ref'])
    if 'trial_time' in record:
        record['trial_time'] = _normalize_trial_time(record['trial_time'])
    if 'sections' in record:
        record['sections'] = _normalize_sections(record['sections'])
    return record
def _normalize_projects_payload(payload):
    document = migrate_schema(
        payload, 'project_record', target_version=PROJECT_RECORD_SCHEMA_VERSION
    )
    if set(document) != _context.EXPERIMENTS_SCHEMA_KEYS:
        raise ValueError('试验数据 Schema 字段不完整')
    projects = document.get('projects')
    if not isinstance(projects, dict):
        raise ValueError('projects 必须是 JSON 对象')
    normalized = copy.deepcopy(projects)
    for project_id, project in normalized.items():
        validate_experiment_id(project_id, '项目 ID')
        if not isinstance(project, dict):
            raise ValueError('项目必须是 JSON 对象')
        ProjectRecord.from_dict(project_id, project)
        if 'name' in project and not isinstance(project['name'], str):
            raise ValueError('项目 name 必须是字符串')
        if 'description' in project and not isinstance(project['description'], str):
            raise ValueError('项目 description 必须是字符串')
        if 'tasks' in project and not isinstance(project['tasks'], dict):
            raise ValueError('项目 tasks 必须是 JSON 对象')
        tasks = project.get('tasks', {})
        for task_id, task in tasks.items():
            validate_experiment_id(task_id, '任务 ID')
            if not isinstance(task, dict):
                raise ValueError('任务必须是 JSON 对象')
            if 'name' in task and not isinstance(task['name'], str):
                raise ValueError('任务 name 必须是字符串')
            if 'records' in task and not isinstance(task['records'], dict):
                raise ValueError('任务 records 必须是 JSON 对象')
            records = task.get('records', {})
            for record_id, record in records.items():
                validate_experiment_id(record_id, '记录 ID')
                _normalize_record(record)
    return normalized
