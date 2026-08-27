import os
import shutil
import time
import re
from collections import defaultdict

from app_config import MAIN_AREA_LOOKUP, SUB_AREA_LOOKUP
import contract_data
import ozh_config

RESERVED_NAMES = {'CON', 'PRN', 'AUX', 'NUL', 'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9', 'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9'}
LATEST_STATUS_SUFFIXES = ('_IFC', '_IFF', 'IFR')
AS_BUILT_SUFFIX = '_ASB'

def sanitize_foldername(name):
    clean_name = re.sub(r'[<>:"/\\|?*]', '', name)
    if clean_name.upper() in RESERVED_NAMES:
        return clean_name + "_"
    return clean_name

def shorten_filename(filename):
    basename, extension = os.path.splitext(filename)
    match = re.search(r'(.+?(_EN_|_RU_)[A-Z]{3})', basename)
    if match: short_basename = match.group(1)
    else:
        fallback_match = re.search(r'(.+?_I[A-Z]{2})', basename)
        if fallback_match: short_basename = fallback_match.group(1)
        else: short_basename = basename.split(' ', 1)[0]
    return sanitize_foldername(short_basename) + extension

def parse_drawing_info(filename):
    basename = os.path.splitext(filename)[0]
    parts = basename.split('-')
    if len(parts) < 3: return None
    name_parts = basename.split('_')
    for i in range(len(name_parts) - 1, 0, -1):
        part = name_parts[i]
        if (len(part) == 1 and part.isalpha() and part.isupper()) or part.isdigit() or (part.upper().startswith('L') and part[1:].isdigit()):
            revision = part
            identifier = '_'.join(name_parts[:i])
            return {"identifier": identifier, "revision": revision, "discipline": parts[0], "main_area": parts[1], "sub_area": parts[2]}
    return None

def split_identifier_and_revision(basename):
    """
    Как revision-поиск в parse_drawing_info, но без требования >=3 частей через
    дефис — нужно для ОЗХ, где номер документа может содержать всего один дефис
    (или ни одного). Возвращает (identifier, revision); revision=None, если
    хвост распознать не удалось (тогда identifier — это весь basename).

    Реальные имена файлов ОЗХ несут ревизию как "<поколение>_<токен>" —
    например "..._0_A_IFR" — где "0" перед буквой/цифрой ревизии это то же
    самое "поколение", что в колонке "Рев." реестра ("0_A", "0_1", ...). Если
    отдельно от такого файла существует "голый" файл с тем же номером
    документа, но вовсе без хвоста ревизии/языка/статуса (просто
    "...-BK.pdf"), то без учёта поколения их identifier не совпадёт
    ("...-BK_0" против "...-BK") и программа сочтёт их разными чертежами.
    Поэтому если сегмент прямо перед найденным токеном ревизии — чисто
    цифровой (поколение), он тоже исключается из identifier.
    """
    name_parts = basename.split('_')
    for i in range(len(name_parts) - 1, 0, -1):
        part = name_parts[i]
        if (len(part) == 1 and part.isalpha() and part.isupper()) or part.isdigit() or (part.upper().startswith('L') and part[1:].isdigit()):
            cut = i
            if i - 1 > 0 and name_parts[i - 1].isdigit():
                cut = i - 1
            return '_'.join(name_parts[:cut]), part
    return basename, None

def strip_revision_tail(basename):
    return split_identifier_and_revision(basename)[0]

def get_revision_sort_key(revision):
    revision_upper = revision.upper()
    if revision.isdigit(): return (2, int(revision))
    if revision_upper.startswith('L') and revision[1:].isdigit(): return (1, int(revision[1:]))
    return (0, revision_upper)

class ProcessCancelledError(Exception):
    pass

def make_long_path_aware(path):
    if not path or path.startswith("\\\\?\\"): return path
    path = os.path.abspath(os.path.normpath(path))
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path

