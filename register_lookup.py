# register_lookup.py
# Необязательный слой поверх dwg_sorting_script.py: читает Excel-реестры
# (Transmittals/Transmitalls для проекта SAP/CNCEC, либо многостраничный
# реестр ОЗХ) и превращает их в справочники для более точной сортировки.
#
# Ничего в этом модуле не является обязательным для работы приложения —
# если реестр не загружен, dwg_sorting_script.py сортирует как раньше,
# по имени файла.

import re

import openpyxl

from dwg_sorting_script import get_revision_sort_key

SAP_SHEET_NAME_HINT = 'transmit'  # ловит и "Transmittals", и опечатку "Transmitalls"
OZH_SKIP_SHEETS = {'legends', 'legend', 'шифр документа', 'лист1'}

AS_BUILT_STATUS_KEYWORDS = ('ASB', 'AS-BUILT', 'AS BUILT', 'ИСПОЛНИТЕЛЬН')


def _find_header_row(ws, required_any, max_scan=10):
    for r in range(1, max_scan + 1):
        row = next(ws.iter_rows(min_row=r, max_row=r, values_only=True), None)
        if row is None:
            continue
        cells = {str(c).strip() for c in row if c}
        if any(label in cells for label in required_any):
            return r, row
    return None, None


def _col_index(header, *names):
    for name in names:
        for i, h in enumerate(header):
            if h and str(h).strip() == name:
                return i
    return None


def _revision_token(rev_value):
    if not rev_value:
        return ''
    rev_value = str(rev_value).strip()
    if '_' in rev_value:
        return rev_value.split('_', 1)[1]
    return rev_value


def _is_as_built_status(status_value):
    if not status_value:
        return False
    status_upper = str(status_value).upper()
    return any(keyword in status_upper for keyword in AS_BUILT_STATUS_KEYWORDS)


def load_sap_register(path, log_callback=None):
    """
    Читает вкладку(и) Transmittals/Transmitalls реестра проекта SAP/CNCEC.
    Возвращает словарь: { "DISCIPLINE-AREA-SUBAREA-...": {...} }, ключ —
    значение колонки "Document No." в верхнем регистре (оно совпадает с
    info['identifier'], который parse_drawing_info извлекает из имени файла).
    """
    def log(msg):
        if log_callback:
            log_callback(msg)

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    lookup = {}
    try:
        for sheet_name in wb.sheetnames:
            if SAP_SHEET_NAME_HINT not in sheet_name.lower():
                continue
            ws = wb[sheet_name]
            header_row, header = _find_header_row(ws, ('Document No.', 'Document No.1'))
            if header_row is None:
                continue

            # EPC_SAP has *two* columns literally named "Document No." — "Document
            # No.1" is the true primary key, the later plain "Document No." column is
            # a cross-reference to a different, unrelated document. Prefer "Document
            # No.1" when both exist.
            idx_docno = _col_index(header, 'Document No.1', 'Document No.')
            idx_disc = _col_index(header, 'Discipline')
            idx_plant = _col_index(header, 'Plant unit')
            idx_unit = _col_index(header, 'Sub-Unit', 'Unit')
            idx_rev = _col_index(header, 'Rev')
            idx_latest = _col_index(header, 'latest/not')
            idx_status = None
            for i, h in enumerate(header):
                if h and str(h).strip().lower().startswith('status') and idx_docno is not None and i > idx_docno:
                    idx_status = i
            if idx_docno is None:
                continue

            rows_seen = 0
            for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row, values_only=True):
                doc_no = row[idx_docno] if idx_docno < len(row) else None
                if not doc_no or not isinstance(doc_no, str) or not doc_no.strip():
                    continue
                key = doc_no.strip().upper()

                status_value = row[idx_status] if idx_status is not None and idx_status < len(row) else None
                candidate = {
                    'discipline': str(row[idx_disc]).strip() if idx_disc is not None and row[idx_disc] else None,
                    'main_area': str(row[idx_plant]).strip() if idx_plant is not None and row[idx_plant] else None,
                    'sub_area': str(row[idx_unit]).strip() if idx_unit is not None and row[idx_unit] else None,
                    'rev': str(row[idx_rev]).strip() if idx_rev is not None and row[idx_rev] else None,
                    'status': str(status_value).strip() if status_value else None,
                    'is_latest': None,
                    'source_sheet': sheet_name,
                }
                if idx_latest is not None and idx_latest < len(row) and row[idx_latest]:
                    candidate['is_latest'] = (str(row[idx_latest]).strip().lower() == 'latest')
                candidate['is_as_built'] = _is_as_built_status(candidate['status'])

                existing = lookup.get(key)
                if existing is None or _prefer_candidate(candidate, existing):
                    lookup[key] = candidate
                rows_seen += 1
            log(f"Реестр: вкладка '{sheet_name}' — обработано строк: {rows_seen}.")
    finally:
        wb.close()
    return lookup


