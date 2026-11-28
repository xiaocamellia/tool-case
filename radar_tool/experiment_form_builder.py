"""sections 动态表单：按模板快照渲染与回收（M4/M5）。

不替代固定 meta 表单（title/date/…）；仅负责 record.sections 的编辑区。
时间策略 MVP：manual / on_complete（D6）。
"""
from __future__ import annotations

import copy
import datetime
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .ui_theme import set_button_icon, set_text_tone, set_variant


def _now_local() -> str:
    return datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%S')


class SectionsFormBuilder:
    """把 sections[] 渲染进给定 QVBoxLayout，并可 collect 回 sections。"""

    def __init__(
        self,
        host_layout: QVBoxLayout,
        on_dirty: Optional[Callable[[], None]] = None,
    ):
        self._host = host_layout
        self._on_dirty = on_dirty or (lambda: None)
        self._section_refs: List[dict] = []

    # ----- 构建 -----

    def clear(self) -> None:
        while self._host.count():
            item = self._host.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._section_refs = []

    def build(self, sections: List[dict]) -> None:
        self.clear()
        if not sections:
            return
        for section in sections:
            if not isinstance(section, dict):
                continue
            frame = QFrame()
            frame.setObjectName('sectionCard')
            frame.setFrameShape(QFrame.StyledPanel)
            outer = QVBoxLayout(frame)
            outer.setContentsMargins(8, 6, 8, 6)
            outer.setSpacing(6)

            title = QLabel(section.get('title') or '')
            title.setWordWrap(True)
            set_text_tone(title, '')
            outer.addWidget(title)

            item_refs: List[dict] = []
            for item in section.get('items') or []:
                if not isinstance(item, dict):
                    continue
                ref = self._build_item(outer, item)
                if ref:
                    item_refs.append(ref)

            self._host.addWidget(frame)
            self._section_refs.append({
                'id': section.get('id', ''),
                'kind': section.get('kind', 'report'),
                'title': section.get('title', ''),
                'frame': frame,
                'items': item_refs,
            })

    def _mark(self) -> None:
        self._on_dirty()

    def _build_item(self, parent: QVBoxLayout, item: dict) -> Optional[dict]:
        item_type = item.get('type', 'text')
        item_id = item.get('id', '')
        if not item_id:
            return None

        head = QHBoxLayout()
        label = QLabel(item.get('label') or '')
        label.setWordWrap(True)
        head.addWidget(label, 1)

        time_cfg = item.get('time') or {}
        mode = time_cfg.get('mode') or 'none'
        time_ref: Optional[dict] = None
        if mode in ('manual', 'on_complete'):
            time_ref = {
                'mode': mode,
                'value_label': QLabel(str(time_cfg.get('value') or '')),
                'source': time_cfg.get('source'),
                'value': time_cfg.get('value'),
            }
            set_text_tone(time_ref['value_label'], 'hint')
            head.addWidget(time_ref['value_label'])
            if mode == 'manual':
                btn = QPushButton('记时刻')
                set_button_icon(btn, 'clock')
                btn.setFixedWidth(64)
                btn.clicked.connect(
                    lambda checked=False, tr=time_ref: self._stamp_manual(tr)
                )
                head.addWidget(btn)
        parent.addLayout(head)

        ref: Dict[str, Any] = {
            'id': item_id,
            'type': item_type,
            'label': item.get('label', ''),
            'time': time_ref,
            'raw': item,
            'fields': [],
        }

        if item_type == 'text' and item.get('multiline'):
            edit = QTextEdit()
            edit.setPlaceholderText(item.get('placeholder') or '')
            edit.setMinimumHeight(72)
            edit.setMaximumHeight(160)
            edit.setPlainText(str(item.get('value') or ''))
            edit.textChanged.connect(self._mark)
            parent.addWidget(edit)
            ref['widget'] = edit
            ref['kind_widget'] = 'textedit'
        elif item_type == 'text':
            edit = QLineEdit()
            edit.setPlaceholderText(item.get('placeholder') or '')
            edit.setText(str(item.get('value') or ''))
            edit.textChanged.connect(self._mark)
            parent.addWidget(edit)
            ref['widget'] = edit
            ref['kind_widget'] = 'lineedit'
        elif item_type == 'number':
            spin = QDoubleSpinBox()
            spin.setDecimals(int(item.get('decimals', 3)))
            spin.setMinimum(float(item.get('min', -1e12)))
            spin.setMaximum(float(item.get('max', 1e12)))
            unit = item.get('unit') or ''
            if unit:
                spin.setSuffix(f' {unit}')
            if item.get('value') is not None:
                try:
                    spin.setValue(float(item['value']))
                except (TypeError, ValueError):
                    spin.setValue(0.0)
            spin.valueChanged.connect(self._mark)
            parent.addWidget(spin)
            ref['widget'] = spin
            ref['kind_widget'] = 'spin'
        elif item_type == 'date':
            edit = QDateEdit()
            edit.setCalendarPopup(True)
            value = str(item.get('value') or '')
            if value and len(value) >= 10:
                edit.setDate(edit.date().fromString(value[:10], 'yyyy-MM-dd'))
            else:
                edit.setDate(edit.date().currentDate())
            edit.dateChanged.connect(self._mark)
            parent.addWidget(edit)
            ref['widget'] = edit
            ref['kind_widget'] = 'date'
        elif item_type == 'select':
            combo = QComboBox()
            combo.addItems([str(o) for o in (item.get('options') or [])])
            current = str(item.get('value') or '')
            if current:
                idx = combo.findText(current)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
                else:
                    combo.addItem(current)
                    combo.setCurrentIndex(combo.count() - 1)
            combo.currentIndexChanged.connect(self._mark)
            parent.addWidget(combo)
            ref['widget'] = combo
            ref['kind_widget'] = 'combo'
        elif item_type == 'checklist':
            box = QWidget()
            box_layout = QVBoxLayout(box)
            box_layout.setContentsMargins(0, 0, 0, 0)
            selected = item.get('value') or []
            if not isinstance(selected, list):
                selected = []
            selected_strs = [str(s) for s in selected]
            checks: List[QCheckBox] = []
            for opt in item.get('options') or []:
                cb = QCheckBox(str(opt))
                cb.setChecked(str(opt) in selected_strs)
                cb.stateChanged.connect(self._mark)
                if mode == 'on_complete' and time_ref is not None:
                    cb.stateChanged.connect(
                        lambda state, tr=time_ref: self._stamp_on_complete(tr, state)
                    )
                box_layout.addWidget(cb)
                checks.append(cb)
            parent.addWidget(box)
            ref['widget'] = checks
            ref['kind_widget'] = 'checklist'
        elif item_type == 'images':
            ref.update(self._build_images_row(parent, item.get('images') or []))
        elif item_type == 'step':
            ref.update(
                self._build_step_body(parent, item, time_ref, mode)
            )
        else:
            edit = QLineEdit()
            edit.setText(str(item.get('value') or ''))
            edit.textChanged.connect(self._mark)
            parent.addWidget(edit)
            ref['widget'] = edit
            ref['kind_widget'] = 'lineedit'

        return ref

    def _build_images_row(self, parent: QVBoxLayout, images: list) -> dict:
        img_row = QHBoxLayout()
        btn_add = QPushButton('添加截图')
        set_button_icon(btn_add, 'add')
        set_variant(btn_add, 'primary')
        btn_remove = QPushButton('移除选中')
        set_button_icon(btn_remove, 'delete')
        set_variant(btn_remove, 'warning')
        img_list = QListWidget()
        img_list.setMaximumHeight(72)
        for img in images:
            if isinstance(img, dict):
                path = img.get('path', '')
                caption = img.get('caption', '')
                text = f'{path} → {caption}' if caption else path
                li = QListWidgetItem(text)
                li.setData(Qt.UserRole, img)
                img_list.addItem(li)
            elif isinstance(img, str):
                li = QListWidgetItem(img)
                li.setData(Qt.UserRole, {'path': img, 'caption': ''})
                img_list.addItem(li)
        img_row.addWidget(btn_add)
        img_row.addWidget(btn_remove)
        img_row.addWidget(img_list, 1)
        parent.addLayout(img_row)
        return {
            'kind_widget': 'images',
            'widget': img_list,
            'btn_add': btn_add,
            'btn_remove': btn_remove,
            'img_list': img_list,
        }

    def _build_step_body(
        self,
        parent: QVBoxLayout,
        item: dict,
        time_ref: Optional[dict],
        mode: str,
    ) -> dict:
        frame = QFrame()
        frame.setObjectName('stepInner')
        frame.setFrameShape(QFrame.StyledPanel)
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(6, 4, 6, 4)
        fl.setSpacing(6)

        desc = QTextEdit()
        desc.setPlaceholderText('操作描述和现象…')
        desc.setMaximumHeight(60)
        desc.setPlainText(str(item.get('desc') or ''))
        desc.textChanged.connect(self._mark)
        fl.addWidget(desc)

        data_edit = QTextEdit()
        data_edit.setPlaceholderText('此步骤测试数据…（可粘贴表格）')
        data_edit.setMaximumHeight(80)
        data_edit.setPlainText(str(item.get('data') or ''))
        data_edit.textChanged.connect(self._mark)
        fl.addWidget(data_edit)

        field_refs: List[dict] = []
        for field in item.get('fields') or []:
            if isinstance(field, dict):
                fref = self._build_sub_field(fl, field)
                if fref:
                    field_refs.append(fref)

        images_ref = self._build_images_row(fl, item.get('images') or [])

        done = None
        if mode == 'on_complete' and time_ref is not None:
            done = QCheckBox('本步骤完成')
            done.stateChanged.connect(
                lambda state, tr=time_ref: self._stamp_on_complete(tr, state)
            )
            fl.addWidget(done)

        parent.addWidget(frame)
        return {
            'kind_widget': 'step',
            'widget': frame,
            'desc': desc,
            'data': data_edit,
            'fields': field_refs,
            'images': images_ref,
            'done': done,
        }

    def _build_sub_field(self, parent: QVBoxLayout, field: dict) -> Optional[dict]:
        row = QHBoxLayout()
        flabel = QLabel(field.get('label') or field.get('key') or '')
        row.addWidget(flabel)
        ftype = field.get('type', 'text')
        if ftype == 'number':
            widget: Any = QDoubleSpinBox()
            widget.setDecimals(int(field.get('decimals', 3)))
            widget.setMinimum(float(field.get('min', -1e12)))
            widget.setMaximum(float(field.get('max', 1e12)))
            unit = field.get('unit') or ''
            if unit:
                widget.setSuffix(f' {unit}')
            if field.get('value') is not None:
                try:
                    widget.setValue(float(field['value']))
                except (TypeError, ValueError):
                    widget.setValue(0.0)
            widget.valueChanged.connect(self._mark)
            kind = 'spin'
        elif ftype == 'select':
            widget = QComboBox()
            widget.addItems([str(o) for o in (field.get('options') or [])])
            current = str(field.get('value') or '')
            if current:
                idx = widget.findText(current)
                if idx >= 0:
                    widget.setCurrentIndex(idx)
            widget.currentIndexChanged.connect(self._mark)
            kind = 'combo'
        else:
            widget = QLineEdit()
            widget.setText(str(field.get('value') or ''))
            widget.textChanged.connect(self._mark)
            kind = 'lineedit'

        time_ref = None
        ftime = field.get('time') or {}
        if ftime.get('mode') in ('manual', 'on_complete'):
            time_ref = {
                'mode': ftime['mode'],
                'value_label': QLabel(str(ftime.get('value') or '')),
                'source': ftime.get('source'),
                'value': ftime.get('value'),
            }
            set_text_tone(time_ref['value_label'], 'hint')
            row.addWidget(time_ref['value_label'])
            if ftime['mode'] == 'manual':
                btn = QPushButton('记时刻')
                set_button_icon(btn, 'clock')
                btn.setFixedWidth(64)
                btn.clicked.connect(
                    lambda checked=False, tr=time_ref: self._stamp_manual(tr)
                )
                row.addWidget(btn)

        row.addWidget(widget, 1)
        parent.addLayout(row)
        return {
            'key': field.get('key', ''),
            'type': ftype,
            'widget': widget,
            'kind_widget': kind,
            'time': time_ref,
            'raw': field,
        }

    # ----- 时间（D6）-----

    def _stamp_manual(self, time_ref: Optional[dict]) -> None:
        if not time_ref:
            return
        stamp = _now_local()
        time_ref['value'] = stamp
        time_ref['source'] = 'manual'
        time_ref['value_label'].setText(stamp)
        self._mark()

    def _stamp_on_complete(self, time_ref: Optional[dict], state: int) -> None:
        if not time_ref:
            return
        if state == Qt.Checked and not time_ref.get('value'):
            stamp = _now_local()
            time_ref['value'] = stamp
            time_ref['source'] = 'auto'
            time_ref['value_label'].setText(stamp)
            self._mark()

    # ----- 回收 -----

    def collect(self) -> List[dict]:
        sections: List[dict] = []
        for sref in self._section_refs:
            items_out = []
            for iref in sref['items']:
                item = self._collect_item(iref)
                if item is not None:
                    items_out.append(item)
            sections.append({
                'id': sref['id'],
                'title': sref['title'],
                'kind': sref['kind'],
                'items': items_out,
            })
        return sections

    def _time_payload(self, time_ref: Optional[dict], raw_time: Any) -> Any:
        if time_ref is None:
            return raw_time
        base = dict(raw_time) if isinstance(raw_time, dict) else {
            'mode': time_ref.get('mode', 'none'),
            'label': '',
            'value': None,
            'source': None,
        }
        base['mode'] = time_ref.get('mode') or base.get('mode') or 'none'
        base['value'] = time_ref.get('value')
        base['source'] = time_ref.get('source')
        return base

    def _collect_item(self, iref: dict) -> Optional[dict]:
        item = copy.deepcopy(iref.get('raw') or {})
        kind = iref.get('kind_widget')
        item['time'] = self._time_payload(iref.get('time'), item.get('time'))

        if kind == 'textedit':
            item['value'] = iref['widget'].toPlainText()
        elif kind == 'lineedit':
            item['value'] = iref['widget'].text()
        elif kind == 'spin':
            item['value'] = iref['widget'].value()
        elif kind == 'date':
            item['value'] = iref['widget'].date().toString('yyyy-MM-dd')
        elif kind == 'combo':
            item['value'] = iref['widget'].currentText()
        elif kind == 'checklist':
            selected = []
            for cb in iref['widget']:
                if cb.isChecked():
                    selected.append(cb.text())
            item['value'] = selected
        elif kind == 'images':
            images = []
            lst = iref['widget']
            for i in range(lst.count()):
                data = lst.item(i).data(Qt.UserRole)
                if data:
                    images.append(data)
            item['images'] = images
        elif kind == 'step':
            item['desc'] = iref['desc'].toPlainText()
            item['data'] = iref['data'].toPlainText()
            fields_out = []
            for fref in iref.get('fields') or []:
                fraw = copy.deepcopy(fref.get('raw') or {})
                fraw['time'] = self._time_payload(fref.get('time'), fraw.get('time'))
                fk = fref.get('kind_widget')
                if fk == 'spin':
                    fraw['value'] = fref['widget'].value()
                elif fk == 'combo':
                    fraw['value'] = fref['widget'].currentText()
                else:
                    fraw['value'] = fref['widget'].text()
                fields_out.append(fraw)
            item['fields'] = fields_out
            images = []
            img_ref = iref.get('images') or {}
            lst = img_ref.get('img_list') or img_ref.get('widget')
            if lst is not None:
                for i in range(lst.count()):
                    data = lst.item(i).data(Qt.UserRole)
                    if data:
                        images.append(data)
            item['images'] = images
        return item