def collect_all_filepaths(source_dir, cancel_event, status_callback=None, log_callback=None):
    def log(message):
        if log_callback: log_callback(message)
    def update_status(message):
        if status_callback: status_callback.__self__.root.after(0, status_callback, message)
    log(f"Этап 1: Начинаю сканирование папки: {source_dir}...")
    update_status("Этап 1: Сканирование...")
    long_source_dir = make_long_path_aware(source_dir)
    filepaths = []
    file_count = 0
    try:
        for root, dirs, files in os.walk(long_source_dir):
            if cancel_event.is_set(): raise ProcessCancelledError("Сканирование прервано пользователем.")
            for filename in files:
                filepaths.append(os.path.join(root, filename))
                file_count += 1
                if file_count % 500 == 0:
                    update_status(f"Этап 1: Сканирование... Найдено файлов: {file_count}")
    except Exception as e:
        log(f"Ошибка при сканировании папки: {e}")
        raise
    log(f"Сканирование завершено. Всего найдено файлов: {file_count}")
    return filepaths

def build_copy_plan_from_paths(filepaths, selected_extensions, selected_disciplines, selected_main_areas, selected_sub_areas, cancel_event, status_callback=None, log_callback=None, register_lookup=None):
    def log(message):
        if log_callback: log_callback(message)
    def update_status(message):
        if status_callback:
            widget_instance = status_callback.__self__
            if hasattr(widget_instance, 'root'): widget_instance.root.after(0, status_callback, message)
            else: widget_instance.after(0, status_callback, message)
    log("Этап 2: Начинаю анализ списка файлов...")
    update_status("Этап 2: Анализ структуры...")
    drawings_map = defaultdict(list)
    selected_disciplines_set = {d.upper() for d in selected_disciplines}
    selected_main_areas_set = {ma.upper() for ma in selected_main_areas}
    selected_sub_areas_set = {sa.split(' ')[0] for sa in selected_sub_areas}
    selected_extensions_tuple = tuple(ext.lower() for ext in selected_extensions)
    total_paths = len(filepaths)
    for i, file_path in enumerate(filepaths):
        if i % 500 == 0:
            if cancel_event.is_set(): raise ProcessCancelledError("Анализ прерван пользователем.")
            update_status(f"Этап 2: Анализ... Обработано: {i}/{total_paths}")
        filename = os.path.basename(file_path)
        if not filename.lower().endswith(selected_extensions_tuple): continue
        try:
            file_parts = filename.split('-')
            if len(file_parts) < 3: continue
            if file_parts[0].upper() not in selected_disciplines_set: continue
            if file_parts[1] not in selected_main_areas_set: continue
            if file_parts[2] not in selected_sub_areas_set: continue
        except IndexError: continue
        short_filename_with_ext = shorten_filename(filename)
        info = parse_drawing_info(short_filename_with_ext)
        if not info: continue
        info['original_path'] = file_path
        info['short_filename'] = short_filename_with_ext
        drawings_map[info['identifier']].append(info)
    log(f"Анализ завершен. Найдено {len(drawings_map)} уникальных чертежей.")
    copy_plan = []
    matched_via_register = 0
    for identifier, versions in drawings_map.items():
        if not versions: continue
        main_ext_for_latest = selected_extensions[0]
        if '.pdf' in selected_extensions: main_ext_for_latest = '.pdf'
        main_ext_versions = [v for v in versions if v['short_filename'].lower().endswith(main_ext_for_latest)]
        eligible_files = [v for v in main_ext_versions if any(status.lower() in v['short_filename'].lower() for status in LATEST_STATUS_SUFFIXES)]
        latest_rev_str = None
        if eligible_files:
            latest_info = max(eligible_files, key=lambda x: get_revision_sort_key(x['revision']))
            latest_rev_str = latest_info['revision']

        # Гибридный режим: если для этого чертежа нашлась запись в реестре
        # (Transmittals/Transmitalls), её данные о текущей ревизии/статусе
        # авторитетнее эвристики по суффиксу в имени файла.
        register_entry = register_lookup.get(identifier.upper()) if register_lookup else None
        register_rev_token = None
        if register_entry:
            matched_via_register += 1
            if register_entry.get('rev'):
                register_rev_token = register_entry['rev'].split('_', 1)[-1].upper()
                latest_rev_str = register_rev_token

        base_info = versions[0]
        main_area_folder_name = MAIN_AREA_LOOKUP.get(base_info['main_area'], base_info['main_area'])
        sub_area_folder_name = SUB_AREA_LOOKUP.get(base_info['main_area'], {}).get(base_info['sub_area'], base_info['sub_area'])
        discipline_folder_name = base_info['discipline']
        main_area_folder = sanitize_foldername(main_area_folder_name)
        sub_area_folder = sanitize_foldername(sub_area_folder_name)
        discipline_folder = sanitize_foldername(discipline_folder_name)
        base_target_dir = os.path.join(main_area_folder, sub_area_folder, discipline_folder)
        actual_dir = os.path.join(base_target_dir, "Master")
        as_built_dir = os.path.join(base_target_dir, "As-built")
        for version_info in versions:
            is_latest = (version_info['revision'].upper() == latest_rev_str.upper()) if latest_rev_str else (version_info['revision'] == latest_rev_str)
            is_as_built = AS_BUILT_SUFFIX.lower() in version_info['short_filename'].lower()
            if register_entry and register_entry.get('is_as_built') and register_rev_token and version_info['revision'].upper() == register_rev_token:
                is_as_built = True
            clean_filename = version_info['short_filename']
            if is_as_built:
                relative_dest_path = os.path.join(as_built_dir, clean_filename)
            elif is_latest:
                relative_dest_path = os.path.join(actual_dir, clean_filename)
            else:
                relative_dest_path = os.path.join(base_target_dir, clean_filename)
            copy_plan.append({'source': version_info['original_path'], 'destination': relative_dest_path})
    if register_lookup:
        log(f"Реестр: сопоставлено {matched_via_register} из {len(drawings_map)} чертежей по номеру документа.")
    return copy_plan

