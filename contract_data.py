# contract_data.py
# Статический список договоров ОЗХ (площадка OSBL), вручную сведённый по
# состоянию на 2026-08-26 из "Реестр договоров_OSBL 2026.07.22.xlsx" и
# перекрёстной сверки с реальными номерами документов в
# "ОЗХ_REGISTER_technical.xlsx". Номер договора встроен в номер документа
# (например "Е530-0001-KZKRT.24.555-01-99.01.089-ПЖ-ППР-01" содержит
# "KZKRT.24.555"), поэтому по нему можно определить объект и подрядчика даже
# без загруженного реестра — это резервный (fallback) источник для режима ОЗХ,
# а не замена реестра: когда реестр загружен и по номеру документа находится
# запись, она имеет приоритет (в ней есть discipline/rev/status, которых
# здесь нет).
#
# Категория "Категория" в реестре договоров (ПИР/СМР/Услуги) ненадёжна для
# определения EPC-подрядчиков — как минимум два найденных EPC-договора
# (Бедел Курылыс, Юсталькон) закатегоризированы по-разному, и только текст в
# "Описание объема работ/услуг" выдаёт их двойную роль. Пометка "role" ниже —
# результат ручной проверки, а не автоматической классификации.
#
# Реестр договоров обновляется отдельно от этого файла — при появлении новых
# договоров или изменении объектов этот список нужно дополнить вручную.
# `ozh_config.py` строит из этого списка статичные справочники для фильтров
# GUI (DESIGNERS, OBJECTS).

import re

CONTRACTS = [
    {"contract_no": "KZKRT.24.411A", "contractor": "S.S. Project Group ТОО", "role": "ПИР", "objects": ["Химик"]},
    {"contract_no": "KZKRT.24.490А", "contractor": "S.S. Project Group ТОО", "role": "ПИР", "objects": ["Химик"]},
    {"contract_no": "KZKRT.25.163", "contractor": "S.S. Project Group ТОО", "role": "ПИР", "objects": ["Химик"]},
    {"contract_no": "KZKRT.25.692", "contractor": "S.S. Project Group ТОО", "role": "ПИР", "objects": ["Беркуты"]},
    {"contract_no": "KZKRT.24.434A", "contractor": "Kazmintech Engineering ТОО", "role": "ПИР (рамочный)",
     "objects": ["Нагорная канава", "Кабельная эстакада", "Топливоснабжение"]},
    {"contract_no": "KZKRT.25.240", "contractor": "Kazmintech Engineering ТОО", "role": "ПИР", "objects": ["Пруд-испаритель"]},
    {"contract_no": "KZKRT.24.481", "contractor": "АНТАЛ ТОО", "role": "ПИР", "objects": ["Полигон ОРО"]},
    {"contract_no": "KZKRT.25.159", "contractor": "АСПМК-519 ТОО", "role": "ПИР", "objects": ["Внешнее электроснабжение"]},
    {"contract_no": "KZKRT.25.749", "contractor": "КазНИИЖТ ТОО", "role": "ПИР", "objects": ["ЖДИ"]},
    {"contract_no": "KZKRT.24.555", "contractor": "Бедел Курылыс ТОО", "role": "EPC (ПИР+СМР)", "objects": ["ЖДИ"]},
    {"contract_no": "KZKRT-26/101А", "contractor": "Юсталькон ТОО", "role": "EPC (ПИР+СМР+авторский надзор)",
     "objects": ["Внешн.ЭС_Кабэстакада"]},
    {"contract_no": "KZKRT.25.940", "contractor": "Бедел Курылыс ТОО", "role": "СМР", "objects": ["Химик"]},
    {"contract_no": "KZKRT.24.412", "contractor": "BLDG CONSTRUCTION ТОО", "role": "СМР", "objects": ["Химик"]},
    {"contract_no": "KZKRT.24.595", "contractor": "Эргономика НПФ ТОО", "role": "СМР", "objects": ["Беркуты"]},
    {"contract_no": "KZKRT.25.277", "contractor": "Достык-Строй-Астана ТОО", "role": "СМР", "objects": ["Топливоснабжение"]},
]


def _normalize(value):
    cleaned = re.sub(r'[^A-Za-zА-Яа-я0-9]', '', str(value)).upper()
    return cleaned.translate(str.maketrans('АВЕКМНОРСТУХ', 'ABEKMHOPCTYX'))


def find_contract_for_identifier(identifier):
    """
    Ищет среди CONTRACTS договор, чей номер встречается подстрокой внутри
    identifier (обычно это номер документа без хвоста ревизии/языка/статуса).
    Возвращает запись из CONTRACTS или None. Если номер договора совпадает у
    нескольких контрактов (не должно происходить при корректных данных),
    возвращается первый найденный.
    """
    norm_id = _normalize(identifier)
    if not norm_id:
        return None
    for contract in CONTRACTS:
        if _normalize(contract["contract_no"]) in norm_id:
            return contract
    return None