def _prefer_candidate(candidate, existing):
    if candidate['is_latest'] is True:
        return True
    if existing['is_latest'] is True:
        return False
    return get_revision_sort_key(_revision_token(candidate['rev'])) >= get_revision_sort_key(_revision_token(existing['rev']))


def _is_ozh_object_sheet(ws, sheet_name):
    if sheet_name.strip().lower() in OZH_SKIP_SHEETS:
        return False, None, None
    if SAP_SHEET_NAME_HINT in sheet_name.lower():
        return False, None, None
    header_row, header = _find_header_row(ws, ('Номер документа', 'Document No.'))
    return header_row is not None, header_row, header


def _prefer_ozh_candidate(candidate, existing):
    return get_revision_sort_key(_revision_token(candidate['rev'])) >= get_revision_sort_key(_revision_token(existing['rev']))


def load_ozh_register(path, sheet_names=None, log_callback=None):
    """
    Читает вкладки реестра ОЗХ, где каждая содержательная вкладка — это
    отдельный физический объект (или стадия/подрядчик одного объекта), а не
    тип документа. Возвращает словарь:
        { "НОМЕР ДОКУМЕНТА": {'object': <имя вкладки>, ...} }

    `sheet_names`, если передан, ограничивает чтение только этими вкладками
    (GUI им не пользуется — фильтрация по объекту/разделу/проектировщику
    происходит позже, в build_copy_plan_for_ozh; параметр остаётся для
    скриптов/тестов, которым нужен конкретный поднабор вкладок). Если один
    номер документа встречается в нескольких вкладках (реально бывает, когда
    это разные стадии/подрядчики одного объекта), остаётся запись с более
    поздней ревизией.
    """
    def log(msg):
        if log_callback:
            log_callback(msg)

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    lookup = {}
    try:
        target_sheets = sheet_names if sheet_names is not None else wb.sheetnames
        for sheet_name in target_sheets:
            if sheet_name not in wb.sheetnames:
                continue
            ws = wb[sheet_name]
            is_object_sheet, header_row, header = _is_ozh_object_sheet(ws, sheet_name)
            if not is_object_sheet:
                continue

            idx_docno = _col_index(header, 'Номер документа', 'Document No.')
            idx_disc = _col_index(header, 'Дисциплина', 'Discipline')
            idx_rev = _col_index(header, 'Рев.', 'Rev')
            idx_status = None
            for i, h in enumerate(header):
                if h and str(h).strip().lower().startswith(('статус', 'status')):
                    idx_status = i
            if idx_docno is None:
                continue

            rows_seen = 0
            for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row, values_only=True):
                doc_no = row[idx_docno] if idx_docno < len(row) else None
                if not doc_no or not isinstance(doc_no, str) or not doc_no.strip():
                    continue
                key = doc_no.strip().upper()

                status_value = row[idx_status] if idx_status is not None and idx_status < len(row) else None
                candidate = {
                    'object': sheet_name,
                    'discipline': str(row[idx_disc]).strip() if idx_disc is not None and row[idx_disc] else None,
                    'rev': str(row[idx_rev]).strip() if idx_rev is not None and row[idx_rev] else None,
                    'status': str(status_value).strip() if status_value else None,
                }
                candidate['is_as_built'] = _is_as_built_status(candidate['status'])

                existing = lookup.get(key)
                if existing is None or _prefer_ozh_candidate(candidate, existing):
                    lookup[key] = candidate
                rows_seen += 1
            log(f"Реестр ОЗХ: вкладка '{sheet_name}' — объектов найдено: {rows_seen}.")
    finally:
        wb.close()
    return lookup
