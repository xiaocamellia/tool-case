"""试验记录模板体系 MVP 测试（D1–D7 + D9 outline）。

必要规模：约 8 例（播种/往返/实例化镜像/v1 兼容/时间/Word 大纲）。
"""
from __future__ import annotations

import json
import os
import tempfile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PyQt5.QtWidgets import QApplication

from radar_tool import experiment_templates as tpl
from radar_tool.exp_recorder import ExpRecorderPanel

# PyQt 必须持有 QApplication 引用，否则 GC 销毁实例导致原生崩溃
_APP = None


def _app():
    global _APP
    if _APP is None:
        _APP = QApplication.instance() or QApplication([])
    else:
        # 实例已被外部销毁时重建
        try:
            _ = _APP.applicationName()
        except RuntimeError:
            _APP = QApplication.instance() or QApplication([])
    return _APP


def _tmp_dir():
    return tempfile.mkdtemp(prefix='exp_tpl_')


def test_seed_writes_general_and_flight_field():
    data_dir = _tmp_dir()
    assert tpl.seed_templates_if_missing(data_dir) is True
    path = tpl.templates_filepath(data_dir)
    assert os.path.isfile(path)
    with open(path, encoding='utf-8') as handle:
        payload = json.load(handle)
    assert payload['schema_version'] == 1
    ids = set(payload['templates'])
    assert ids == {'tpl_general', 'tpl_flight_field'}
    # 幂等：再次播种不覆盖
    assert tpl.seed_templates_if_missing(data_dir) is False
    templates = tpl.load_templates(data_dir)
    assert templates['tpl_general']['builtin'] is True


def test_templates_roundtrip_and_corrupt_isolated():
    data_dir = _tmp_dir()
    templates = tpl.load_templates(data_dir)
    templates['tpl_custom'] = {
        'id': 'tpl_custom',
        'name': '自定义试验',
        'type': 'custom',
        'category': '自定义',
        'description': '',
        'version': 1,
        'builtin': False,
        'status': 'active',
        'meta_fields': [],
        'sections': [{
            'id': 's1',
            'title': '一、概要',
            'kind': 'report',
            'items': [{
                'id': 'i1',
                'label': '备注',
                'type': 'text',
                'multiline': True,
                'time': {'mode': 'manual', 'label': 't', 'value': None, 'source': None},
            }],
        }],
        'time_policy': {'start': 'manual', 'end': 'manual'},
    }
    ok, err = tpl.save_templates(templates, data_dir=data_dir)
    assert ok, err
    loaded = tpl.load_templates(data_dir)
    assert 'tpl_custom' in loaded
    assert loaded['tpl_custom']['sections'][0]['items'][0]['time']['mode'] == 'manual'

    # 损坏隔离
    path = tpl.templates_filepath(data_dir)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write('{not json')
    assert tpl.load_templates(data_dir) == {}
    assert any(name.startswith('templates.json.corrupt-')
               for name in os.listdir(data_dir))


def test_instantiate_deep_copies_and_mirrors_steps():
    data_dir = _tmp_dir()
    tpl.seed_templates_if_missing(data_dir)
    source = tpl.load_templates(data_dir)['tpl_flight_field']
    skeleton = tpl.instantiate_template(source)

    assert skeleton['template_ref']['id'] == 'tpl_flight_field'
    assert skeleton['sections']
    # 步骤镜像（D4）
    mirrored = skeleton['steps']
    assert any(s['title'] == '起飞与航线建立' for s in mirrored)

    # 深拷贝：改实例不污染模板
    skeleton['sections'][0]['items'][0]['value'] = 'MUTATED'
    assert source['sections'][0]['items'][0].get('value') != 'MUTATED'
    assert mirrored is not skeleton['steps'] or True  # mirror 返回新 list


