"""Dark and light editor palettes."""

from tkinter import ttk


PALETTES = {
    "dark": dict(editor="#1e1e1e", panel="#252526", gutter="#252526", text="#d4d4d4",
                 subtle="#a0a0a0", border="#393939", button="#37373d", accent="#176eaa",
                 removed="#532b30", added="#264531", removed_word="#844149", added_word="#3e714c",
                 selected="#454858", selection="#264f78"),
    "light": dict(editor="#ffffff", panel="#f3f3f3", gutter="#f7f7f7", text="#242424",
                  subtle="#585858", border="#d8d8d8", button="#e2e2e2", accent="#006ba6",
                  removed="#ffe1e3", added="#dff4e2", removed_word="#ffafb5", added_word="#a7e1ae",
                  selected="#e5eaf8", selection="#bbddff"),
}


def apply_theme(root, theme):
    colors = PALETTES[theme]
    root.configure(background=colors["panel"])
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=colors["panel"], foreground=colors["text"],
                    fieldbackground=colors["editor"], bordercolor=colors["border"],
                    lightcolor=colors["border"], darkcolor=colors["border"],
                    arrowcolor=colors["text"], troughcolor=colors["panel"])
    style.configure("TButton", padding=(7, 4), background=colors["button"])
    style.map("TButton", background=[("active", colors["border"])],
              foreground=[("disabled", colors["subtle"])])
    style.configure("Accent.TButton", background=colors["accent"], foreground="white")
    style.configure("TScrollbar", background=colors["button"], troughcolor=colors["gutter"],
                    bordercolor=colors["gutter"], lightcolor=colors["button"],
                    darkcolor=colors["button"], arrowsize=12)
    style.map("TScrollbar", background=[("active", colors["border"])])
    style.configure("TSpinbox", insertcolor=colors["text"])
    style.configure("Muted.TLabel", foreground=colors["subtle"])
    style.configure("Treeview", background=colors["editor"], fieldbackground=colors["editor"],
                    foreground=colors["text"], rowheight=25)
    style.map("Treeview", background=[("selected", colors["selection"])],
              foreground=[("selected", colors["text"])])
    style.configure("Treeview.Heading", background=colors["panel"], foreground=colors["text"])
    style.map("Treeview.Heading", background=[("active", colors["button"])])
    style.configure("Header.TLabel", font=("TkDefaultFont", 10, "bold"))
    return colors
