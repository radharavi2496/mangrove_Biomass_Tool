"""
mangrove_gui.py  -  Mangrove Height & Biomass Tool (window)
===========================================================
LEFT   : inputs, RUN button, download buttons
RIGHT  : map tabs  -  Canopy Height | Mangrove Area | Biomass | Carbon | Swipe | Summary | Log

Run from source :  python mangrove_gui.py
Build .exe      :  build_exe.bat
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
import mangrove_carbon as carbon

GREEN = "#1b5e33"
TIF = [("GeoTIFF", "*.tif *.tiff"), ("All files", "*.*")]


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Mangrove Height & Biomass Tool  -  {core.COMPANY}")
        # window / taskbar icon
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
        self.geometry("1320x820")
        self.minsize(1100, 700)
        self.result = None
        self.inputs = {}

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

        self.f = {k: tk.StringVar() for k in ("dsm", "dtm", "ndvi", "gndvi", "ndre", "out")}
        self.site = tk.StringVar(value="Mangrove site")
        self.set = {k: tk.StringVar(value=str(v)) for k, v in core.DEFAULTS.items()}
        self.cset = {k: tk.StringVar(value=str(v)) for k, v in carbon.CARBON_DEFAULTS.items()}
        self.zone = tk.StringVar(value=carbon.zone_for_r(carbon.CARBON_DEFAULTS["rs_ratio"]))

        # left panel scrolls, so every button stays reachable on small screens
        holder = ttk.Frame(self, width=400)
        holder.pack(side="left", fill="y"); holder.pack_propagate(False)
        bg = ttk.Style(self).lookup("TFrame", "background") or "#dcdad5"
        canvas = tk.Canvas(holder, highlightthickness=0, bg=bg, width=380)
        sb = ttk.Scrollbar(holder, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y"); canvas.pack(side="left", fill="both", expand=True)
        left = ttk.Frame(canvas, padding=10)
        win = canvas.create_window((0, 0), window=left, anchor="nw")
        left.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))

        def _wheel(e):
            if canvas.winfo_containing(e.x_root, e.y_root) and \
               str(canvas.winfo_containing(e.x_root, e.y_root)).startswith(str(holder)):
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
        ttk.Label(p, text="Mangrove Height & Biomass", style="Title.TLabel").pack(anchor="w")
        ttk.Label(p, text="Canopy height (DSM - DTM)  +  above-ground biomass",
                  style="Hint.TLabel").pack(anchor="w", pady=(0, 8))

        s1 = ttk.LabelFrame(p, text=" 1  Input data ", style="Sec.TLabelframe", padding=6)
        s1.pack(fill="x", pady=4)
        self._pick(s1, "DSM", "dsm", TIF)
        self._pick(s1, "DTM", "dtm", TIF)
        self._pick(s1, "NDVI", "ndvi", TIF)
        ttk.Separator(s1).pack(fill="x", pady=(6, 2))
        ttk.Label(s1, text="Optional - leave empty if not available",
                  style="Hint.TLabel").pack(anchor="w")
        self._pick(s1, "GNDVI", "gndvi", TIF)
        self._pick(s1, "NDRE", "ndre", TIF)
        ttk.Label(s1, text="Same area, projected CRS in metres (e.g. UTM)",
                  style="Hint.TLabel").pack(anchor="w")

        s2 = ttk.LabelFrame(p, text=" 2  What is calculated ", style="Sec.TLabelframe", padding=6)
        s2.pack(fill="x", pady=4)
        ttk.Label(s2, text="✔  Canopy Height Model:   CHM = DSM − DTM").pack(anchor="w")
        ttk.Label(s2, text="✔  Mangrove area:   NDVI + canopy height").pack(anchor="w", pady=(3, 0))
        ttk.Label(s2, text="✔  Biomass:   AGB = a × H^b × canopy cover").pack(anchor="w", pady=(3, 0))
        ttk.Label(s2, text="H = mean canopy height (CHM),  cover from NDVI.\n"
                           "No field data needed.  a, b in Advanced settings.",
                  style="Hint.TLabel").pack(anchor="w", padx=(22, 0))
        ttk.Label(s2, text="✔  Carbon:   above-ground + root (+ soil)  →  CO₂e").pack(
            anchor="w", pady=(3, 0))
        ttk.Label(s2, text="IPCC mangrove defaults; climate zone and soil carbon\n"
                           "in Advanced settings.",
                  style="Hint.TLabel").pack(anchor="w", padx=(22, 0))

        s3 = ttk.LabelFrame(p, text=" 3  Output ", style="Sec.TLabelframe", padding=6)
        s3.pack(fill="x", pady=4)
        r = ttk.Frame(s3); r.pack(fill="x", pady=2)
        ttk.Label(r, text="Site name", width=9).pack(side="left")
        ttk.Entry(r, textvariable=self.site).pack(side="left", fill="x", expand=True)
        r = ttk.Frame(s3); r.pack(fill="x", pady=2)
        ttk.Label(r, text="Folder", width=9).pack(side="left")
        ttk.Entry(r, textvariable=self.f["out"]).pack(side="left", fill="x", expand=True)
        ttk.Button(r, text="…", width=3, command=lambda: self.f["out"].set(
            filedialog.askdirectory() or self.f["out"].get())).pack(side="left", padx=(4, 0))

        # advanced (hidden by default)
        self.adv_open = tk.BooleanVar(value=False)
        self.adv_btn = ttk.Button(p, text="▸ Advanced settings", command=self._toggle_adv)
        self.adv_btn.pack(anchor="w", pady=(6, 0))
        self.adv = ttk.Frame(p, padding=(12, 2))
        labels = [("NDVI threshold (mangrove)", "ndvi_thr"),
                  ("Min canopy height (m)", "min_height"),
                  ("Max valid height (m)", "max_height"),
                  ("Biomass cell = plot size (m)", "cell_size"),
                  ("Processing resolution (m)", "proc_res"),
                  ("Biomass equation  a", "agb_a"),
                  ("Biomass equation  b", "agb_b")]
        for i, (lab, k) in enumerate(labels):
            ttk.Label(self.adv, text=lab).grid(row=i, column=0, sticky="w", pady=1)
            ttk.Entry(self.adv, textvariable=self.set[k], width=8).grid(row=i, column=1, padx=6)

        # carbon settings
        i = len(labels)
        ttk.Separator(self.adv).grid(row=i, column=0, columnspan=2, sticky="ew", pady=(6, 2))
        ttk.Label(self.adv, text="Carbon", font=("Segoe UI", 9, "bold"),
                  foreground=GREEN).grid(row=i + 1, column=0, sticky="w")
        ttk.Label(self.adv, text="Climate zone (root:shoot)").grid(row=i + 2, column=0,
                                                                   sticky="w", pady=1)
        cz = ttk.Combobox(self.adv, textvariable=self.zone, state="readonly", width=12,
                          values=list(carbon.CLIMATE_R) + ["Custom"])
        cz.grid(row=i + 2, column=1, padx=6)

        def _zone(*_):
            z = self.zone.get()
            if z in carbon.CLIMATE_R:
                self.cset["rs_ratio"].set(str(carbon.CLIMATE_R[z]))
        self.zone.trace_add("write", _zone)

        def _r(*_):
            try:
                z = carbon.zone_for_r(float(self.cset["rs_ratio"].get()))
            except ValueError:
                z = "Custom"
            if z != self.zone.get():
                self.zone.set(z)
        self.cset["rs_ratio"].trace_add("write", _r)

        clabels = [("Carbon fraction of AGB", "cf_ag"),
                   ("Root:shoot ratio", "rs_ratio"),
                   ("Carbon fraction of roots", "cf_bg"),
                   ("Soil carbon (Mg C/ha, 0 = off)", "soc_stock")]
        for j, (lab, k) in enumerate(clabels, start=i + 3):
            ttk.Label(self.adv, text=lab).grid(row=j, column=0, sticky="w", pady=1)
            ttk.Entry(self.adv, textvariable=self.cset[k], width=8).grid(row=j, column=1, padx=6)
        ttk.Label(self.adv, text="Soil carbon e.g. 43 = Red Sea A. marina (1 m);\n"
                                 "386 = IPCC global default (1 m)",
                  style="Hint.TLabel").grid(row=j + 1, column=0, columnspan=2, sticky="w")
        self.adv_anchor = ttk.Frame(p); self.adv_anchor.pack(fill="x")

        ttk.Button(p, text="▶  RUN", style="Run.TButton", command=self.start).pack(fill="x", pady=(10, 4))
        self.prog = ttk.Progressbar(p, mode="indeterminate"); self.prog.pack(fill="x")
        self.status = ttk.Label(p, text="Select inputs and press RUN", style="Hint.TLabel")
        self.status.pack(anchor="w", pady=(2, 8))

        s4 = ttk.LabelFrame(p, text=" 4  Download results ", style="Sec.TLabelframe", padding=6)
        s4.pack(fill="x")
        self.btn_pdf = ttk.Button(s4, text="⬇  PDF report (maps + results)", style="DL.TButton",
                                  command=self.dl_pdf, state="disabled")
        self.btn_xls = ttk.Button(s4, text="⬇  Excel (maps + predictors)", style="DL.TButton",
                                  command=self.dl_xls, state="disabled")
        self.btn_dir = ttk.Button(s4, text="📂  Open output folder (GeoTIFFs, PNG maps)",
                                  style="DL.TButton", command=self.open_folder, state="disabled")
        for b in (self.btn_pdf, self.btn_xls, self.btn_dir):
            b.pack(fill="x", pady=2)

        s5 = ttk.LabelFrame(p, text=" 5  Carbon deliverables ", style="Sec.TLabelframe", padding=6)
        s5.pack(fill="x", pady=(4, 0))
        self.btn_cpdf = ttk.Button(s5, text="⬇  Carbon report (PDF)", style="DL.TButton",
                                   command=self.dl_carbon_pdf, state="disabled")
        self.btn_cxls = ttk.Button(s5, text="⬇  Carbon Excel (pools + per cell)",
                                   style="DL.TButton", command=self.dl_carbon_xls,
                                   state="disabled")
        for b in (self.btn_cpdf, self.btn_cxls):
            b.pack(fill="x", pady=2)
        ttk.Label(s5, text="Output folder also gets Carbon.tif, Map_Carbon.png,\n"
                           "Map_CO2e.png, Map_Carbon_Pools.png, Carbon_Summary.txt",
                  style="Hint.TLabel").pack(anchor="w")
        self.dl_buttons = (self.btn_pdf, self.btn_xls, self.btn_dir, self.btn_cpdf, self.btn_cxls)

    def _pick(self, parent, label, key, types):
        r = ttk.Frame(parent); r.pack(fill="x", pady=2)
        ttk.Label(r, text=label, width=6).pack(side="left")
        ttk.Entry(r, textvariable=self.f[key]).pack(side="left", fill="x", expand=True)

        def browse():
            path = filedialog.askopenfilename(filetypes=types)
            if path:
                self.f[key].set(path)
                if key == "dsm" and not self.f["out"].get():
                    self.f["out"].set(os.path.join(os.path.dirname(path), "Mangrove_results"))
        ttk.Button(r, text="…", width=3, command=browse).pack(side="left", padx=(4, 0))

    def _toggle_adv(self):
        if self.adv_open.get():
            self.adv.pack_forget(); self.adv_btn.configure(text="▸ Advanced settings")
        else:
            self.adv.pack(fill="x", before=self.adv_anchor); self.adv_btn.configure(text="▾ Advanced settings")
        self.adv_open.set(not self.adv_open.get())

    # ======================================================================
    # RIGHT PANEL - map tabs
    # ======================================================================
    def _right(self, p):
        self.nb = ttk.Notebook(p); self.nb.pack(fill="both", expand=True)
        self.figs, self.canvases = {}, {}
        for key, title in (("chm", "  Canopy Height  "), ("mangrove", "  Mangrove Area  "),
                           ("agb", "  Biomass  ")):
            self._map_tab(key, title)

        # carbon tab
        tab = ttk.Frame(self.nb); self.nb.add(tab, text="  Carbon  ")
        self.tab_carbon = tab
        bar = ttk.Frame(tab, padding=6); bar.pack(fill="x")
        ttk.Label(bar, text="Show").pack(side="left")
        self.c_names = {v[0]: k for k, v in carbon.CARBON_MAPS.items()}
        self.c_show = tk.StringVar(value=carbon.CARBON_MAPS["total_c"][0])
        ttk.Combobox(bar, textvariable=self.c_show, values=list(self.c_names),
                     state="readonly", width=28).pack(side="left", padx=4)
        self.c_show.trace_add("write", lambda *_: self.draw_carbon())
        self._canvas_in(tab, "carbon")

        # swipe tab
        tab = ttk.Frame(self.nb); self.nb.add(tab, text="  ⇆ Swipe  ")
        bar = ttk.Frame(tab, padding=6); bar.pack(fill="x")
        names = ["Canopy height (m)", "NDVI", "Mangrove area", "Biomass (Mg/ha)",
                 "Total carbon (Mg C/ha)", "CO2e (Mg/ha)", "Ground elevation DTM (m)"]
        self.sw_l = tk.StringVar(value="NDVI"); self.sw_r = tk.StringVar(value="Canopy height (m)")
        ttk.Label(bar, text="Left layer").pack(side="left")
        self.cb_l = ttk.Combobox(bar, textvariable=self.sw_l, values=names, state="readonly",
                                 width=22)
        self.cb_l.pack(side="left", padx=4)
        ttk.Label(bar, text="Right layer").pack(side="left", padx=(12, 0))
        self.cb_r = ttk.Combobox(bar, textvariable=self.sw_r, values=names, state="readonly",
                                 width=22)
        self.cb_r.pack(side="left", padx=4)
        self.sw_l.trace_add("write", lambda *_: self.draw_swipe())
        self.sw_r.trace_add("write", lambda *_: self.draw_swipe())
        self.sw_pos = tk.DoubleVar(value=50)
        sl = ttk.Scale(tab, from_=0, to=100, variable=self.sw_pos, command=self._move_swipe)
        sl.pack(fill="x", padx=10)
        ttk.Label(tab, text="Drag the slider to move the divider", style="Hint.TLabel").pack()
        self._canvas_in(tab, "swipe")
        self.swipe_mover = None

        # summary tab
        tab = ttk.Frame(self.nb, padding=10); self.nb.add(tab, text="  Summary  ")
        self.tree = ttk.Treeview(tab, columns=("v",), show="tree headings", height=16)
        self.tree.heading("#0", text="Result"); self.tree.heading("v", text="Value")
        self.tree.column("#0", width=260); self.tree.column("v", width=420)
        self.tree.pack(fill="x")
        ttk.Label(tab, text="Predictors used for biomass", style="Title.TLabel").pack(anchor="w", pady=(14, 4))
        self.ptree = ttk.Treeview(tab, columns=("unit", "what", "imp"), show="tree headings", height=9)
        for c, t, w in (("#0", "Predictor", 200), ("unit", "Unit", 90),
                        ("what", "Meaning", 420), ("imp", "In biomass equation", 130)):
            self.ptree.heading(c, text=t); self.ptree.column(c, width=w)
        self.ptree.pack(fill="both", expand=True)
        for k in core.PREDICTORS:
            t, u, what = core.PREDICTOR_INFO[k][:3]
            self.ptree.insert("", "end", iid=k, text=t,
                              values=(u, what, "YES" if k in core.USED_IN_EQUATION else "reference"))

        # log tab
        tab = ttk.Frame(self.nb); self.nb.add(tab, text="  Log  ")
        self.tab_log = tab
        self.log_box = scrolledtext.ScrolledText(tab, font=("Consolas", 9))
        self.log_box.pack(fill="both", expand=True)

    def _canvas_in(self, tab, key):
        fig = Figure(figsize=(8, 6), dpi=100)
        ax = fig.add_subplot(111); ax.axis("off")
        ax.text(0.5, 0.5, "Run the tool to see the map here", ha="center", va="center",
                fontsize=12, color="#888888", transform=ax.transAxes)
        cv = FigureCanvasTkAgg(fig, master=tab)
        NavigationToolbar2Tk(cv, tab).update()
        cv.get_tk_widget().pack(fill="both", expand=True)
        self.figs[key], self.canvases[key] = fig, cv

    def _map_tab(self, key, title):
        tab = ttk.Frame(self.nb); self.nb.add(tab, text=title)
        self._canvas_in(tab, key)

    def draw_carbon(self):
        if not self.result or "carbon" not in self.result:
            return
        carbon.draw_carbon_map(self.figs["carbon"], self.result, self.c_names[self.c_show.get()])
        self.canvases["carbon"].draw_idle()

    def draw_swipe(self):
        if not self.result:
            return
        self.swipe_mover = core.draw_swipe(self.figs["swipe"], self.result,
                                           self.sw_l.get(), self.sw_r.get(),
                                           self.sw_pos.get() / 100)
        self.canvases["swipe"].draw_idle()

    def _move_swipe(self, _=None):
        if self.swipe_mover:
            self.swipe_mover(self.sw_pos.get() / 100)

    def show_results(self):
        r = self.result
        for k in ("chm", "mangrove", "agb"):
            core.draw_map(self.figs[k], r, k)
            self.canvases[k].draw_idle()
        self.draw_carbon()
        self.draw_swipe()
        self.tree.delete(*self.tree.get_children())
        for k, v in r["stats"].items():
            self.tree.insert("", "end", text=k, values=(v,))
        self.tree.insert("", "end", text="Method", values=(r["method"],))
        c = self.tree.insert("", "end", text="Carbon stock", values=("",), open=True)
        for k, v in r["carbon"]["stats"].items():
            self.tree.insert(c, "end", text=k, values=(v,))
        self.tree.insert(c, "end", text="Carbon method",
                         values=("; ".join(carbon.method_lines(r["carbon"]["params"])),))
        # swipe layers + predictor list follow what the user actually provided
        names = list(r["layers"])
        self.cb_l.configure(values=names); self.cb_r.configure(values=names)
        self.ptree.delete(*self.ptree.get_children())
        for k in r["pred_names"]:
            t, u, what = core.PREDICTOR_INFO[k][:3]
            self.ptree.insert("", "end", iid=k, text=t,
                              values=(u, what, "YES" if k in core.USED_IN_EQUATION else "reference"))
        self.nb.select(self.tab_carbon)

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
            for k, lab in (("dsm", "DSM"), ("dtm", "DTM"), ("ndvi", "NDVI")):
                if not os.path.isfile(self.f[k].get()):
                    raise ValueError(f"Please select the {lab} file.")
            if not self.f["out"].get().strip():
                raise ValueError("Please choose an output folder.")
            opt = {}
            for k, lab in (("gndvi", "GNDVI"), ("ndre", "NDRE")):
                v = self.f[k].get().strip()
                if v and not os.path.isfile(v):
                    raise ValueError(f"{lab} file not found. Select it again or leave it empty.")
                opt[f"{k}_path"] = v or None
            kw = dict(dsm_path=self.f["dsm"].get(), dtm_path=self.f["dtm"].get(),
                      ndvi_path=self.f["ndvi"].get(), out_dir=self.f["out"].get(),
                      log=self.log, **opt,
                      **{k: self._num(v, k) for k, v in self.set.items()},
                      **{k: self._num(v, lab) for (k, v), lab in zip(
                          self.cset.items(), ("Carbon fraction of AGB", "Root:shoot ratio",
                                              "Carbon fraction of roots", "Soil carbon"))})
        except ValueError as e:
            messagebox.showwarning("Check inputs", str(e)); return

        self.inputs = {"DSM": kw["dsm_path"], "DTM": kw["dtm_path"], "NDVI": kw["ndvi_path"]}
        if kw["gndvi_path"]:
            self.inputs["GNDVI"] = kw["gndvi_path"]
        if kw["ndre_path"]:
            self.inputs["NDRE"] = kw["ndre_path"]
        self.log_box.delete("1.0", "end")
        for btn in self.dl_buttons:
            btn.configure(state="disabled")
        self.prog.start(12)
        self.nb.select(self.tab_log)
        threading.Thread(target=self._work, args=(kw,), daemon=True).start()

    def _work(self, kw):
        try:
            res = core.run(**kw)
            def done():
                self.result = res
                self.show_results()
                for btn in self.dl_buttons:
                    btn.configure(state="normal")
                self.status.configure(text="Finished - see maps, then download results")
            self.after(0, done)
        except Exception as e:
            msg = str(e)
            self.log("\nERROR: " + msg); self.log(traceback.format_exc())
            self.after(0, lambda: messagebox.showerror("Error", msg))
        finally:
            self.after(0, self.prog.stop)

    # ======================================================================
    # DOWNLOADS
    # ======================================================================
    def _export(self, func, ext, default, kind):
        path = filedialog.asksaveasfilename(
            initialdir=self.f["out"].get(), initialfile=default, defaultextension=ext,
            filetypes=[(kind, f"*{ext}")])
        if not path:
            return
        self.prog.start(12)

        def work():
            try:
                func(self.result, path, self.site.get(), self.inputs, log=self.log)
                self.after(0, lambda: messagebox.showinfo("Saved", f"{kind} saved:\n{path}"))
            except PermissionError:
                self.after(0, lambda: messagebox.showerror(
                    "Error", "Cannot save - is the file open in another program? Close it and try again."))
            except Exception as e:
                msg = str(e)
                self.log(traceback.format_exc())
                self.after(0, lambda: messagebox.showerror("Error", msg))
            finally:
                self.after(0, self.prog.stop)
        threading.Thread(target=work, daemon=True).start()

    def dl_pdf(self):
        self._export(core.export_report, ".pdf", "Mangrove_Report.pdf", "PDF report")

    def dl_xls(self):
        self._export(core.export_excel, ".xlsx", "Mangrove_Results.xlsx", "Excel workbook")

    def dl_carbon_pdf(self):
        self._export(carbon.export_carbon_report, ".pdf", "Mangrove_Carbon_Report.pdf",
                     "Carbon report")

    def dl_carbon_xls(self):
        self._export(carbon.export_carbon_excel, ".xlsx", "Mangrove_Carbon_Results.xlsx",
                     "Carbon Excel workbook")

    def open_folder(self):
        d = self.f["out"].get()
        if sys.platform.startswith("win"):
            os.startfile(d)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", d])
        else:
            subprocess.Popen(["xdg-open", d])


def _crash_log(text):
    """No console in the .exe, so write startup errors next to it and show them."""
    # Program Files is read-only for normal users, so log to %LOCALAPPDATA%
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
