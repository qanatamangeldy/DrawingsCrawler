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
    root_check = tk.Tk()
    root_check.withdraw()
    messagebox.showerror("Ошибка", "Библиотека Pillow не найдена.\nПожалуйста, установите ее командой: pip install Pillow")
    exit()

from dwg_sorting_script import collect_all_filepaths, build_copy_plan_from_paths, execute_copy_plan, ProcessCancelledError
from app_config import AREA_DATA, DISCIPLINES, EXTENSIONS

def resource_path(relative_path):
    """ Получает абсолютный путь к ресурсу, работает как в режиме разработки, так и в .exe """
    try:
        # PyInstaller создает временную папку и сохраняет путь в _MEIPASS
        base_path = sys._MEIPASS
    except Exception:
        base_path = os.path.abspath(".")
    return os.path.join(base_path, relative_path)

# --- ЦВЕТОВАЯ ПАЛИТРА ---
BRAND_BLUE = "#053868"  # RGB: 5 / 56 / 104
BRAND_WHITE = "#FFFFFF"
BRAND_GRAY = "#F0F0F0"
BRAND_LIGHT_GRAY = "#E0E0E0" # Для небольших акцентов
BRAND_TEXT_COLOR = "#333333" # Почти черный для лучшей читаемости
BRAND_RED = "#D32F2F"