def is_ifc_eligible(short_filename):
    """
    Как и на SAP/CC: IFC/IFF (Issued For Construction/Fabrication) — финальный
    статус, кандидат на "последнюю" ревизию (папка Master); IFR (Issued For
    Review) — промежуточный, не кандидат. В отличие от SAP/CC, часть чертежей
    ОЗХ вообще не несёт статусного суффикса в имени — по договорённости
    отсутствие суффикса тоже считается IFC (готово для стройки), а не
    "неизвестно". Дальше среди подходящих ревизий, как обычно, выигрывает
    старшая по `get_revision_sort_key` — буквенная (IFR A, B, C, ...) или
    числовая (IFC 0, 1, 2, ...).
    """
    lower = short_filename.lower()
    if any(marker in lower for marker in ('_ifc', '_iff')):
        return True
    if 'ifr' in lower:
        return False
    return True

def extract_discipline_mark(identifier):
    """
    Марка чертежа (КЖ, КМ, АР, ГП, ТХ, ЭС, ИГДИ, ...) в номерах документов ОЗХ
    почти всегда стоит последним сегментом через дефис (например
    "...-99.01.058-ИГДИ"). Идёт с конца и пропускает чисто цифровые сегменты
    (порядковые номера вроде "-01" в конце), поскольку марка всегда буквенная.
    Если найденный сегмент через пробел содержит ещё и блок/секцию (например
    "АР БЛ1"), берётся только первое слово ("АР") — иначе одна и та же марка
    расползается на отдельные папки по каждому блоку. Возвращает None, если в
    identifier вообще нет дефисов.
    """
    parts = [p.strip() for p in identifier.split('-') if p.strip()]
    for part in reversed(parts):
        if not part.isdigit():
            return part.split(' ', 1)[0]
    return None

def normalize_discipline_mark(mark):
    """
    Схлопывает числовые/блочные варианты одной и той же марки к базовой
    форме ("ЭП1".."ЭП11" -> "ЭП", "СМ.КЖ" -> "СМ"), чтобы совпадать с базовыми
    марками в ozh_config.DISCIPLINE_MARKS при фильтрации — иначе фильтр по
    "ЭП" не находил бы реальные файлы, у которых в имени "ЭП3" или "ЭП.ОЛ".
    """
    if not mark:
        return None
    base = re.split(r'[._]', mark)[0]
    base = re.sub(r'\d+$', '', base)
    base = base.strip().upper()
    return base or None