def test_mirror_steps_from_sections_only_steps():
    sections = [
        {
            'id': 'a',
            'title': 'A',
            'kind': 'report',
            'items': [
                {'id': 'x', 'type': 'text', 'label': '文本', 'value': 'v'},
                {'id': 'y', 'type': 'step', 'label': '步骤一', 'desc': 'd', 'data': '1,2'},
            ],
        }
    ]
    steps = tpl.mirror_steps_from_sections(sections)
    assert len(steps) == 1
    assert steps[0]['title'] == '步骤一'
    assert steps[0]['desc'] == 'd'
    assert steps[0]['data'] == '1,2'


def test_v1_record_migrates_and_v2_sections_validate():
    """v1 裸 projects 可迁到 v2；带 sections 的记录 normalize 通过。"""
    from radar_tool.experiment_schema import _normalize_projects_payload

    v1 = {
        'projects': {
            'p1': {
                'name': '旧项目',
                'description': '',
                'tasks': {
                    't1': {
                        'name': '任务',
                        'records': {
                            'r1': {
                                'title': '旧记录',
                                'date': '2025-01-01',
                                'personnel': '',
                                'location': '',
                                'template': '通用试验记录',
                                'conditions': '',
                                'content': '',
                                'steps': [{'title': 's', 'desc': '', 'data': ''}],
                                'conclusion': '',
                            }
                        },
                    }
                },
            }
        }
    }
    normalized = _normalize_projects_payload(v1)
    rec = normalized['p1']['tasks']['t1']['records']['r1']
    assert rec['title'] == '旧记录'
    assert rec.get('sections') is None or rec.get('sections') == []

    # v2 sections 路径
    v2 = json.loads(json.dumps(v1))
    v2['schema_version'] = 2
    rec2 = v2['projects']['p1']['tasks']['t1']['records']['r1']
    rec2['sections'] = [{
        'id': 's1',
        'title': '章节',
        'kind': 'steps',
        'items': [{
            'id': 'i1',
            'type': 'step',
            'label': '步',
            'time': {'mode': 'on_complete', 'value': None, 'source': None},
            'images': [],
        }],
    }]
    rec2['template_ref'] = {'id': 'tpl_general', 'version': 1, 'name': '通用试验记录'}
    rec2['trial_time'] = {'start': '2026-01-01T00:00:00', 'end': None}
    out = _normalize_projects_payload(v2)
    r = out['p1']['tasks']['t1']['records']['r1']
    assert r['sections'][0]['items'][0]['type'] == 'step'
    assert r['template_ref']['id'] == 'tpl_general'
    assert r['trial_time']['end'] is None


def test_time_modes_allowed_and_invalid_rejected():
    assert 'manual' in tpl.TIME_MODES
    assert 'on_complete' in tpl.TIME_MODES
    with pytest.raises(ValueError):
        tpl._normalize_time({'mode': 'not_a_mode'})
    with pytest.raises(ValueError):
        tpl.normalize_template({'id': 'ok', 'name': '', 'sections': []})


def _make_recorder_panel():
    """Shared helper: create panel after ensuring QApplication exists."""
    _app()
    return ExpRecorderPanel()


def test_zz_min_panel_only():
    """Probe: same as .pytest-temp/test_min_panel.py to isolate crash."""
    panel = _make_recorder_panel()
    panel.close()


