"""Two editable, aligned views of a live text comparison."""

import os
import tkinter as tk
from difflib import SequenceMatcher
from tkinter import font, messagebox, ttk

from treeweld.core.diff import compare
from treeweld.core.settings import DEFAULT_THEME, MAX_FONT_SIZE, MIN_FONT_SIZE, load_editor_font, save_theme
from treeweld.gui.theme import apply_theme


ZOOM_KEYS = {"<Control-plus>": 1, "<Control-equal>": 1, "<Control-KP_Add>": 1,
             "<Control-minus>": -1, "<Control-KP_Subtract>": -1}


def bind_zoom(root, action, reset):
    for key, delta in ZOOM_KEYS.items():
        root.bind(key, lambda _e, delta=delta: (action(delta), "break")[1])
    for key in ("<Control-0>", "<Control-KP_0>"):
        root.bind(key, lambda _e: (reset(), "break")[1])


def add_tooltip(widget, text):
    job = popup = None

    def hide(_event=None):
        nonlocal job, popup
        if job is not None:
            widget.after_cancel(job)
            job = None
        if popup is not None:
            popup.destroy()
            popup = None

    def show():
        nonlocal job, popup
        job = None
        if not widget.winfo_viewable():
            return
        popup = tk.Toplevel(widget)
        popup.wm_overrideredirect(True)
        popup.wm_geometry(f"+{widget.winfo_rootx()}+{widget.winfo_rooty() + widget.winfo_height() + 4}")
        ttk.Label(popup, text=text, padding=(6, 3), relief="solid").pack()

    def schedule(_event):
        nonlocal job
        hide()
        job = widget.after(450, show)

    widget.bind("<Enter>", schedule, add="+")
    for event in ("<Leave>", "<ButtonPress>", "<Unmap>", "<Destroy>"):
        widget.bind(event, hide, add="+")


def make_editor_font(root, family, size):
    editor_font = font.nametofont("TkFixedFont", root=root).copy()
    if family and any(family.casefold() == name.casefold() for name in font.families(root)):
        editor_font.configure(family=family)
    editor_font.configure(size=size)
    return editor_font


