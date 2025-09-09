# dwg_sorting_script.py
import os
import shutil
import time
import re
from collections import defaultdict

RESERVED_NAMES = {'CON', 'PRN', 'AUX', 'NUL', 'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9', 'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9'}
LATEST_STATUS_SUFFIXES = ('_IFC', '_IFF', 'IFR')

# --- Вспомогательные функции (без изменений) ---
def sanitize_foldername(name):
    if name.upper() in RESERVED_NAMES: return name + "_"
    return name
def shorten_filename(filename):
    basename, extension = os.path.splitext(filename)
    match = re.search(r'(.+?(_EN_|_RU_)[A-Z]{3})', basename)
    if match: short_basename = match.group(1)
    else:
        fallback_match = re.search(r'(.+?_I[A-Z]{2})', basename)
        if fallback_match: short_basename = fallback_match.group(1)
        else: short_basename = basename.split(' ', 1)[0]
    return short_basename + extension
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

# --- КЛЮЧЕВОЕ ИЗМЕНЕНИЕ: ОБНОВЛЕННАЯ ЛОГИКА СОРТИРОВКИ РЕВИЗИЙ ---
def get_revision_sort_key(revision):
    """
    Создает ключ для правильной сортировки версий.
    Иерархия: Буквы (A,B,..) < Локальные (L1,L2,..) < Цифры (0,1,..)
    """
    revision_upper = revision.upper()
    
    # Уровень 2: Финальные ревизии (самый высокий приоритет)
    if revision.isdigit():
        return (2, int(revision))
    
    # Уровень 1: Локальные адаптации (средний приоритет)
    if revision_upper.startswith('L') and revision[1:].isdigit():
        return (1, int(revision[1:]))
        
    # Уровень 0: Предварительные ревизии (самый низкий приоритет)
    return (0, revision_upper)
# -----------------------------------------------------------------
    
class ProcessCancelledError(Exception):
    pass

def make_long_path_aware(path):
    if not path or path.startswith("\\\\?\\"): return path
    path = os.path.abspath(os.path.normpath(path))
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path

# --- ОСНОВНЫЕ ФУНКЦИИ (без изменений) ---
def collect_all_filepaths(source_dir, cancel_event, status_callback=None, log_callback=None):
    def log(message):
        if log_callback: log_callback(message)
    def update_status(message):
        if status_callback:
            widget_instance = status_callback.__self__
            if hasattr(widget_instance, 'root'): widget_instance.root.after(0, status_callback, message)
            else: widget_instance.after(0, status_callback, message)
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

def build_copy_plan_from_paths(filepaths, selected_extensions, selected_disciplines, selected_main_areas, selected_sub_areas, cancel_event, status_callback=None, log_callback=None):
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
    selected_sub_areas_set = {sa.upper() for sa in selected_sub_areas}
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
            if file_parts[1].upper() not in selected_main_areas_set: continue
            if file_parts[2].upper() not in selected_sub_areas_set: continue
        except IndexError: continue
        short_filename_with_ext = shorten_filename(filename)
        info = parse_drawing_info(short_filename_with_ext)
        if not info: continue
        info['original_path'] = file_path
        info['short_filename'] = short_filename_with_ext
        drawings_map[info['identifier']].append(info)
    log(f"Анализ завершен. Найдено {len(drawings_map)} уникальных чертежей.")
    copy_plan = []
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
        base_info = versions[0]
        main_area_folder, sub_area_folder, discipline_folder = (sanitize_foldername(base_info['main_area']), 
                                                                 sanitize_foldername(base_info['sub_area']), 
                                                                 sanitize_foldername(base_info['discipline']))
        base_target_dir = os.path.join(main_area_folder, sub_area_folder, discipline_folder)
        actual_dir = os.path.join(base_target_dir, "Актуальные")
        for version_info in versions:
            is_latest = (version_info['revision'] == latest_rev_str)
            relative_dest_path = os.path.join(actual_dir, version_info['short_filename']) if is_latest else os.path.join(base_target_dir, version_info['short_filename'])
            copy_plan.append({'source': version_info['original_path'], 'destination': relative_dest_path})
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