def bind_image_buttons(
    builder: SectionsFormBuilder,
    add_handler: Callable[..., None],
    remove_handler: Callable[..., None],
) -> None:
    """把截图按钮接到面板入库逻辑（零参闭包，避开 clicked(bool) 陷阱）。"""
    for sref in builder._section_refs:
        for iref in sref['items']:
            _bind_images(iref, add_handler, remove_handler)


def _bind_images(iref: dict, add_handler, remove_handler) -> None:
    kind = iref.get('kind_widget')
    if kind == 'images':
        btn_add = iref.get('btn_add')
        btn_remove = iref.get('btn_remove')
        lst = iref.get('img_list') or iref.get('widget')
        if btn_add is not None:
            btn_add.clicked.connect(
                lambda checked=False, l=lst: add_handler(l)
            )
        if btn_remove is not None:
            btn_remove.clicked.connect(
                lambda checked=False, l=lst: remove_handler(l)
            )
    elif kind == 'step':
        imgs = iref.get('images') or {}
        btn_add = imgs.get('btn_add')
        btn_remove = imgs.get('btn_remove')
        lst = imgs.get('img_list') or imgs.get('widget')
        if btn_add is not None:
            btn_add.clicked.connect(
                lambda checked=False, l=lst: add_handler(l)
            )
        if btn_remove is not None:
            btn_remove.clicked.connect(
                lambda checked=False, l=lst: remove_handler(l)
            )