def build_copy_plan_for_ozh(filepaths, selected_extensions, selected_disciplines, selected_designers, selected_objects, ozh_lookup, cancel_event, status_callback=None, log_callback=None):
    """
    Режим ОЗХ. В отличие от build_copy_plan_from_paths, имя файла само по
    себе не несёт участок/объект, поэтому фильтрация происходит ПОСЛЕ того,
    как для файла определены три независимых факта, а не до:
      - object: из `ozh_lookup` (реестр, если загружен), иначе из
        `contract_data.find_contract_for_identifier()`. Если у совпавшего
        договора несколько объектов (рамочный договор на несколько сайтов)
        и пользователь выбрал `selected_objects`, между кандидатами
        выбираются только пересекающиеся с выбором — если ровно один
        остался, неоднозначность снимается автоматически.
      - discipline: `entry['discipline']` из реестра, если он там есть,
        иначе — `extract_discipline_mark()` по самому номеру документа
        (нормализуется через `normalize_discipline_mark`, чтобы совпадать
        со списком `ozh_config.DISCIPLINE_MARKS`).
      - designer: подрядчик всегда ищется отдельно через `contract_data`,
        независимо от того, откуда взялся объект — так фильтр
        "Проектировщики" работает и для файлов, чей объект дал реестр.
    Файл проходит дальше, только если объект определился И прошёл все три
    фильтра (пустой фильтр = без ограничения по этому измерению); иначе он
    просто не попадает в план копирования — никакой папки "Не распознано"
    больше нет, такие файлы нигде не сохраняются.

    Среди прошедших файлов действует та же логика "последней ревизии", что и
    в build_copy_plan_from_paths: файлы группируются по (объект, дисциплина,
    identifier), и внутри группы файл с самой старшей ревизией среди
    "IFC-приемлемых" (см. is_ifc_eligible — включая чертежи вовсе без
    статусного суффикса) уходит в подпапку Master; As-Built — как обычно,
    в подпапку As-built, с приоритетом над Master; остальные ревизии — прямо
    в Object/Discipline/. Файлы, для которых revision не распознался вообще,
    в сравнение не участвуют и остаются в Object/Discipline/ как есть.
    """
    def log(message):
        if log_callback: log_callback(message)
    def update_status(message):
        if status_callback:
            widget_instance = status_callback.__self__
            if hasattr(widget_instance, 'root'): widget_instance.root.after(0, status_callback, message)
            else: widget_instance.after(0, status_callback, message)
    log("Этап 2 (ОЗХ): Начинаю анализ списка файлов...")
    update_status("Этап 2 (ОЗХ): Анализ структуры...")
    selected_extensions_tuple = tuple(ext.lower() for ext in selected_extensions)
    disciplines_set = {d.upper() for d in selected_disciplines} if selected_disciplines else None
    designers_set = set(selected_designers) if selected_designers else None
    objects_set = set(selected_objects) if selected_objects else None
    total_paths = len(filepaths)
    groups = defaultdict(list)
    matched = 0
    unmatched = 0
    for i, file_path in enumerate(filepaths):
        if i % 500 == 0:
            if cancel_event.is_set(): raise ProcessCancelledError("Анализ прерван пользователем.")
            update_status(f"Этап 2 (ОЗХ): Анализ... Обработано: {i}/{total_paths}")
        filename = os.path.basename(file_path)
        if not filename.lower().endswith(selected_extensions_tuple): continue
        short_filename = shorten_filename(filename)
        short_basename = os.path.splitext(short_filename)[0]
        identifier, revision = split_identifier_and_revision(short_basename)
        entry = ozh_lookup.get(identifier.strip().upper()) if ozh_lookup else None
        contract = contract_data.find_contract_for_identifier(identifier)
        is_as_built_flag = AS_BUILT_SUFFIX.lower() in short_filename.lower()

        discipline_name = normalize_discipline_mark(entry.get('discipline')) if entry else None
        if not discipline_name:
            discipline_name = normalize_discipline_mark(extract_discipline_mark(identifier))

        designer_name = contract['contractor'] if contract else None

        object_name = None
        if entry is not None:
            raw_sheet = entry['object']
            object_candidates = [ozh_config.SHEET_TO_OBJECT.get(raw_sheet, raw_sheet)]
            is_as_built_flag = is_as_built_flag or bool(entry.get('is_as_built'))
        elif contract is not None:
            object_candidates = list(contract['objects'])
        else:
            object_candidates = []
        if objects_set is not None:
            object_candidates = [o for o in object_candidates if o in objects_set]
        if len(object_candidates) == 1:
            object_name = object_candidates[0]
        elif len(object_candidates) > 1:
            object_name = " + ".join(object_candidates) + " (уточнить объект)"

        # Подрядчика contract_data может не знать (номер документа не по схеме
        # KZKRT — например у части "ЖК Химик" встречается своя нумерация вида
        # "212-2059186"), даже когда объект уже уверенно определён реестром.
        # В этом случае designer_name=None не должен блокировать файл — иначе
        # фильтр "Проектировщики" отсеивал бы документы, для которых мы просто
        # не смогли независимо подтвердить подрядчика, хотя объект достоверен.
        matches = (
            object_name is not None
            and (designers_set is None or designer_name is None or designer_name in designers_set)
            and (disciplines_set is None or (discipline_name is not None and discipline_name in disciplines_set))
        )
        if not matches:
            unmatched += 1
            continue
        matched += 1
        group_key = (object_name, discipline_name or 'Без_дисциплины', identifier)
        groups[group_key].append({
            'source': file_path,
            'short_filename': short_filename,
            'revision': revision,
            'is_as_built': is_as_built_flag,
        })
    log(f"Анализ ОЗХ завершен. Прошло фильтры: {matched}. Не прошло (не сохраняется): {unmatched}.")

    copy_plan = []
    for (object_name, discipline_name, identifier), versions in groups.items():
        object_folder = sanitize_foldername(object_name)
        discipline_folder = sanitize_foldername(discipline_name)
        base_target_dir = os.path.join(object_folder, discipline_folder)
        actual_dir = os.path.join(base_target_dir, "Master")
        as_built_dir = os.path.join(base_target_dir, "As-built")
        eligible = [v for v in versions if is_ifc_eligible(v['short_filename'])]
        # Файл вовсе без хвоста ревизии/языка/статуса ("...-BK.pdf") — это и
        # есть "голая" IFC-версия документа (см. is_ifc_eligible: отсутствие
        # суффикса тоже означает IFC), а не что-то, что нужно сравнивать по
        # ревизии с "..._0_A_IFR" — она сама и есть актуальная версия,
        # безусловно выигрывающая у любых IFR-ревизий того же чертежа.
        bare_latest = [v for v in eligible if v['revision'] is None]
        if bare_latest:
            latest_sources = {v['source'] for v in bare_latest}
        else:
            numbered = [v for v in eligible if v['revision'] is not None]
            if numbered:
                best_key = max(get_revision_sort_key(v['revision']) for v in numbered)
                latest_sources = {v['source'] for v in numbered if get_revision_sort_key(v['revision']) == best_key}
            else:
                latest_sources = set()
        for v in versions:
            is_latest = v['source'] in latest_sources
            if v['is_as_built']:
                relative_dest_path = os.path.join(as_built_dir, v['short_filename'])
            elif is_latest:
                relative_dest_path = os.path.join(actual_dir, v['short_filename'])
            else:
                relative_dest_path = os.path.join(base_target_dir, v['short_filename'])
            copy_plan.append({'source': v['source'], 'destination': relative_dest_path})
    return copy_plan

