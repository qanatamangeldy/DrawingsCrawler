# app_gui.py
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import threading
import queue
import builtins
import os
import sys

try:
    from PIL import Image, ImageTk
except ImportError:
    root_check = tk.Tk(); root_check.withdraw()
    messagebox.showerror("Ошибка", "Библиотека Pillow не найдена.\nПожалуйста, установите ее командой: pip install Pillow")
    exit()

from dwg_sorting_script import collect_all_filepaths, build_copy_plan_from_paths, build_copy_plan_for_ozh, execute_copy_plan, ProcessCancelledError
from app_config import AREA_DATA, DISCIPLINES, EXTENSIONS
from ozh_config import DISCIPLINE_MARKS, DESIGNERS, OBJECTS
import register_lookup

def resource_path(relative_path):
    try:
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

# --- ЦВЕТОВАЯ ПАЛИТРА В СТИЛЕ MACOS ---
MACOS_BACKGROUND = "#ECECEC"
MACOS_CONTENT_BG = "#FFFFFF"
MACOS_BLUE_ACCENT = "#007AFF"
MACOS_TEXT_COLOR = "#222222"
MACOS_SECONDARY_TEXT = "#666666"
MACOS_BORDER_COLOR = "#C6C6C6"
MACOS_RED = "#FF3B30"
MACOS_GREEN = "#34C759" # <-- ИСПРАВЛЕНИЕ: Добавлена константа для зеленого цвета

class PreviewWindow(tk.Toplevel):
    def __init__(self, parent_app, copy_plan, log_callback):
        super().__init__(parent_app.root)
        self.title("Предпросмотр сортировки")
        self.geometry("900x700")
        self.configure(bg=MACOS_BACKGROUND)
        self.copy_plan, self.log_callback, self.parent_app = copy_plan, log_callback, parent_app
        self.font_normal = ("Segoe UI", 9); self.font_bold = ("Segoe UI", 9, "bold"); self.font_title = ("Segoe UI", 11, "bold")
        self.status_var = tk.StringVar(value=f"Найдено {len(copy_plan)} файлов. Проверьте структуру и нажмите 'Сохранить'.")
        tree_frame = tk.Frame(self, bg=MACOS_BACKGROUND); tree_frame.pack(side="top", fill="both", expand=True, padx=10, pady=(10,5))
        style = ttk.Style(); style.theme_use("clam"); style.configure("Treeview", background=MACOS_CONTENT_BG, foreground=MACOS_TEXT_COLOR, rowheight=22, fieldbackground=MACOS_CONTENT_BG, font=self.font_normal, borderwidth=1, relief="solid"); style.configure("Treeview.Heading", font=self.font_bold, background="#F7F7F7", relief="flat"); style.map('Treeview', background=[('selected', MACOS_BLUE_ACCENT)]); style.map('Treeview.Heading', relief=[('active','flat')])
        self.tree = ttk.Treeview(tree_frame, selectmode="browse"); self.tree.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview); scrollbar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scrollbar.set); self.populate_tree()
        buttons_frame = tk.Frame(self, bg=MACOS_BACKGROUND); buttons_frame.pack(side="bottom", fill="x", padx=10, pady=10)
        self.save_button = tk.Button(buttons_frame, text="Сохранить...", command=self.start_saving, font=self.font_title, bg=MACOS_BLUE_ACCENT, fg=MACOS_CONTENT_BG, activebackground="#0056b3", activeforeground=MACOS_CONTENT_BG, height=1, relief=tk.FLAT, bd=0)
        self.save_button.pack(side="left", expand=True, fill="x", padx=(0, 5), ipady=5)
        self.close_button = tk.Button(buttons_frame, text="Закрыть", command=self.on_close_attempt, font=self.font_title, bg="#DCDCDC", fg=MACOS_TEXT_COLOR, activebackground="#C6C6C6", activeforeground=MACOS_TEXT_COLOR, height=1, relief=tk.FLAT, bd=0)
        self.close_button.pack(side="right", expand=True, fill="x", padx=(5, 0), ipady=5)
        status_bar_frame = tk.Frame(self, bg=MACOS_BACKGROUND, bd=1, relief="solid", highlightbackground=MACOS_BORDER_COLOR); status_bar_frame.pack(side="bottom", fill="x")
        self.status_bar = tk.Label(status_bar_frame, textvariable=self.status_var, anchor="w", padx=10, bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_normal)
        self.status_bar.pack(fill='x')
        self.protocol("WM_DELETE_WINDOW", self.on_close_attempt)
        self.transient(parent_app.root); self.grab_set()

    def populate_tree(self):
        nodes = {}; sorted_plan = sorted(self.copy_plan, key=lambda x: x['destination'])
        for task in sorted_plan:
            path_parts = task['destination'].split(os.sep); parent_id = ""
            for i, part in enumerate(path_parts):
                node_path = os.sep.join(path_parts[:i+1])
                if node_path not in nodes: nodes[node_path] = self.tree.insert(parent_id, "end", text=part, open=False)
                parent_id = nodes[node_path]
    def update_status(self, message): self.status_var.set(message)
    def on_close_attempt(self):
        if self.save_button['state'] == 'disabled':
            if messagebox.askyesno("Подтверждение", "Идет процесс сохранения. Вы уверены, что хотите его прервать?", parent=self):
                self.parent_app.cancel_event.set(); self.destroy()
        else: self.destroy()
    def start_saving(self):
        final_dest_dir_raw = filedialog.askdirectory(title="Выберите ФИНАЛЬНУЮ папку для сохранения")
        if not final_dest_dir_raw: self.update_status("Сохранение отменено пользователем."); return
        final_dest_dir = os.path.normpath(final_dest_dir_raw)
        self.parent_app.cancel_event.clear()
        self.save_button.config(text="Прервать", command=self.parent_app.cancel_processing, bg=MACOS_RED, activebackground="#C4221A")
        self.close_button.config(state="disabled")
        thread = threading.Thread(target=self.run_saving_logic, args=(final_dest_dir,)); thread.start()
    def run_saving_logic(self, final_dest_dir):
        final_status = "Сохранение успешно завершено!"
        try:
            execute_copy_plan(final_dest_dir, self.copy_plan, self.parent_app.cancel_event, self.log_callback, self.update_status)
        except ProcessCancelledError as e:
            final_status = str(e); self.log_callback(f"\nОПЕРАЦИЯ ПРЕРВАНА: {e}", "red")
        except Exception as e:
            final_status = f"Завершено с ошибкой: {e}"; self.log_callback(f"\nКРИТИЧЕСКАЯ ОШИБКА: {e}", "red")
        finally:
            self.parent_app.update_status(final_status)
            if "успешно" in final_status.lower():
                 messagebox.showinfo("Успех", "Все файлы успешно сохранены!", parent=self)
            self.destroy()

class SorterApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Сортировщик чертежей")
        self.root.geometry("800x800")
        self.root.configure(bg=MACOS_BACKGROUND)
        self.font_normal = ("Segoe UI", 9); self.font_bold = ("Segoe UI", 9, "bold"); self.font_title = ("Segoe UI", 11, "bold"); self.font_labelframe = ("Segoe UI", 10, "bold"); self.font_mono = ("Consolas", 10)
        try: self.root.iconbitmap(resource_path("app_icon.ico"))
        except Exception: print("Файл иконки app_icon.ico не найден.")
        self.cancel_event = threading.Event()
        self.eurochem_logo = None
        logo_frame = tk.Frame(root, bg=MACOS_BACKGROUND); logo_frame.pack(pady=10)
        try:
            logo_path = resource_path("eurochem_logo.png")
            img = Image.open(logo_path).resize((180, 50), Image.LANCZOS)
            self.eurochem_logo = ImageTk.PhotoImage(img)
            tk.Label(logo_frame, image=self.eurochem_logo, bg=MACOS_BACKGROUND).pack()
        except Exception as e:
            tk.Label(logo_frame, text="ЕвроХим ОПО", font=("Segoe UI", 14, "bold"), bg=MACOS_BACKGROUND, fg=MACOS_TEXT_COLOR).pack()
            print(f"Ошибка загрузки логотипа: {e}")
        self.source_dir = tk.StringVar()
        self.register_path = tk.StringVar()
        self.ozh_mode_var = tk.BooleanVar()
        self.extension_vars = {ext: tk.BooleanVar(value=(ext == '.pdf')) for ext in EXTENSIONS}
        self.select_all_disciplines_var, self.select_all_main_areas_var, self.select_all_sub_areas_var = (tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar())
        self.status_var = tk.StringVar()
        frame_paths = tk.Frame(root, padx=10, pady=5, bg=MACOS_BACKGROUND)
        frame_paths.pack(fill=tk.X, padx=10)
        tk.Label(frame_paths, text="Папка-источник", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_normal).grid(row=0, column=0, sticky="w", padx=5, pady=0)
        tk.Entry(frame_paths, textvariable=self.source_dir, relief=tk.SOLID, bd=1, font=self.font_normal, bg=MACOS_CONTENT_BG, highlightthickness=1, highlightbackground=MACOS_BORDER_COLOR, highlightcolor=MACOS_BLUE_ACCENT).grid(row=1, column=0, sticky="ew", ipady=4)
        tk.Button(frame_paths, text="Обзор...", command=self.select_source, font=self.font_normal, bg=MACOS_CONTENT_BG, fg=MACOS_TEXT_COLOR, activebackground="#EAEAEA", activeforeground=MACOS_TEXT_COLOR, relief=tk.SOLID, bd=1).grid(row=1, column=1, padx=5, sticky="ew", ipady=2)
        tk.Label(frame_paths, text="Файл реестра (необязательно)", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_normal).grid(row=2, column=0, sticky="w", padx=5, pady=(8,0))
        tk.Entry(frame_paths, textvariable=self.register_path, relief=tk.SOLID, bd=1, font=self.font_normal, bg=MACOS_CONTENT_BG, highlightthickness=1, highlightbackground=MACOS_BORDER_COLOR, highlightcolor=MACOS_BLUE_ACCENT).grid(row=3, column=0, sticky="ew", ipady=4)
        tk.Button(frame_paths, text="Обзор...", command=self.select_register, font=self.font_normal, bg=MACOS_CONTENT_BG, fg=MACOS_TEXT_COLOR, activebackground="#EAEAEA", activeforeground=MACOS_TEXT_COLOR, relief=tk.SOLID, bd=1).grid(row=3, column=1, padx=5, sticky="ew", ipady=2)
        tk.Checkbutton(frame_paths, text="Режим ОЗХ (сортировка по объектам, без разделов/участков)", variable=self.ozh_mode_var, command=self.toggle_ozh_mode, bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).grid(row=4, column=0, columnspan=2, sticky="w", padx=5, pady=(2,0))
        frame_paths.columnconfigure(0, weight=1)
        self.frame_ozh = tk.LabelFrame(root, text="Фильтры ОЗХ (раздел / проектировщик / объект) — реестр необязателен", padx=10, pady=10, bg=MACOS_BACKGROUND, fg=MACOS_TEXT_COLOR, font=self.font_labelframe, relief=tk.SOLID, bd=1)
        self.select_all_ozh_disciplines_var, self.select_all_ozh_designers_var, self.select_all_ozh_objects_var = (tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar())
        tk.Label(self.frame_ozh, text="Раздел(ы)", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_bold).grid(row=0, column=0, sticky="w", padx=5, pady=2)
        tk.Checkbutton(self.frame_ozh, text="Выбрать все", variable=self.select_all_ozh_disciplines_var, command=lambda: self.toggle_select_all(self.ozh_discipline_listbox, self.select_all_ozh_disciplines_var), bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).grid(row=0, column=0, sticky="e", padx=5)
        ozh_discipline_frame = self.create_listbox_with_scrollbar(self.frame_ozh, DISCIPLINE_MARKS); ozh_discipline_frame.grid(row=1, column=0, sticky="nsew", padx=5); self.ozh_discipline_listbox = ozh_discipline_frame.listbox; self.ozh_discipline_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.ozh_discipline_listbox, self.select_all_ozh_disciplines_var))
        tk.Label(self.frame_ozh, text="Проектировщик(и)", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_bold).grid(row=0, column=1, sticky="w", padx=5, pady=2)
        tk.Checkbutton(self.frame_ozh, text="Выбрать все", variable=self.select_all_ozh_designers_var, command=lambda: self.toggle_select_all(self.ozh_designer_listbox, self.select_all_ozh_designers_var), bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).grid(row=0, column=1, sticky="e", padx=5)
        ozh_designer_frame = self.create_listbox_with_scrollbar(self.frame_ozh, DESIGNERS); ozh_designer_frame.grid(row=1, column=1, sticky="nsew", padx=5); self.ozh_designer_listbox = ozh_designer_frame.listbox; self.ozh_designer_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.ozh_designer_listbox, self.select_all_ozh_designers_var))
        tk.Label(self.frame_ozh, text="Объект(ы)", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_bold).grid(row=0, column=2, sticky="w", padx=5, pady=2)
        tk.Checkbutton(self.frame_ozh, text="Выбрать все", variable=self.select_all_ozh_objects_var, command=lambda: self.toggle_select_all(self.ozh_object_listbox, self.select_all_ozh_objects_var), bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).grid(row=0, column=2, sticky="e", padx=5)
        ozh_object_frame = self.create_listbox_with_scrollbar(self.frame_ozh, OBJECTS); ozh_object_frame.grid(row=1, column=2, sticky="nsew", padx=5); self.ozh_object_listbox = ozh_object_frame.listbox; self.ozh_object_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.ozh_object_listbox, self.select_all_ozh_objects_var))
        self.frame_ozh.rowconfigure(1, weight=1); self.frame_ozh.columnconfigure(0, weight=1); self.frame_ozh.columnconfigure(1, weight=1); self.frame_ozh.columnconfigure(2, weight=1)
        tk.Label(self.frame_ozh, text="Реестр (если выбран выше) уточняет объект/дисциплину/статус там, где совпал номер документа; без него — по зашитому списку договоров (contract_data.py) через номер договора в имени файла.", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_normal, wraplength=650, justify="left").grid(row=2, column=0, columnspan=3, sticky="w", pady=(8,0))
        self.frame_discipline_area = tk.LabelFrame(root, text="Фильтры (раздел / участок / объект)", padx=10, pady=10, bg=MACOS_BACKGROUND, fg=MACOS_TEXT_COLOR, font=self.font_labelframe, relief=tk.SOLID, bd=1)
        tk.Label(self.frame_discipline_area, text="Раздел(ы)", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_bold).grid(row=0, column=0, sticky="w", padx=5, pady=2)
        tk.Checkbutton(self.frame_discipline_area, text="Выбрать все", variable=self.select_all_disciplines_var, command=lambda: self.toggle_select_all(self.discipline_listbox, self.select_all_disciplines_var), bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).grid(row=0, column=0, sticky="e", padx=5)
        discipline_frame = self.create_listbox_with_scrollbar(self.frame_discipline_area, DISCIPLINES); discipline_frame.grid(row=1, column=0, sticky="nsew", padx=5); self.discipline_listbox = discipline_frame.listbox; self.discipline_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.discipline_listbox, self.select_all_disciplines_var))
        tk.Label(self.frame_discipline_area, text="Участок(ки)", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_bold).grid(row=0, column=1, sticky="w", padx=5, pady=2)
        tk.Checkbutton(self.frame_discipline_area, text="Выбрать все", variable=self.select_all_main_areas_var, command=lambda: self.toggle_select_all(self.main_area_listbox, self.select_all_main_areas_var), bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).grid(row=0, column=1, sticky="e", padx=5)
        main_area_frame = self.create_listbox_with_scrollbar(self.frame_discipline_area, list(AREA_DATA.keys())); main_area_frame.grid(row=1, column=1, sticky="nsew", padx=5); self.main_area_listbox = main_area_frame.listbox; self.main_area_listbox.bind('<<ListboxSelect>>', self.update_sub_area_listbox); self.main_area_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.main_area_listbox, self.select_all_main_areas_var), add='+')
        tk.Label(self.frame_discipline_area, text="Объект(ы)", bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_bold).grid(row=0, column=2, sticky="w", padx=5, pady=2)
        tk.Checkbutton(self.frame_discipline_area, text="Выбрать все", variable=self.select_all_sub_areas_var, command=lambda: self.toggle_select_all(self.sub_area_listbox, self.select_all_sub_areas_var), bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).grid(row=0, column=2, sticky="e", padx=5)
        sub_area_frame = self.create_listbox_with_scrollbar(self.frame_discipline_area, []); sub_area_frame.grid(row=1, column=2, sticky="nsew", padx=5); self.sub_area_listbox = sub_area_frame.listbox; self.sub_area_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.sub_area_listbox, self.select_all_sub_areas_var))
        self.frame_discipline_area.rowconfigure(1, weight=1); self.frame_discipline_area.columnconfigure(0, weight=1); self.frame_discipline_area.columnconfigure(1, weight=1); self.frame_discipline_area.columnconfigure(2, weight=1)
        self.frame_extensions = tk.LabelFrame(root, text="Расширения", padx=10, pady=8, bg=MACOS_BACKGROUND, fg=MACOS_TEXT_COLOR, font=self.font_labelframe, relief=tk.SOLID, bd=1)
        self.frame_extensions.pack(fill=tk.X, padx=10, pady=5)
        for ext in EXTENSIONS: tk.Checkbutton(self.frame_extensions, text=ext, variable=self.extension_vars[ext], bg=MACOS_BACKGROUND, font=self.font_normal, selectcolor=MACOS_CONTENT_BG, activebackground=MACOS_BACKGROUND).pack(side=tk.LEFT, padx=5)
        self.frame_discipline_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=5, before=self.frame_extensions)
        main_buttons_frame = tk.Frame(root, bg=MACOS_BACKGROUND); main_buttons_frame.pack(pady=10, fill=tk.X, padx=10)
        self.start_button = tk.Button(main_buttons_frame, text="Анализ и предпросмотр", command=self.start_processing, font=self.font_title, bg=MACOS_BLUE_ACCENT, fg=MACOS_CONTENT_BG, activebackground="#0056b3", activeforeground=MACOS_CONTENT_BG, height=1, relief=tk.FLAT, bd=0)
        self.start_button.pack(side="left", expand=True, fill="x", padx=(0, 5), ipady=5)
        self.exit_button = tk.Button(main_buttons_frame, text="Завершить", command=root.destroy, font=self.font_title, bg="#DCDCDC", fg=MACOS_TEXT_COLOR, activebackground="#C6C6C6", activeforeground=MACOS_TEXT_COLOR, height=1, relief=tk.FLAT, bd=0)
        self.exit_button.pack(side="right", expand=True, fill="x", padx=(5, 0), ipady=5)
        self.log_area = scrolledtext.ScrolledText(root, wrap=tk.WORD, height=15, relief=tk.SOLID, bd=1, font=self.font_mono, bg=MACOS_CONTENT_BG, fg=MACOS_TEXT_COLOR, highlightthickness=1, highlightbackground=MACOS_BORDER_COLOR, highlightcolor=MACOS_BLUE_ACCENT)
        self.log_area.pack(pady=5, padx=10, expand=True, fill=tk.BOTH)
        
        # --- ИСПРАВЛЕНИЕ: Используем правильные переменные из новой палитры ---
        self.log_area.tag_config("green", foreground=MACOS_GREEN)
        self.log_area.tag_config("red", foreground=MACOS_RED)
        self.log_area.tag_config("normal", foreground=MACOS_TEXT_COLOR)

        status_bar_frame = tk.Frame(root, bg=MACOS_BACKGROUND, bd=1, relief="solid", highlightbackground=MACOS_BORDER_COLOR); status_bar_frame.pack(side="bottom", fill="x")
        self.status_bar = tk.Label(status_bar_frame, textvariable=self.status_var, anchor="w", padx=10, bg=MACOS_BACKGROUND, fg=MACOS_SECONDARY_TEXT, font=self.font_normal)
        self.status_bar.pack(fill='x')
        self.update_status("Готово к работе...")
        self.log_queue = queue.Queue(); self.root.after(100, self.process_log_queue)
    def toggle_ozh_mode(self):
        if self.ozh_mode_var.get():
            self.frame_discipline_area.pack_forget()
            self.frame_ozh.pack(fill=tk.X, padx=10, pady=(0,5), before=self.frame_extensions)
        else:
            self.frame_ozh.pack_forget()
            self.frame_discipline_area.pack(fill=tk.BOTH, expand=True, padx=10, pady=5, before=self.frame_extensions)
    def start_processing(self):
        source = self.source_dir.get(); register_path = self.register_path.get().strip(); ozh_mode = self.ozh_mode_var.get(); extensions = [ext for ext, var in self.extension_vars.items() if var.get()]
        if ozh_mode:
            ozh_disciplines = [self.ozh_discipline_listbox.get(i) for i in self.ozh_discipline_listbox.curselection()]
            ozh_designers = [self.ozh_designer_listbox.get(i) for i in self.ozh_designer_listbox.curselection()]
            ozh_objects = [self.ozh_object_listbox.get(i) for i in self.ozh_object_listbox.curselection()]
            if not all([source, ozh_disciplines, ozh_designers, ozh_objects, extensions]):
                messagebox.showwarning("Внимание", "Необходимо выбрать исходную папку и хотя бы по одному значению в каждом списке (раздел/проектировщик/объект). Файл реестра — по желанию."); return
        else:
            disciplines = [self.discipline_listbox.get(i) for i in self.discipline_listbox.curselection()]; main_areas_full = [self.main_area_listbox.get(i) for i in self.main_area_listbox.curselection()]; main_areas = [key.split(' ')[0] for key in main_areas_full]; sub_areas = [self.sub_area_listbox.get(i) for i in self.sub_area_listbox.curselection()]
            if not all([source, disciplines, main_areas, sub_areas, extensions]):
                messagebox.showwarning("Внимание", "Необходимо выбрать исходную папку и хотя бы по одному фильтру в каждом списке."); return
        self.log_area.delete('1.0', tk.END); self.cancel_event.clear()
        self.start_button.config(text="Прервать", command=self.cancel_processing, bg=MACOS_RED, activebackground="#C4221A")
        self.exit_button.config(state=tk.DISABLED)
        if ozh_mode:
            thread = threading.Thread(target=self.run_analysis_logic_ozh, args=(source, extensions, register_path, ozh_disciplines, ozh_designers, ozh_objects)); thread.start()
        else:
            thread = threading.Thread(target=self.run_analysis_logic, args=(source, extensions, disciplines, main_areas, sub_areas, register_path)); thread.start()
    def cancel_processing(self):
        self.log("Получен сигнал прерывания...", "red"); self.update_status("Прерывание процесса...")
        self.cancel_event.set()
    def run_analysis_logic(self, source, extensions, disciplines, main_areas, sub_areas, register_path=""):
        final_status = "Анализ завершен. Откройте окно предпросмотра."
        copy_plan = None
        try:
            reg_lookup = None
            if register_path:
                self.update_status("Загрузка реестра..."); self.log(f"Загружаю реестр: {register_path}")
                reg_lookup = register_lookup.load_sap_register(register_path, log_callback=self.log)
                self.log(f"Реестр загружен, документов в справочнике: {len(reg_lookup)}.")
            all_filepaths = collect_all_filepaths(source, self.cancel_event, self.update_status, self.log)
            copy_plan = build_copy_plan_from_paths(all_filepaths, extensions, disciplines, main_areas, sub_areas, self.cancel_event, self.update_status, self.log, register_lookup=reg_lookup)
        except ProcessCancelledError as e:
            final_status = str(e); self.log(f"\nОПЕРАЦИЯ ПРЕРВАНА: {e}", "red")
        except Exception as e:
            self.log(f"\nКРИТИЧЕСКАЯ ОШИБКА: {e}", "red"); final_status = f"Завершено с ошибкой: {e}"
        finally:
            self.start_button.config(text="Анализ и предпросмотр", command=self.start_processing, bg=MACOS_BLUE_ACCENT, activebackground="#0056b3")
            self.exit_button.config(state=tk.NORMAL)
            self.root.after(0, self.update_status, final_status)
            if copy_plan is not None:
                self.root.after(0, self.show_preview_window, copy_plan)
    def run_analysis_logic_ozh(self, source, extensions, register_path, ozh_disciplines, ozh_designers, ozh_objects):
        final_status = "Анализ завершен. Откройте окно предпросмотра."
        copy_plan = None
        try:
            ozh_lookup = None
            if register_path:
                self.update_status("Загрузка реестра ОЗХ..."); self.log(f"Загружаю реестр ОЗХ: {register_path}")
                ozh_lookup = register_lookup.load_ozh_register(register_path, log_callback=self.log)
                self.log(f"Реестр ОЗХ загружен, документов в справочнике: {len(ozh_lookup)}.")
            else:
                self.log("Реестр не выбран — объект/дисциплина определяются по зашитым договорам (contract_data.py) и по имени файла.")
            all_filepaths = collect_all_filepaths(source, self.cancel_event, self.update_status, self.log)
            copy_plan = build_copy_plan_for_ozh(all_filepaths, extensions, ozh_disciplines, ozh_designers, ozh_objects, ozh_lookup, self.cancel_event, self.update_status, self.log)
        except ProcessCancelledError as e:
            final_status = str(e); self.log(f"\nОПЕРАЦИЯ ПРЕРВАНА: {e}", "red")
        except Exception as e:
            self.log(f"\nКРИТИЧЕСКАЯ ОШИБКА: {e}", "red"); final_status = f"Завершено с ошибкой: {e}"
        finally:
            self.start_button.config(text="Анализ и предпросмотр", command=self.start_processing, bg=MACOS_BLUE_ACCENT, activebackground="#0056b3")
            self.exit_button.config(state=tk.NORMAL)
            self.root.after(0, self.update_status, final_status)
            if copy_plan is not None:
                self.root.after(0, self.show_preview_window, copy_plan)
    def show_preview_window(self, copy_plan):
        if not copy_plan: messagebox.showinfo("Информация", "Не найдено файлов для обработки по заданным фильтрам.", parent=self.root); return
        PreviewWindow(self, copy_plan, self.log)
    def create_listbox_with_scrollbar(self, parent, data):
        frame = tk.Frame(parent, relief=tk.SOLID, bd=1, bg=MACOS_CONTENT_BG)
        listbox = tk.Listbox(frame, selectmode="extended", height=6, exportselection=False, bg=MACOS_CONTENT_BG, fg=MACOS_TEXT_COLOR, selectbackground=MACOS_BLUE_ACCENT, selectforeground=MACOS_CONTENT_BG, relief=tk.FLAT, font=self.font_normal, borderwidth=0, highlightthickness=0)
        for item in data: listbox.insert(tk.END, item)
        scrollbar = tk.Scrollbar(frame, orient="vertical", command=listbox.yview)
        listbox.config(yscrollcommand=scrollbar.set); scrollbar.pack(side="right", fill="y"); listbox.pack(side="left", fill="both", expand=True)
        frame.listbox = listbox
        return frame
    def toggle_select_all(self, listbox, var):
        if var.get(): listbox.select_set(0, tk.END)
        else: listbox.select_clear(0, tk.END)
        listbox.event_generate("<<ListboxSelect>>")
    def update_select_all_checkbox(self, listbox, var):
        total_items, selected_items = listbox.size(), len(listbox.curselection())
        if selected_items == total_items and total_items > 0: var.set(True)
        else: var.set(False)
    def update_sub_area_listbox(self, event=None):
        selected_main_areas_full = [self.main_area_listbox.get(i) for i in self.main_area_listbox.curselection()]
        valid_sub_areas = set()
        for area_full in selected_main_areas_full: valid_sub_areas.update(AREA_DATA.get(area_full, []))
        self.sub_area_listbox.delete(0, tk.END)
        for sub_area in sorted(list(valid_sub_areas)): self.sub_area_listbox.insert(tk.END, sub_area)
        self.select_all_sub_areas_var.set(False)
    def select_source(self):
        dir_path_raw = filedialog.askdirectory(title="Выберите СЕТЕВУЮ папку-источник")
        if dir_path_raw: self.source_dir.set(os.path.normpath(dir_path_raw))
    def select_register(self):
        file_path = filedialog.askopenfilename(title="Выберите файл реестра (Transmittals / ОЗХ)", filetypes=[("Excel файлы", "*.xlsx")])
        if file_path: self.register_path.set(os.path.normpath(file_path))
    def log(self, message, tag="normal"): self.log_queue.put((message, tag))
    def process_log_queue(self):
        try:
            while True:
                message, tag = self.log_queue.get_nowait()
                self.log_area.insert(tk.END, str(message) + "\n", tag)
                self.log_area.see(tk.END)
        except queue.Empty: pass
        self.root.after(100, self.process_log_queue)
    def update_status(self, message):
        self.status_var.set(message)