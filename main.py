# main.py
import tkinter as tk
from app_gui import SorterApp
import sys
import os

if getattr(sys, 'frozen', False):
    application_path = os.path.dirname(sys.executable)
else:
    application_path = os.path.dirname(__file__)

if application_path not in sys.path:
    sys.path.insert(0, application_path)

if __name__ == "__main__":
    root = tk.Tk()
    app = SorterApp(root)
    root.mainloop()