def execute_copy_plan(final_dest_dir, copy_plan, cancel_event, log_callback=None, status_callback=None):
    def log(message):
        if log_callback: log_callback(message)
    def update_status(message):
        if status_callback:
            widget_instance = status_callback.__self__
            if hasattr(widget_instance, 'root'): widget_instance.root.after(0, status_callback, message)
            else: widget_instance.after(0, status_callback, message)
    log("-" * 50)
    log("Этап 3: Начинаю физическое копирование файлов...")
    files_copied = 0
    total_files = len(copy_plan)
    for i, task in enumerate(copy_plan):
        if cancel_event.is_set(): raise ProcessCancelledError("Копирование прервано пользователем.")
        if i % 10 == 0:
            update_status(f"Этап 3: Копирование... ({i}/{total_files})")
        
        source_path = make_long_path_aware(task['source'])
        absolute_dest_path = make_long_path_aware(os.path.join(final_dest_dir, task['destination']))
        
        try:
            os.makedirs(os.path.dirname(absolute_dest_path), exist_ok=True)
            if not os.path.exists(absolute_dest_path):
                shutil.copy2(source_path, absolute_dest_path)
                files_copied += 1
                log(f"Скопирован: {os.path.basename(task['destination'])}")
        except Exception as e:
            log(f"!!! Ошибка при копировании файла !!!")
            log(f"    Источник: {task['source']}")
            log(f"    Назначение: {os.path.join(final_dest_dir, task['destination'])}")
            log(f"    Причина: {e}")

    log(f"Копирование завершено. Скопировано новых файлов: {files_copied}.")