class PreviewWindow(tk.Toplevel):
    def __init__(self, parent_app, copy_plan, log_callback):
        super().__init__(parent_app.root)
        self.title("Предпросмотр сортировки")
        self.geometry("900x700")
        self.configure(bg=BRAND_GRAY)
        
        self.copy_plan = copy_plan
        self.log_callback = log_callback
        self.parent_app = parent_app
        
        # Шрифты
        self.font_normal = ("Proxima Nova", 10)
        self.font_bold = ("Proxima Nova", 10, "bold")
        self.font_title = ("Proxima Nova", 12, "bold")

        self.status_var = tk.StringVar(value=f"Найдено {len(copy_plan)} файлов. Проверьте структуру и нажмите 'Сохранить'.")

        tree_frame = tk.Frame(self, bg=BRAND_GRAY)
        tree_frame.pack(side="top", fill="both", expand=True, padx=10, pady=10)
        
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", background=BRAND_WHITE, foreground=BRAND_TEXT_COLOR, rowheight=25, fieldbackground=BRAND_WHITE, font=self.font_normal, borderwidth=0)
        style.configure("Treeview.Heading", font=self.font_bold)
        style.map('Treeview', background=[('selected', BRAND_BLUE)], foreground=[('selected', BRAND_WHITE)])
        
        self.tree = ttk.Treeview(tree_frame, selectmode="browse") # selectmode "browse" для более простого выделения одной строки
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        scrollbar.pack(side="right", fill="y")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.populate_tree()

        buttons_frame = tk.Frame(self, bg=BRAND_GRAY)
        buttons_frame.pack(side="bottom", fill="x", padx=10, pady=10)
        
        # Кнопки в окне предпросмотра
        self.save_button = tk.Button(buttons_frame, text="Сохранить...", command=self.start_saving, font=self.font_title, bg=BRAND_BLUE, fg=BRAND_WHITE, activebackground=BRAND_BLUE, activeforeground=BRAND_WHITE, height=2, relief=tk.FLAT)
        self.save_button.pack(side="left", expand=True, fill="x", padx=(0, 5))
        
        self.close_button = tk.Button(buttons_frame, text="Закрыть", command=self.on_close_attempt, font=self.font_title, bg=BRAND_WHITE, fg=BRAND_BLUE, activebackground=BRAND_LIGHT_GRAY, activeforeground=BRAND_BLUE, height=2, relief=tk.FLAT, bd=1)
        self.close_button.pack(side="right", expand=True, fill="x", padx=(5, 0))
        
        self.status_bar = tk.Label(self, textvariable=self.status_var, relief=tk.RIDGE, bd=1, anchor="w", padx=10, bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_normal)
        self.status_bar.pack(side="bottom", fill="x")
        
        self.protocol("WM_DELETE_WINDOW", self.on_close_attempt)
        self.transient(parent_app.root)
        self.grab_set()

    def populate_tree(self):
        nodes = {}
        sorted_plan = sorted(self.copy_plan, key=lambda x: x['destination'])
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
                self.parent_app.cancel_event.set()
                self.destroy()
        else:
            self.destroy()

    def start_saving(self):
        final_dest_dir_raw = filedialog.askdirectory(title="Выберите ФИНАЛЬНУЮ папку для сохранения")
        if not final_dest_dir_raw:
            self.update_status("Сохранение отменено пользователем."); return
        
        final_dest_dir = os.path.normpath(final_dest_dir_raw)
        
        self.parent_app.cancel_event.clear()
        self.save_button.config(text="Прервать", command=self.parent_app.cancel_processing, bg=BRAND_RED, activebackground=BRAND_RED)
        self.close_button.config(state="disabled")
        thread = threading.Thread(target=self.run_saving_logic, args=(final_dest_dir,))
        thread.start()

    def run_saving_logic(self, final_dest_dir):
        final_status = "Сохранение успешно завершено!"
        try:
            execute_copy_plan(final_dest_dir, self.copy_plan, self.parent_app.cancel_event, self.log_callback, self.update_status)
        except ProcessCancelledError as e:
            final_status = str(e); self.log_callback(f"\nОПЕРАЦИЯ ПРЕРВАНА: {e}")
        except Exception as e:
            final_status = f"Завершено с ошибкой: {e}"; self.log_callback(f"\nКРИТИЧЕСКАЯ ОШИБКА: {e}")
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
        self.root.configure(bg=BRAND_GRAY)

        # Шрифты
        self.font_normal = ("Proxima Nova", 10)
        self.font_bold = ("Proxima Nova", 10, "bold")
        self.font_title = ("Proxima Nova", 12, "bold")
        self.font_labelframe = ("Proxima Nova", 11, "bold")

        try:
            # --- ИЗМЕНЕНИЕ: Используем resource_path для иконки ---
            self.root.iconbitmap(resource_path("app_icon.ico"))
        except Exception:
            print("Файл иконки app_icon.ico не найден.")
        self.cancel_event = threading.Event()
        self.eurochem_logo = None
        logo_frame = tk.Frame(root, bg=BRAND_GRAY); logo_frame.pack(pady=10)
        try:
            # --- ИЗМЕНЕНИЕ: Используем resource_path для логотипа ---
            logo_path = resource_path("eurochem_logo.png")
            img = Image.open(logo_path).resize((180, 50), Image.LANCZOS)
            self.eurochem_logo = ImageTk.PhotoImage(img)
            tk.Label(logo_frame, image=self.eurochem_logo, bg=BRAND_GRAY).pack()
        except Exception as e:
            tk.Label(logo_frame, text="ЕвроХим ОПО", font=self.font_title, bg=BRAND_GRAY, fg=BRAND_BLUE).pack()
            print(f"Ошибка загрузки логотипа: {e}")

        self.source_dir = tk.StringVar()
        self.extension_vars = {ext: tk.BooleanVar(value=(ext == '.pdf')) for ext in EXTENSIONS}
        self.select_all_disciplines_var, self.select_all_main_areas_var, self.select_all_sub_areas_var = (tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar())
        self.status_var = tk.StringVar()

        frame_paths = tk.Frame(root, padx=10, pady=10, bg=BRAND_GRAY)
        frame_paths.pack(fill=tk.X, padx=10)
        tk.Label(frame_paths, text="Сетевая папка (Источник):", bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_bold).grid(row=0, column=0, sticky="w", padx=5, pady=5)
        tk.Entry(frame_paths, textvariable=self.source_dir, relief=tk.FLAT, bd=1, font=self.font_normal, bg=BRAND_WHITE).grid(row=0, column=1, sticky="ew")
        tk.Button(frame_paths, text="Обзор...", command=self.select_source, font=self.font_normal, bg=BRAND_WHITE, fg=BRAND_BLUE, activebackground=BRAND_LIGHT_GRAY, activeforeground=BRAND_BLUE, relief=tk.FLAT, bd=1).grid(row=0, column=2, padx=5)
        frame_paths.columnconfigure(1, weight=1)

        # LabelFrame для фильтров
        frame_filters = tk.LabelFrame(root, text="Фильтры", padx=10, pady=10, bg=BRAND_GRAY, fg=BRAND_BLUE, font=self.font_labelframe, relief=tk.FLAT, bd=1)
        frame_filters.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        tk.Label(frame_filters, text="Раздел(ы):", bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_bold).grid(row=0, column=0, sticky="nw", padx=5, pady=5)
        tk.Checkbutton(frame_filters, text="Выбрать все", variable=self.select_all_disciplines_var, command=lambda: self.toggle_select_all(self.discipline_listbox, self.select_all_disciplines_var), bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_normal, selectcolor=BRAND_WHITE, activebackground=BRAND_GRAY, relief=tk.FLAT, bd=0, highlightthickness=0).grid(row=0, column=0, sticky="ne", padx=5)
        discipline_frame = self.create_listbox_with_scrollbar(frame_filters, DISCIPLINES); discipline_frame.grid(row=1, column=0, sticky="nsew", padx=5); self.discipline_listbox = discipline_frame.listbox; self.discipline_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.discipline_listbox, self.select_all_disciplines_var))
        
        tk.Label(frame_filters, text="Участок(ки):", bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_bold).grid(row=0, column=1, sticky="nw", padx=5, pady=5)
        tk.Checkbutton(frame_filters, text="Выбрать все", variable=self.select_all_main_areas_var, command=lambda: self.toggle_select_all(self.main_area_listbox, self.select_all_main_areas_var), bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_normal, selectcolor=BRAND_WHITE, activebackground=BRAND_GRAY, relief=tk.FLAT, bd=0, highlightthickness=0).grid(row=0, column=1, sticky="ne", padx=5)
        main_area_frame = self.create_listbox_with_scrollbar(frame_filters, list(AREA_DATA.keys())); main_area_frame.grid(row=1, column=1, sticky="nsew", padx=5); self.main_area_listbox = main_area_frame.listbox; self.main_area_listbox.bind('<<ListboxSelect>>', self.update_sub_area_listbox); self.main_area_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.main_area_listbox, self.select_all_main_areas_var), add='+')
        
        tk.Label(frame_filters, text="Объект(ы):", bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_bold).grid(row=0, column=2, sticky="nw", padx=5, pady=5)
        tk.Checkbutton(frame_filters, text="Выбрать все", variable=self.select_all_sub_areas_var, command=lambda: self.toggle_select_all(self.sub_area_listbox, self.select_all_sub_areas_var), bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_normal, selectcolor=BRAND_WHITE, activebackground=BRAND_GRAY, relief=tk.FLAT, bd=0, highlightthickness=0).grid(row=0, column=2, sticky="ne", padx=5)
        sub_area_frame = self.create_listbox_with_scrollbar(frame_filters, []); sub_area_frame.grid(row=1, column=2, sticky="nsew", padx=5); self.sub_area_listbox = sub_area_frame.listbox; self.sub_area_listbox.bind('<<ListboxSelect>>', lambda e: self.update_select_all_checkbox(self.sub_area_listbox, self.select_all_sub_areas_var))
        
        tk.Label(frame_filters, text="Расширения:", bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_bold).grid(row=2, column=0, sticky="w", padx=5, pady=10)
        frame_check = tk.Frame(frame_filters, bg=BRAND_GRAY); frame_check.grid(row=2, column=1, columnspan=2, sticky="w", pady=10)
        for ext in EXTENSIONS: tk.Checkbutton(frame_check, text=ext, variable=self.extension_vars[ext], bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_normal, selectcolor=BRAND_WHITE, activebackground=BRAND_GRAY, relief=tk.FLAT, bd=0, highlightthickness=0).pack(side=tk.LEFT, padx=5)
        
        frame_filters.rowconfigure(1, weight=1); frame_filters.columnconfigure(0, weight=1); frame_filters.columnconfigure(1, weight=1); frame_filters.columnconfigure(2, weight=1)
        
        main_buttons_frame = tk.Frame(root, bg=BRAND_GRAY); main_buttons_frame.pack(pady=10, fill=tk.X, padx=10)
        # Основные кнопки
        self.start_button = tk.Button(main_buttons_frame, text="Анализ и предпросмотр", command=self.start_processing, font=self.font_title, bg=BRAND_BLUE, fg=BRAND_WHITE, activebackground=BRAND_BLUE, activeforeground=BRAND_WHITE, height=2, relief=tk.FLAT)
        self.start_button.pack(side="left", expand=True, fill="x", padx=(0, 5))
        self.exit_button = tk.Button(main_buttons_frame, text="Завершить", command=root.destroy, font=self.font_title, bg=BRAND_WHITE, fg=BRAND_BLUE, activebackground=BRAND_LIGHT_GRAY, activeforeground=BRAND_BLUE, height=2, relief=tk.FLAT, bd=1)
        self.exit_button.pack(side="right", expand=True, fill="x", padx=(5, 0))
        
        self.log_area = scrolledtext.ScrolledText(root, wrap=tk.WORD, height=15, relief=tk.FLAT, bd=1, font=self.font_normal, bg=BRAND_WHITE, fg=BRAND_TEXT_COLOR)
        self.log_area.pack(pady=5, padx=10, expand=True, fill=tk.BOTH)
        
        self.status_bar = tk.Label(root, textvariable=self.status_var, relief=tk.RIDGE, bd=1, anchor="w", padx=10, bg=BRAND_GRAY, fg=BRAND_TEXT_COLOR, font=self.font_normal)
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)
        self.update_status("Готово к работе...")
        self.log_queue = queue.Queue(); self.root.after(100, self.process_log_queue)
    
    def start_processing(self):
        source = self.source_dir.get()
        disciplines = [self.discipline_listbox.get(i) for i in self.discipline_listbox.curselection()]
        main_areas_full = [self.main_area_listbox.get(i) for i in self.main_area_listbox.curselection()]
        main_areas = [key.split(' ')[0] for key in main_areas_full]
        sub_areas = [self.sub_area_listbox.get(i) for i in self.sub_area_listbox.curselection()]
        extensions = [ext for ext, var in self.extension_vars.items() if var.get()]
        if not all([source, disciplines, main_areas, sub_areas, extensions]):
            messagebox.showwarning("Внимание", "Необходимо выбрать исходную папку и хотя бы по одному фильтру в каждом списке."); return
        self.log_area.delete('1.0', tk.END)
        self.cancel_event.clear()
        self.start_button.config(text="Прервать", command=self.cancel_processing, bg=BRAND_RED, activebackground=BRAND_RED)
        self.exit_button.config(state=tk.DISABLED)
        thread = threading.Thread(target=self.run_analysis_logic, args=(source, extensions, disciplines, main_areas, sub_areas))
        thread.start()
        
    def cancel_processing(self):
        self.log("Получен сигнал прерывания..."); self.update_status("Прерывание процесса...")
        self.cancel_event.set()
        
    def run_analysis_logic(self, source, extensions, disciplines, main_areas, sub_areas):
        final_status = "Анализ завершен. Откройте окно предпросмотра."
        copy_plan = None
        try:
            all_filepaths = collect_all_filepaths(source, self.cancel_event, self.update_status, self.log)
            copy_plan = build_copy_plan_from_paths(all_filepaths, extensions, disciplines, main_areas, sub_areas, self.cancel_event, self.update_status, self.log)
        except ProcessCancelledError as e:
            final_status = str(e); self.log(f"\nОПЕРАЦИЯ ПРЕРВАНА: {e}")
        except Exception as e:
            self.log(f"\nКРИТИЧЕСКАЯ ОШИБКА: {e}"); final_status = f"Завершено с ошибкой: {e}"
        finally:
            self.start_button.config(text="Анализ и предпросмотр", command=self.start_processing, bg=BRAND_BLUE, activebackground=BRAND_BLUE)
            self.exit_button.config(state=tk.NORMAL)
            self.root.after(0, self.update_status, final_status)
            if copy_plan is not None:
                self.root.after(0, self.show_preview_window, copy_plan)

    def show_preview_window(self, copy_plan):
        if not copy_plan:
            messagebox.showinfo("Информация", "Не найдено файлов для обработки по заданным фильтрам.", parent=self.root); return
        PreviewWindow(self, copy_plan, self.log)
    
    def create_listbox_with_scrollbar(self, parent, data):
        frame = tk.Frame(parent, relief=tk.FLAT, bd=1, bg=BRAND_WHITE) # Рамка вокруг listbox
        listbox = tk.Listbox(frame, selectmode="extended", height=6, exportselection=False, bg=BRAND_WHITE, fg=BRAND_TEXT_COLOR, selectbackground=BRAND_BLUE, selectforeground=BRAND_WHITE, relief=tk.FLAT, font=self.font_normal, borderwidth=0, highlightthickness=0)
        for item in data: listbox.insert(tk.END, item)
        scrollbar = tk.Scrollbar(frame, orient="vertical", command=listbox.yview, troughcolor=BRAND_WHITE, bg=BRAND_LIGHT_GRAY, activebackground=BRAND_BLUE)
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
        dir_path = filedialog.askdirectory(title="Выберите СЕТЕВУЮ папку-источник")
        if dir_path: self.source_dir.set(dir_path)
    def log(self, message): self.log_queue.put(message)
    def process_log_queue(self):
        try:
            while True:
                message = self.log_queue.get_nowait()
                self.log_area.insert(tk.END, str(message) + "\n"); self.log_area.see(tk.END)
        except queue.Empty: pass
        self.root.after(100, self.process_log_queue)
    def update_status(self, message):
        self.status_var.set(message)