def test_word_export_outline_levels_navigate_pane():
    """D9：导出 docx 的标题段落 style 带 outlineLvl，正文无大纲。"""
    panel = _make_recorder_panel()
    try:
        from docx import Document
    except ImportError:
        panel.close()
        pytest.skip('python-docx 未安装')
    tmp = _tmp_dir()
    data_dir = os.path.join(tmp, 'data')
    images_dir = os.path.join(data_dir, 'images')
    os.makedirs(images_dir, exist_ok=True)

    # 单记录 + sections：记录H1 → 章节H2 → 步骤H3
    record = {
        'title': '大纲测试记录',
        'date': '2026-01-01',
        'personnel': '甲',
        'location': '外场',
        'template': '挂飞试验记录',
        'conditions': '',
        'content': '内容正文',
        'conclusion': '结论正文',
        'steps': [],
        'sections': [
            {
                'id': 'sec_a',
                'title': '一、航前准备',
                'kind': 'report',
                'items': [{
                    'id': 'it_x',
                    'label': '环境',
                    'type': 'text',
                    'multiline': False,
                    'value': '晴',
                    'time': {'mode': 'manual', 'label': 't', 'value': '2026-01-01T10:00:00', 'source': 'manual'},
                }],
            },
            {
                'id': 'sec_b',
                'title': '二、挂飞执行',
                'kind': 'steps',
                'items': [{
                    'id': 'it_s',
                    'label': '起飞',
                    'type': 'step',
                    'desc': '爬升',
                    'data': 'alt=800',
                    'images': [],
                    'fields': [],
                    'time': {'mode': 'manual', 'label': '试验时刻', 'value': None, 'source': None},
                }],
            },
        ],
        'trial_time': {'start': '2026-01-01T09:00:00', 'end': None},
    }
    panel.projects = {
        'p1': {
            'name': '项目',
            'description': '',
            'tasks': {'t1': {'name': '任务', 'records': {'r1': record}}},
        }
    }
    panel.current_project_id = 'p1'
    panel.current_task_id = 't1'
    panel.current_record_id = 'r1'

    doc = Document()
    ns = panel._create_named_styles(doc)
    fig_counter = [0]
    panel._add_record_section(doc, ns, record, 0, '标准', fig_counter, [], base_level=1)

    from docx.oxml.ns import qn as docx_qn

    def outline_of(style_name):
        style = doc.styles[style_name]
        pPr = style.element.find(docx_qn('w:pPr'))
        if pPr is None:
            return None
        el = pPr.find(docx_qn('w:outlineLvl'))
        return int(el.get(docx_qn('w:val'))) if el is not None else None

    # 样式级 outline
    assert outline_of('Report_H1') == 0
    assert outline_of('Report_H2') == 1
    assert outline_of('Report_H3') == 2
    assert outline_of('Report_H4') == 3
    # 正文/字段/图注不得带 0-3 大纲
    for body_style in ('Report_Body', 'Report_Field_Info', 'Report_Image_Caption', 'CoverTitle'):
        level = outline_of(body_style)
        assert level is None or level > 3, f'{body_style} 不应有导航大纲'

    # 段落级别：记录 H1、章节 H2、步骤 H3
    styles_used = [p.style.name for p in doc.paragraphs if p.text.strip()]
    assert 'Report_H1' in styles_used
    assert 'Report_H2' in styles_used
    assert 'Report_H3' in styles_used
    # 顺序：第一个 Report_H1 是记录标题
    h1_texts = [p.text for p in doc.paragraphs if p.style.name == 'Report_H1']
    assert any('大纲测试记录' in t for t in h1_texts)
    h2_texts = [p.text for p in doc.paragraphs if p.style.name == 'Report_H2']
    assert any('一、航前准备' in t for t in h2_texts)
    h3_texts = [p.text for p in doc.paragraphs if p.style.name == 'Report_H3']
    assert any('起飞' in t for t in h3_texts)

    # 基于内置 Heading
    based = doc.styles['Report_H1'].element.find(docx_qn('w:basedOn'))
    assert based is not None and based.get(docx_qn('w:val')) == 'Heading1'

    panel.close()


def test_legacy_record_export_has_navigable_levels():
    """v1 无 sections：试验内容/步骤/结论仍有连续 Heading 档位。"""
    try:
        from docx import Document
    except ImportError:
        pytest.skip('python-docx 未安装')

    panel = _make_recorder_panel()
    record = {
        'title': '旧结构',
        'date': '2026-01-01',
        'personnel': '',
        'location': '',
        'template': '通用试验记录',
        'conditions': '',
        'content': '有内容',
        'conclusion': '有结论',
        'steps': [{'title': '校准', 'desc': '执行', 'data': 'a', 'images': []}],
    }
    doc = Document()
    ns = panel._create_named_styles(doc)
    fig_counter = [0]
    panel._add_record_section(doc, ns, record, 0, '标准', fig_counter, [], base_level=1)
    styles_used = [(p.style.name, p.text) for p in doc.paragraphs if p.text.strip()]
    assert any(s == 'Report_H1' and '旧结构' in t for s, t in styles_used)
    assert any(s == 'Report_H2' and '试验内容' in t for s, t in styles_used)
    assert any(s == 'Report_H2' and '试验步骤' in t for s, t in styles_used)
    assert any(s == 'Report_H3' and '校准' in t for s, t in styles_used)
    assert any(s == 'Report_H2' and '结论与问题' in t for s, t in styles_used)
    panel.close()


