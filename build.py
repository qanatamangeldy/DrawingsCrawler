# build.py
import PyInstaller.__main__
import os
import shutil

# --- НАСТРОЙКИ СБОРКИ ---
APP_NAME = "EurochemSorter"
ENTRY_POINT_SCRIPT = "main.py"
ICON_FILE = "app_icon.ico"

# Список файлов-ресурсов, которые нужно включить в .exe
# PyInstaller автоматически найдет другие .py файлы, поэтому их тут указывать не нужно.
DATA_FILES_TO_ADD = [
    "eurochem_logo.png",
    "app_icon.ico"
]
# -------------------------

def build():
    """
    Основная функция для очистки, сборки и вывода результата.
    """
    print("--- 1. Очистка предыдущих сборок... ---")
    # Удаляем старые папки, чтобы сборка была чистой
    if os.path.exists('build'):
        shutil.rmtree('build')
    if os.path.exists('dist'):
        shutil.rmtree('dist')
    if os.path.exists(f'{APP_NAME}.spec'):
        os.remove(f'{APP_NAME}.spec')
    
    print("--- 2. Формирование команды для PyInstaller... ---")
    
    # Собираем список аргументов для PyInstaller
    pyinstaller_args = [
        '--onefile',
        '--windowed',
        f'--name={APP_NAME}',
        f'--icon={ICON_FILE}',
    ]

    # Добавляем все файлы данных
    for file_name in DATA_FILES_TO_ADD:
        if os.path.exists(file_name):
            # Формат для PyInstaller: "source:destination_in_bundle"
            # ":" для Windows, ";" для Linux/macOS. Точка означает корень.
            separator = ':' if os.name == 'nt' else ':' # В PyInstaller 6+ разделитель всегда ':'
            pyinstaller_args.append(f'--add-data={file_name}{separator}.')
            print(f"Добавляем файл ресурса: {file_name}")
        else:
            print(f"ПРЕДУПРЕЖДЕНИЕ: Файл ресурса '{file_name}' не найден и будет пропущен.")

    # Добавляем главный .py файл в конец
    pyinstaller_args.append(ENTRY_POINT_SCRIPT)

    print("\nКоманда для PyInstaller будет выглядеть так:\n" + "-"*30)
    print(f"pyinstaller {' '.join(pyinstaller_args)}")
    print("-" * 30 + "\n")

    try:
        print(f"--- 3. Запуск сборки '{APP_NAME}.exe'... ---")
        # Запускаем сборку с помощью API PyInstaller
        PyInstaller.__main__.run(pyinstaller_args)
        
        print("\n" + "="*50)
        print(">>> СБОРКА УСПЕШНО ЗАВЕРШЕНА! <<<")
        print(f">>> Ищите ваш файл в папке: {os.path.join(os.getcwd(), 'dist')}")
        print("="*50)
        
    except Exception as e:
        print("\n" + "!"*50)
        print("!!! ПРОИЗОШЛА ОШИБКА ВО ВРЕМЯ СБОРКИ !!!")
        print(e)
        print("!"*50)

if __name__ == "__main__":
    build()