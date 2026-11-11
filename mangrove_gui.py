"""
mangrove_gui.py  -  Mangrove Canopy Height Tool (window)
========================================================
LEFT   : inputs, RUN button, open-file buttons
RIGHT  : tabs  -  Canopy Height | Summary | Log

RUN writes two files to the output folder:  CHM.tif  and  Height_Results.xlsx

Run from source :  python mangrove_gui.py
"""

import os
import sys
import threading
import traceback
import subprocess
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

import mangrove_core as core

GREEN = "#1b5e33"
TIF = [("GeoTIFF", "*.tif *.tiff"), ("All files", "*.*")]


def _open(path):
    if sys.platform.startswith("win"):
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Mangrove Canopy Height Tool  -  {core.COMPANY}")
        try:
            ico = core.asset("app.ico")
            if ico and sys.platform.startswith("win"):
                self.iconbitmap(ico)
            png = core.asset("app_icon.png")
            if png:
                self._icon = tk.PhotoImage(file=png)
                self.iconphoto(True, self._icon)
        except tk.TclError:
            pass
        self.geometry("1280x800")
        self.minsize(1050, 680)
        self.result = None

        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Title.TLabel", font=("Segoe UI", 15, "bold"), foreground=GREEN)
        st.configure("Sec.TLabelframe.Label", font=("Segoe UI", 10, "bold"), foreground=GREEN)
        st.configure("Run.TButton", font=("Segoe UI", 12, "bold"), padding=8)
        st.configure("DL.TButton", font=("Segoe UI", 10), padding=6)
        st.configure("Hint.TLabel", foreground="#666666", font=("Segoe UI", 8))

        self.f = {k: tk.StringVar() for k in ("dsm", "dtm", "ndvi", "out")}
        self.site = tk.StringVar(value="Mangrove site")
        self.set = {k: tk.StringVar(value=str(v)) for k, v in core.DEFAULTS.items()}

        # left panel scrolls, so every button stays reachable on small screens
        holder = ttk.Frame(self, width=390)
        holder.pack(side="left", fill="y"); holder.pack_propagate(False)
        bg = ttk.Style(self).lookup("TFrame", "background") or "#dcdad5"
        canvas = tk.Canvas(holder, highlightthickness=0, bg=bg, width=370)
        sb = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); canvas.pack(side="left", fill="both", expand=True)
        left = ttk.Frame(canvas, padding=10)
        win = canvas.create_window((0, 0), window=left, anchor="nw")
        left.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))

        def _wheel(e):
            w = canvas.winfo_containing(e.x_root, e.y_root)
            if w and str(w).startswith(str(holder)):
                canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")
        self.bind_all("<MouseWheel>", _wheel)

        right = ttk.Frame(self, padding=(0, 10, 10, 10))
        right.pack(side="left", fill="both", expand=True)
        self._left(left)
        self._right(right)

    # ======================================================================
    # LEFT PANEL
    # ======================================================================
    def _left(self, p):
        logo = core.asset("logo_small.png")
        if logo:
            try:
                self._logo = tk.PhotoImage(file=logo)
                ttk.Label(p, image=self._logo).pack(pady=(0, 6))
            except tk.TclError:
                pass
        ttk.Label(p, text="Mangrove Canopy Height", style="Title.TLabel").pack(anchor="w")
        ttk.Label(p, text="CHM = DSM − DTM   →   GeoTIFF + Excel",
                  style="Hint.TLabel").pack(anchor="w", pady=(0, 8))

        s1 = ttk.LabelFrame(p, text=" 1  Input data ", style="Sec.TLabelframe", padding=6)
        s1.pack(fill="x", pady=4)
        self._pick(s1, "DSM", "dsm", TIF)
        self._pick(s1, "DTM", "dtm", TIF)
        ttk.Separator(s1).pack(fill="x", pady=(6, 2))
        ttk.Label(s1, text="Optional - NDVI keeps only mangrove (green) canopy",
                  style="Hint.TLabel").pack(anchor="w")
        self._pick(s1, "NDVI", "ndvi", TIF)
        ttk.Label(s1, text="Same area, projected CRS in metres (e.g. UTM)",
                  style="Hint.TLabel").pack(anchor="w")

        s2 = ttk.LabelFrame(p, text=" 2  Output ", style="Sec.TLabelframe", padding=6)
        s2.pack(fill="x", pady=4)
        r = ttk.Frame(s2); r.pack(fill="x", pady=2)
        ttk.Label(r, text="Site name", width=9).pack(side="left")
        ttk.Entry(r, textvariable=self.site).pack(side="left", fill="x", expand=True)
        r = ttk.Frame(s2); r.pack(fill="x", pady=2)
        ttk.Label(r, text="Folder", width=9).pack(side="left")
        ttk.Entry(r, textvariable=self.f["out"]).pack(side="left", fill="x", expand=True)
        ttk.Button(r, text="…", width=3, command=lambda: self.f["out"].set(
            filedialog.askdirectory() or self.f["out"].get())).pack(side="left", padx=(4, 0))
        ttk.Label(s2, text="Saves:  CHM.tif  and  Height_Results.xlsx",
                  style="Hint.TLabel").pack(anchor="w")

        # advanced (hidden by default)
        self.adv_open = tk.BooleanVar(value=False)
        self.adv_btn = ttk.Button(p, text="▸ Advanced settings", command=self._toggle_adv)
        self.adv_btn.pack(anchor="w", pady=(6, 0))
        self.adv = ttk.Frame(p, padding=(12, 2))
        labels = [("Min canopy height (m)", "min_height"),
                  ("Max valid height (m)", "max_height"),
                  ("NDVI threshold (if NDVI given)", "ndvi_thr"),
                  ("Cell size in Excel table (m)", "cell_size"),
                  ("Processing resolution (m)", "proc_res")]
        for i, (lab, k) in enumerate(labels):
            ttk.Label(self.adv, text=lab).grid(row=i, column=0, sticky="w", pady=1)
            ttk.Entry(self.adv, textvariable=self.set[k], width=8).grid(row=i, column=1, padx=6)
        self.adv_anchor = ttk.Frame(p); self.adv_anchor.pack(fill="x")

        ttk.Button(p, text="▶  RUN", style="Run.TButton", command=self.start).pack(fill="x", pady=(10, 4))
        self.prog = ttk.Progressbar(p, mode="indeterminate"); self.prog.pack(fill="x")
        self.status = ttk.Label(p, text="Select inputs and press RUN", style="Hint.TLabel")
        self.status.pack(anchor="w", pady=(2, 8))

        s3 = ttk.LabelFrame(p, text=" 3  Results ", style="Sec.TLabelframe", padding=6)
        s3.pack(fill="x")
        self.btn_xls = ttk.Button(s3, text="📊  Open Excel (Height_Results.xlsx)", style="DL.TButton",
                                  command=lambda: self._open_file("xlsx"), state="disabled")
        self.btn_dir = ttk.Button(s3, text="📂  Open output folder (CHM.tif)", style="DL.TButton",
                                  command=lambda: _open(self.f["out"].get()), state="disabled")
        for b in (self.btn_xls, self.btn_dir):
            b.pack(fill="x", pady=2)

    def _pick(self, parent, label, key, types):
        r = ttk.Frame(parent); r.pack(fill="x", pady=2)
        ttk.Label(r, text=label, width=6).pack(side="left")
        ttk.Entry(r, textvariable=self.f[key]).pack(side="left", fill="x", expand=True)

        def browse():
            path = filedialog.askopenfilename(filetypes=types)
            if path:
                self.f[key].set(path)
                if key == "dsm" and not self.f["out"].get():
                    self.f["out"].set(os.path.join(os.path.dirname(path), "Height_results"))
        ttk.Button(r, text="…", width=3, command=browse).pack(side="left", padx=(4, 0))

    def _toggle_adv(self):
        if self.adv_open.get():
            self.adv.pack_forget(); self.adv_btn.configure(text="▸ Advanced settings")
        else:
            self.adv.pack(fill="x", before=self.adv_anchor); self.adv_btn.configure(text="▾ Advanced settings")
        self.adv_open.set(not self.adv_open.get())

    # ======================================================================
    # RIGHT PANEL
    # ======================================================================
    def _right(self, p):
        self.nb = ttk.Notebook(p); self.nb.pack(fill="both", expand=True)

        tab = ttk.Frame(self.nb); self.nb.add(tab, text="  Canopy Height  ")
        self.fig = Figure(figsize=(8, 6), dpi=100)
        ax = self.fig.add_subplot(111); ax.axis("off")
        ax.text(0.5, 0.5, "Run the tool to see the map here", ha="center", va="center",
                fontsize=12, color="#888888", transform=ax.transAxes)
        self.canvas = FigureCanvasTkAgg(self.fig, master=tab)
        NavigationToolbar2Tk(self.canvas, tab).update()
        self.canvas.get_tk_widget().pack(fill="both", expand=True)

        tab = ttk.Frame(self.nb, padding=10); self.nb.add(tab, text="  Summary  ")
        self.tree = ttk.Treeview(tab, columns=("v",), show="tree headings", height=14)
        self.tree.heading("#0", text="Result"); self.tree.heading("v", text="Value")
        self.tree.column("#0", width=260); self.tree.column("v", width=520)
        self.tree.pack(fill="both", expand=True)

        tab = ttk.Frame(self.nb); self.nb.add(tab, text="  Log  ")
        self.log_box = scrolledtext.ScrolledText(tab, font=("Consolas", 9))
        self.log_box.pack(fill="both", expand=True)

    def show_results(self):
        r = self.result
        core.draw_height_map(self.fig, r)
        self.canvas.draw_idle()
        self.tree.delete(*self.tree.get_children())
        for k, v in r["stats"].items():
            self.tree.insert("", "end", text=k, values=(v,))
        self.tree.insert("", "end", text="Method", values=(r["method"],))
        for k, v in r["files"].items():
            self.tree.insert("", "end", text=f"Saved ({k})", values=(v,))
        self.nb.select(0)

    # ======================================================================
    # RUN
    # ======================================================================
    def log(self, msg):
        def _w():
            self.log_box.insert("end", msg + "\n"); self.log_box.see("end")
            self.status.configure(text=msg.strip()[:60])
        self.after(0, _w)

    def _num(self, var, label):
        try:
            return float(var.get().strip())
        except ValueError:
            raise ValueError(f"'{label}' must be a number.")

    def start(self):
        try:
            for k, lab in (("dsm", "DSM"), ("dtm", "DTM")):
                if not os.path.isfile(self.f[k].get()):
                    raise ValueError(f"Please select the {lab} file.")
            ndvi = self.f["ndvi"].get().strip()
            if ndvi and not os.path.isfile(ndvi):
                raise ValueError("NDVI file not found. Select it again or leave it empty.")
            if not self.f["out"].get().strip():
                raise ValueError("Please choose an output folder.")
            kw = dict(dsm_path=self.f["dsm"].get(), dtm_path=self.f["dtm"].get(),
                      ndvi_path=ndvi or None, out_dir=self.f["out"].get(),
                      project=self.site.get(), log=self.log,
                      **{k: self._num(v, k) for k, v in self.set.items()})
        except ValueError as e:
            messagebox.showwarning("Check inputs", str(e)); return

        self.log_box.delete("1.0", "end")
        for btn in (self.btn_xls, self.btn_dir):
            btn.configure(state="disabled")
        self.prog.start(12)
        self.nb.select(2)
        threading.Thread(target=self._work, args=(kw,), daemon=True).start()

    def _work(self, kw):
        try:
            res = core.run(**kw)

            def done():
                self.result = res
                self.show_results()
                for btn in (self.btn_xls, self.btn_dir):
                    btn.configure(state="normal")
                self.status.configure(text="Finished - CHM.tif and Excel saved")
            self.after(0, done)
        except Exception as e:
            self.log("\nERROR: " + str(e)); self.log(traceback.format_exc())
            self.after(0, lambda: messagebox.showerror("Error", str(e)))
        finally:
            self.after(0, self.prog.stop)

    def _open_file(self, kind):
        if self.result:
            _open(self.result["files"][kind])


def _crash_log(text):
    """No console in the .exe, so write startup errors to a file and show them."""
    base = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
                        "Autonomous Pioneer", "Mangrove Tool")
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        base = os.path.expanduser("~")
    path = os.path.join(base, "MangroveTool_error.log")
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
    except OSError:
        path = "(could not write log file)"
    try:
        r = tk.Tk(); r.withdraw()
        messagebox.showerror("Mangrove Tool - startup error",
                             f"The tool could not start.\n\n{text[-800:]}\n\nDetails saved to:\n{path}")
        r.destroy()
    except Exception:
        pass


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()   # required for a packaged Windows .exe
    try:
        App().mainloop()
    except Exception:
        _crash_log(traceback.format_exc())