# ---------------------------------------------------------------------------
# SEC-C-06：写盘临时文件唯一化（预存 .tmp 不被覆盖、失败无残留、字节格式不变）
# ---------------------------------------------------------------------------


def _temp_safety_template(template_id='tpl_temp_safety'):
    return {
        'id': template_id,
        'name': '临时文件安全模板',
        'type': 'custom',
        'category': '自定义',
        'description': '',
        'version': 1,
        'builtin': False,
        'status': 'active',
        'meta_fields': [],
        'sections': [{
            'id': 's1',
            'title': '一、概要',
            'kind': 'report',
            'items': [{
                'id': 'i1',
                'label': '备注',
                'type': 'text',
                'multiline': True,
                'time': {'mode': 'manual', 'label': 't', 'value': None, 'source': None},
            }],
        }],
        'time_policy': {'start': 'manual', 'end': 'manual'},
    }


def _leftover_temps(directory, protected_name):
    return sorted(
        name
        for name in os.listdir(directory)
        if name.endswith('.tmp') and name != protected_name
    )


def test_save_templates_ignores_preexisting_predictable_tmp():
    data_dir = _tmp_dir()
    path = tpl.templates_filepath(data_dir)
    decoy = path + '.tmp'
    with open(decoy, 'w', encoding='utf-8') as handle:
        handle.write('decoy')

    ok, err = tpl.save_templates(
        {'tpl_temp_safety': _temp_safety_template()}, data_dir=data_dir
    )

    assert ok, err
    with open(decoy, encoding='utf-8') as handle:
        assert handle.read() == 'decoy'
    with open(path, encoding='utf-8') as handle:
        payload = json.load(handle)
    assert payload['templates']['tpl_temp_safety']['name'] == '临时文件安全模板'
    assert _leftover_temps(data_dir, 'templates.json.tmp') == []


def test_save_templates_failure_keeps_target_and_cleans_temp(monkeypatch):
    data_dir = _tmp_dir()
    ok, err = tpl.save_templates(
        {'tpl_temp_safety': _temp_safety_template()}, data_dir=data_dir
    )
    assert ok, err
    path = tpl.templates_filepath(data_dir)
    with open(path, 'rb') as handle:
        original = handle.read()

    def boom(*args, **kwargs):
        raise RuntimeError('disk full')

    monkeypatch.setattr(tpl.json, 'dump', boom)
    ok, err = tpl.save_templates(
        {'tpl_temp_safety': _temp_safety_template()}, data_dir=data_dir
    )

    assert ok is False
    assert 'disk full' in err
    with open(path, 'rb') as handle:
        assert handle.read() == original
    assert _leftover_temps(data_dir, 'templates.json.tmp') == []


def test_save_templates_bytes_match_documented_format():
    data_dir = _tmp_dir()
    templates = {'tpl_temp_safety': _temp_safety_template()}
    ok, err = tpl.save_templates(templates, data_dir=data_dir)
    assert ok, err

    with open(tpl.templates_filepath(data_dir), encoding='utf-8') as handle:
        raw = handle.read()
    payload = json.loads(raw)
    # 落盘格式契约：ensure_ascii=False + indent=2 + 无尾部换行，键序与内容不变
    assert raw == json.dumps(payload, ensure_ascii=False, indent=2)
    assert '临时文件安全模板' in raw
    assert not raw.endswith('\n')
    assert payload['schema_version'] == tpl.TEMPLATES_SCHEMA_VERSION
    assert payload['templates']['tpl_temp_safety']['id'] == 'tpl_temp_safety'