class DiffWindow:
    def __init__(self, root, docs, theme=DEFAULT_THEME, settings_file=None,
                 *, host=None, on_back=None, on_saved=None, on_theme=None, editor_font=None):
        self.root = root
        self.host = root if host is None else host
        self.on_back, self.on_saved, self.on_theme = on_back, on_saved, on_theme
        self.docs = docs
        self.theme = theme
        self.settings_file = settings_file
        self.colors = apply_theme(root, theme)
        family, size = editor_font or load_editor_font(path=settings_file)
        self.default_font_size = size
        self.font = make_editor_font(root, family, size)
        self.lineheight = self.font.metrics("linespace")
        self.active = 0
        self.refresh_job = None
        self.gutter_job = None
        self.scroll_job = None
        self.scrolling = False
        self.destroying = False
        self.number = tk.StringVar(root, "")
        self.chunk_count = tk.StringVar(root, "0")
        self.status = tk.StringVar(root)
        self.editors, self.gutters, self.headers = [], [], []
        self.discard_buttons = []
        self.padding_tags = set()
        self.chunk_lines = [{}, {}]
        self.buttons = []
        if host is None:
            root.title("Treeweld — A merge Tool — Side-by-side diff")
            root.geometry("1180x700")
            root.minsize(820, 350)
            root.protocol("WM_DELETE_WINDOW", self.close)
        self._build()
        self.host.bind("<Destroy>", self._destroy, add="+")
        self.refresh()
        if host is None:
            for key, action in self.shortcuts.items():
                root.bind(key, lambda _e, action=action: (action(), "break")[1])
            root.bind("<Control-Alt-s>", lambda _e: (self.save_all(), "break")[1])
            bind_zoom(root, self.zoom_font, lambda: self.set_font_size(self.default_font_size))
            self.editors[0].focus_set()

    def zoom_font(self, delta):
        self.set_font_size(int(self.font.cget("size")) + delta)

    def set_font_size(self, size):
        size = max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, size))
        if int(self.font.cget("size")) != size:
            self.font.configure(size=size)
            self.lineheight = self.font.metrics("linespace")
            self.refresh()

    def _destroy(self, event):
        if event.widget is self.host and not self.destroying:
            self.destroying = True
            for job in (self.refresh_job, self.gutter_job, self.scroll_job):
                if job is not None:
                    self.root.after_cancel(job)

    def _build(self):
        if self.on_back:
            navigation = ttk.Frame(self.host, padding=(9, 5))
            navigation.pack(fill="x")
            self.back_button = ttk.Button(navigation, text="Back to Files", command=self.on_back)
            self.back_button.pack(side="left", padx=(0, 10))
            ttk.Label(navigation, text=self.docs[0].relative or os.path.basename(self.docs[0].path),
                      style="Muted.TLabel").pack(side="left")
        bar = ttk.Frame(self.host, padding=(9, 7))
        bar.pack(fill="x")
        ttk.Label(bar, text="CHUNK", style="Muted.TLabel").pack(side="left", padx=(0, 5))
        self.spinner = ttk.Spinbox(bar, from_=1, to=1, width=5, textvariable=self.number, command=self.jump)
        self.spinner.pack(side="left")
        ttk.Label(bar, text="/", style="Muted.TLabel").pack(side="left", padx=3)
        ttk.Label(bar, textvariable=self.chunk_count, style="Muted.TLabel").pack(side="left", padx=(0, 5))
        self.spinner.bind("<Return>", lambda _e: self.jump())
        self._button(bar, "Go", self.jump)
        self._button(bar, "Prev", lambda: self.step(-1))
        self._button(bar, "Next", lambda: self.step(1))
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=9)
        self._button(bar, "←", lambda: self.chunk_action("copy", 1), "Accent.TButton", tooltip="Copy to Left")
        self._button(bar, "→", lambda: self.chunk_action("copy", 0), "Accent.TButton", tooltip="Copy to Right")
        self._button(bar, "Remove Left", lambda: self.chunk_action("remove", 0))
        self._button(bar, "Remove Right", lambda: self.chunk_action("remove", 1))
        body = ttk.Panedwindow(self.host, orient="horizontal")
        body.pack(fill="both", expand=True)
        for side, doc in enumerate(self.docs):
            self._pane(body, side, doc)
        footer = ttk.Frame(self.host, padding=(8, 4))
        footer.pack(fill="x")
        self.theme_button = ttk.Button(footer, text=self._theme_button_text(), command=self.toggle_theme)
        self.theme_button.pack(side="right")
        ttk.Label(footer, textvariable=self.status, style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        self.shortcuts = {
            "<Control-s>": lambda: self.save(self._active_side()), "<Control-Shift-S>": self.save_all,
            "<Control-z>": lambda: self._history(self._active_side(), redo=False),
            "<Control-y>": lambda: self._history(self._active_side(), redo=True),
            "<Control-Shift-Z>": lambda: self._history(self._active_side(), redo=True),
            "<Control-g>": self._focus_number, "<Alt-Left>": lambda: self.chunk_action("copy", 1),
            "<Alt-Right>": lambda: self.chunk_action("copy", 0),
            "<Alt-Up>": lambda: self.step(-1), "<Alt-Down>": lambda: self.step(1),
        }

    def _theme_button_text(self):
        return "Light Mode" if self.theme == "dark" else "Dark Mode"

    def toggle_theme(self):
        theme = "light" if self.theme == "dark" else "dark"
        if self.on_theme:
            self.on_theme(theme)
            return
        self.set_theme(theme)
        try:
            save_theme(theme, path=self.settings_file)
        except OSError as exc:
            messagebox.showwarning("Theme not saved", str(exc), parent=self.root)

    def set_theme(self, theme):
        self.theme = theme
        self.colors = colors = apply_theme(self.root, theme)
        for side, (editor, gutter) in enumerate(zip(self.editors, self.gutters)):
            editor.configure(background=colors["editor"], foreground=colors["text"],
                             insertbackground=colors["text"], selectbackground=colors["selection"],
                             selectforeground=colors["text"])
            editor.tag_configure("change", background=colors["removed" if side == 0 else "added"])
            editor.tag_configure("word", background=colors["removed_word" if side == 0 else "added_word"])
            gutter.configure(background=colors["gutter"])
        self.theme_button.configure(text=self._theme_button_text())
        self._queue_gutters()

    def _button(self, bar, label, command, style="TButton", *, tooltip=None):
        button = ttk.Button(bar, text=label, command=command, style=style)
        if tooltip:
            button.configure(width=3)
            add_tooltip(button, tooltip)
        button.pack(side="left", padx=2)
        self.buttons.append(button)

    def _pane(self, body, side, doc):
        colors = self.colors
        frame = ttk.Frame(body)
        body.add(frame, weight=1)
        header = ttk.Frame(frame, padding=(8, 4))
        header.pack(fill="x")
        discard = ttk.Button(header, text="Discard", command=lambda: self.discard(side))
        discard.pack(side="right", padx=(4, 0))
        self.discard_buttons.append(discard)
        ttk.Button(header, text="Save", command=lambda: self.save(side)).pack(side="right")
        title = ttk.Label(header, style="Header.TLabel", width=1)
        title.pack(fill="x", expand=True)
        self.headers.append(title)
        area = ttk.Frame(frame)
        area.pack(fill="both", expand=True)
        area.columnconfigure(1, weight=1)
        area.rowconfigure(0, weight=1)
        gutter = tk.Canvas(area, width=82, background=colors["gutter"], highlightthickness=0)
        gutter.grid(row=0, column=0, sticky="ns")
        text = tk.Text(area, width=1, height=1, wrap="none", undo=True, maxundo=300,
                       font=self.font, borderwidth=0, highlightthickness=0, padx=6, pady=6,
                       background=colors["editor"], foreground=colors["text"],
                       insertbackground=colors["text"], selectbackground=colors["selection"],
                       selectforeground=colors["text"])
        text.grid(row=0, column=1, sticky="nsew")
        ybar = ttk.Scrollbar(area, orient="vertical", command=text.yview)
        ybar.grid(row=0, column=2, sticky="ns")
        xbar = ttk.Scrollbar(area, orient="horizontal", command=text.xview)
        xbar.grid(row=1, column=1, sticky="ew")
        text.configure(xscrollcommand=xbar.set,
                       yscrollcommand=lambda first, last: self._scrolled(side, ybar, first, last))
        text.insert("1.0", doc.text)
        text.edit_reset()
        text.edit_modified(False)
        text.bind("<<Modified>>", lambda _e: self._modified(text))
        text.bind("<FocusIn>", lambda _e: setattr(self, "active", side))
        text.bind("<Button-1>", lambda event: self._select_clicked_chunk(side, event))
        # Widget bindings win over Tk's Text class shortcuts (Ctrl+Y can paste).
        for key, redo in (("<Control-z>", False), ("<Control-y>", True), ("<Control-Shift-Z>", True),
                          ("<<Undo>>", False), ("<<Redo>>", True)):
            text.bind(key, lambda _e, redo=redo: self._history(side, redo=redo))
        text.bind("<Configure>", lambda _e: self._queue_gutters())
        gutter.bind("<Button-4>", lambda _e: text.yview_scroll(-3, "units"))
        gutter.bind("<Button-5>", lambda _e: text.yview_scroll(3, "units"))
        gutter.bind("<MouseWheel>", lambda e: text.yview_scroll(-3 if e.delta > 0 else 3, "units"))
        text.tag_configure("change", background=colors["removed" if side == 0 else "added"])
        text.tag_configure("word", background=colors["removed_word" if side == 0 else "added_word"])
        text.tag_raise("sel")
        self.editors.append(text)
        self.gutters.append(gutter)

    def _select_clicked_chunk(self, side, event):
        if self.refresh_job is not None or any(editor.edit_modified() for editor in self.editors):
            self.refresh()
        # Leave the Text class binding in charge of caret placement and selection.
        row = int(event.widget.index(f"@{event.x},{event.y}").split(".")[0]) - 1
        for chunk in self.diff.chunks:
            start, stop = chunk.ranges[side]
            if start <= row < stop:
                self._select(chunk.number)
                break

    def texts(self):
        return tuple(editor.get("1.0", "end-1c") for editor in self.editors)

    def _modified(self, editor):
        if not self.destroying and editor.edit_modified():
            editor.edit_modified(False)
            if self.refresh_job is not None:
                self.root.after_cancel(self.refresh_job)
            self.refresh_job = self.root.after(130, self.refresh)
            self._update_headers()

    def _update_headers(self, values=None):
        for side, (value, doc) in enumerate(zip(values or self.texts(), self.docs)):
            label = "LEFT" if side == 0 else "RIGHT"
            dirty = value != doc.text
            mark = " *" if dirty else ""
            self.discard_buttons[side].state(["!disabled" if dirty else "disabled"])
            missing = "  (missing; save to create)" if doc.raw is None else ""
            self.headers[side].configure(text=f"{label}  /  {os.path.basename(doc.path)}{mark}{missing}")

    def refresh(self):
        if self.refresh_job is not None:
            self.root.after_cancel(self.refresh_job)
            self.refresh_job = None
        values = self.texts()
        self.diff = compare(*values)
        self._update_headers(values)
        count = len(self.diff.chunks)
        self.chunk_count.set(str(count))
        self.spinner.configure(to=max(1, count))
        self._select(min(self._number(default=1), count))
        self.chunk_lines = [{}, {}]
        old_padding, self.padding_tags = self.padding_tags, set()
        for side, editor in enumerate(self.editors):
            for tag in ("change", "word", *old_padding):
                if tag.startswith("gap"):
                    editor.tag_delete(tag)
                else:
                    editor.tag_remove(tag, "1.0", "end")
            for after, rows in self.diff.gaps[side].items():
                trailing = after == len(self.diff.lines[side])
                tag = f"gap_{trailing}_{rows}"
                self.padding_tags.add(tag)
                editor.tag_configure(tag, **{"spacing3" if trailing else "spacing1": rows * self.lineheight})
                line = after if trailing else after + 1
                editor.tag_add(tag, f"{line}.0", f"{line + 1}.0")
            for chunk in self.diff.chunks:
                start, stop = chunk.ranges[side]
                if start < stop:
                    editor.tag_add("change", f"{start + 1}.0", f"{stop + 1}.0")
                    self.chunk_lines[side][start + 1] = chunk.number
            editor.tag_raise("word", "change")
            editor.tag_raise("sel")
        for chunk in self.diff.chunks:
            self._highlight_words(chunk)
        self._queue_gutters()

    def _highlight_words(self, chunk):
        (a, b), (c, d) = chunk.ranges
        for left, right in zip(range(a, b), range(c, d)):
            x, y = self.diff.lines[0][left], self.diff.lines[1][right]
            if max(len(x), len(y)) > 500:
                continue
            for kind, x1, x2, y1, y2 in SequenceMatcher(None, x, y).get_opcodes():
                if kind != "equal":
                    for editor, row, value, start, stop in ((self.editors[0], left, x, x1, x2),
                                                            (self.editors[1], right, y, y1, y2)):
                        if start < stop:
                            first = editor.tk.call("string", "length", value[:start])
                            last = editor.tk.call("string", "length", value[:stop])
                            editor.tag_add("word", f"{row + 1}.{first}", f"{row + 1}.{last}")

    def _scrolled(self, side, scrollbar, first, last):
        if self.destroying:
            return
        scrollbar.set(first, last)
        if not self.scrolling and len(self.editors) == 2 and self.editors[side].winfo_ismapped():
            if self.scroll_job is not None:
                self.root.after_cancel(self.scroll_job)
            self.scroll_job = self.root.after_idle(self._sync_scroll, side, float(first))
        self._queue_gutters()

    def _sync_scroll(self, side, fraction):
        self.scroll_job = None
        other = self.editors[1 - side]
        if abs(other.yview()[0] - fraction) > 0.000001:
            self.scrolling = True
            try:
                other.yview_moveto(fraction)
            finally:
                self.scrolling = False

    def _queue_gutters(self):
        if not self.destroying and self.gutter_job is None:
            self.gutter_job = self.root.after_idle(self._draw_gutters)

    def _draw_gutters(self):
        self.gutter_job = None
        for side, (text, gutter) in enumerate(zip(self.editors, self.gutters)):
            gutter.delete("all")
            row = int(text.index("@0,0").split(".")[0])
            last = int(text.index("end-1c").split(".")[0])
            while row <= last and (data := text.dlineinfo(f"{row}.0")):
                _, y, _, height, baseline = data
                # Tk includes padding in dlineinfo; the baseline locates actual text.
                line_y = y + baseline - self.font.metrics("ascent") + self.lineheight // 2
                if number := self.chunk_lines[side].get(row):
                    label = f"chunk-{number}"
                    fill = self.colors["accent"] if number == self._number() else self.colors["button"]
                    gutter.create_rectangle(4, line_y - 8, 42, line_y + 8, fill=fill, outline="", tags=label)
                    gutter.create_text(23, line_y, text=f"#{number}", font=self.font,
                                       fill="white" if number == self._number() else self.colors["text"], tags=label)
                    gutter.tag_bind(label, "<Button-1>", lambda _e, n=number: self.jump(n))
                gutter.create_text(74, line_y, text=str(row), anchor="e", font=self.font, fill=self.colors["subtle"])
                if y + height >= text.winfo_height():
                    break
                row += 1

    def _number(self, default=0):
        try:
            return max(1, int(self.number.get()))
        except ValueError:
            return default

    def _select(self, number):
        count = len(self.diff.chunks)
        self.number.set(str(number) if number else "")
        for button in self.buttons:
            button.state(["!disabled" if count else "disabled"])
        self.status.set(f"Chunk {number} of {count}    |    Ctrl+G: chunk number    Alt+←/→: copy    Ctrl+S: save pane"
                        if count else "No differences    |    Both panes are editable")
        self._queue_gutters()

    def _focus_number(self):
        self.spinner.focus_set()
        self.spinner.selection_range(0, "end")

    def jump(self, number=None):
        number = self._number(default=1) if number is None else number
        if self.refresh_job is not None:
            self.refresh()
        if not self.diff.chunks:
            return
        number = min(max(number, 1), len(self.diff.chunks))
        self._select(number)
        chunk = self.diff.chunks[number - 1]
        # Use the pane that actually contains the first changed line.
        side = 0 if chunk.ranges[0][0] < chunk.ranges[0][1] else 1
        row = chunk.ranges[side][0] + 1
        editor = self.editors[side]
        self.root.update_idletasks()
        editor.yview(f"{max(1, row - 2)}.0")
        self._sync_scroll(side, editor.yview()[0])
        self._queue_gutters()

    def step(self, direction):
        self.jump(self._number(default=1) + direction)

    def chunk_action(self, operation, side):
        number = self._number()
        if self.refresh_job is not None:
            # Do not apply a previously numbered chunk to unreviewed, newer text.
            self.refresh()
            self.status.set("The diff changed. Choose a chunk from the updated comparison.")
            return
        if not 1 <= number <= len(self.diff.chunks):
            return
        current = self.texts()
        if current != tuple("\n".join(lines) for lines in self.diff.lines):
            self.refresh()
            self.status.set("The diff changed. Choose a chunk from the updated comparison.")
            return
        destination = 1 - side if operation == "copy" else side
        value = getattr(self.diff, operation)(number, side)
        if value == current[destination]:
            self.status.set("This side has no lines in the selected chunk.")
            return
        editor = self.editors[destination]
        # Preserve unrelated text and make the operation one local undo step.
        start, stop = self.diff.chunks[number - 1].ranges[destination]
        lines = self.diff.lines[destination]
        replacement = value.split("\n")
        tail = len(lines) - stop
        inserted = replacement[start:len(replacement) - tail] if tail else replacement[start:]
        if stop < len(lines):
            first, last = f"{start + 1}.0", f"{stop + 1}.0"
            contents = "\n".join(inserted) + ("\n" if inserted else "")
        elif start:
            first, last = f"{start}.end", "end-1c"
            contents = ("\n" + "\n".join(inserted)) if inserted else ""
        else:
            first, last, contents = "1.0", "end-1c", value
        editor.edit_separator()
        editor.replace(first, last, contents)
        editor.edit_separator()
        editor.edit_modified(False)
        self.active = destination
        editor.focus_set()
        self.refresh()
        self.jump(min(number, len(self.diff.chunks)))

    def _active_side(self):
        focus = self.root.focus_get()
        return next((side for side, editor in enumerate(self.editors) if editor == focus), self.active)

    def _history(self, side, *, redo):
        editor = self.editors[side]
        try:
            if redo:
                editor.edit_redo()
            else:
                editor.edit_undo()
        except tk.TclError:
            return "break"  # No earlier/later edit; do not fall through to other bindings.
        editor.edit_modified(False)
        self.refresh()
        return "break"

    def save(self, side):
        try:
            self.docs[side].save(self.texts()[side])
        except (OSError, UnicodeError) as exc:
            messagebox.showerror("Could not save", str(exc), parent=self.root)
            return False
        self.editors[side].edit_separator()
        self._update_headers()
        self.status.set(f"Saved {self.docs[side].path}")
        if self.on_saved:
            self.on_saved()
        return True

    def discard(self, side):
        if side not in self.dirty_sides():
            return
        if messagebox.askyesno("Discard changes", "Discard unsaved edits in this pane?",
                               default="no", parent=self.root):
            self.discard_unsaved((side,))

    def discard_unsaved(self, sides):
        for side in sides:
            editor = self.editors[side]
            editor.edit_separator()
            editor.replace("1.0", "end-1c", self.docs[side].text)
            editor.edit_separator()
            editor.edit_modified(False)
        self.refresh()
        self.status.set("Discarded unsaved edits")

    def dirty_sides(self):
        return [side for side, (value, doc) in enumerate(zip(self.texts(), self.docs)) if value != doc.text]

    def save_all(self):
        return all([self.save(side) for side in self.dirty_sides()])

    def close(self):
        if any(value != doc.text for value, doc in zip(self.texts(), self.docs)):
            choice = messagebox.askyesnocancel("Unsaved changes", "Save changes before closing?", parent=self.root)
            if choice is None or choice and not self.save_all():
                return
        self.root.destroy()
