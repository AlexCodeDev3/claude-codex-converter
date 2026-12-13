"""Small, offline-first Windows UI. All conversion and CLI work runs off the GUI thread."""
from __future__ import annotations

import ctypes
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import codex_cli
from engine import convert
from model import VERSION, TOPIC, fingerprint
from sources import ConversionError

INK = "#17263D"
DIM = "#52637A"
PAPER = "#FFFFFF"
BG = "#F2F5FA"
LINE = "#CFDAE8"
BLUE = "#2357CE"
DARK = "#1C46A5"
GREEN = "#106C53"
RED = "#AA3438"
GOLD = "#8B5309"


class App:
    def __init__(self, root, source="", destination="", name="", skills_only=False):
        self.root = root
        self.busy = False
        self.result = None
        self.installed = set()
        self.events = queue.Queue()
        self.source = tk.StringVar(value=source)
        self.destination = tk.StringVar(value=destination)
        self.name = tk.StringVar(value=name)
        self.skills_only = tk.BooleanVar(value=skills_only)
        self.inputs = []
        self.actions = []
        self.root.title("Claude → Codex   ·   Convertor")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        ratio = float(root.winfo_fpixels("1i")) / 96.0
        self.scale = max(.78, min(ratio, (root.winfo_screenheight()-95)/675, (root.winfo_screenwidth()-36)/855, 1.8))
        self.p = lambda n: round(n*self.scale)
        self.f = lambda n, bold=False: ("Segoe UI", -self.p(n), "bold" if bold else "normal")
        root.option_add("*TCombobox*Listbox.font", self.f(14))
        root.option_add("*tearOff", False)
        icon = Path(__file__).with_name("converter.ico")
        if icon.exists() and os.name == "nt":
            try:
                root.iconbitmap(str(icon))
                root.iconbitmap(default=str(icon))
            except tk.TclError:
                pass
        self.build()
        root.update_idletasks()
        w, h = max(self.p(850), root.winfo_reqwidth()), root.winfo_reqheight()
        root.minsize(self.p(800),h)
        root.geometry(f"{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h-45)//2)}")
        root.resizable(True, False)
        for v in (self.source, self.destination, self.name, self.skills_only):
            v.trace_add("write", self.invalidate)
        root.bind("<Control-Return>", lambda event:self.start())
        root.after(100,self.poll)

    def label(self, parent, text, size=14, color=INK, bold=False, **kw):
        return tk.Label(parent,text=text,bg=parent["bg"],fg=color,font=self.f(size,bold),anchor="w",padx=0,pady=0,**kw)

    def button(self, parent, title, action, primary=False, subtle=False):
        base, hover, text = (BLUE,DARK,PAPER) if primary else (
            ("#E7EFFD","#D8E6FA",DARK) if subtle else ("#EAEFF6","#DAE3F1",INK))
        ctl = tk.Button(parent,text=title,command=action,bg=base,fg=text,activebackground=hover,
                        activeforeground=text,disabledforeground="#9BAAC0" if not primary else "#CDDCF6",
                        relief="flat",bd=0,highlightthickness=0,padx=self.p(15),pady=self.p(8),
                        cursor="hand2",font=self.f(14,True))
        ctl.bind("<Enter>",lambda e:ctl.configure(bg=hover) if ctl["state"]!="disabled" else None)
        ctl.bind("<Leave>",lambda e:ctl.configure(bg=base))
        ctl.bind("<FocusIn>",lambda e:ctl.configure(underline=0))
        ctl.bind("<FocusOut>",lambda e:ctl.configure(underline=-1))
        return ctl

    def entry(self, parent, var, width=18):
        p = self.p
        shell = tk.Frame(parent,bg=PAPER,highlightthickness=1,highlightbackground=LINE)
        field = tk.Entry(shell,textvariable=var,bd=0,relief="flat",bg=PAPER,fg=INK,insertbackground=BLUE,
                         font=self.f(15),width=width,selectbackground=BLUE)
        field.pack(fill="both",expand=True,padx=p(10),pady=p(7))
        field.bind("<FocusIn>",lambda e:shell.config(highlightbackground=BLUE))
        field.bind("<FocusOut>",lambda e:shell.config(highlightbackground=LINE))
        menu = tk.Menu(field,tearoff=0,font=self.f(14))
        for title, event in (("Decupează","<<Cut>>"),("Copiază","<<Copy>>"),("Lipește","<<Paste>>"),
                             ("Selectează tot","<<SelectAll>>")):
            menu.add_command(label=title,command=lambda v=event:field.event_generate(v))
        field.bind("<Button-3>",lambda e:menu.tk_popup(e.x_root,e.y_root))
        self.inputs.append(field)
        return shell

    def build(self):
        p, root = self.p, self.root
        top = tk.Frame(root,bg=INK)
        top.pack(fill="x")
        head = tk.Frame(top,bg=INK)
        head.pack(fill="x",padx=p(28),pady=p(20))
        mark = tk.Canvas(head,width=p(46),height=p(46),highlightthickness=0,bg=INK)
        mark.pack(side="left",padx=(0,p(15)))
        for points, color in [((6,11,36,11,28,3),"#7DADFF"),((40,33,10,33,18,41),"#69E4C0")]:
            mark.create_line(*[p(i) for i in points],fill=color,width=p(5),joinstyle="round",capstyle="round")
        text = tk.Frame(head,bg=INK)
        text.pack(side="left")
        self.label(text,"Claude → Codex",26,PAPER,True).pack(anchor="w")
        self.label(text,"Convertor de skill-uri și pluginuri",14,"#C5D2E4").pack(anchor="w")
        ok = codex_cli.locate() is not None
        self.label(head,"●  Codex CLI detectat" if ok else "○  Doar verificare locală",
                   13,"#8DECCA" if ok else "#FDE6A0",True).pack(side="right")
        main = tk.Frame(root,bg=BG)
        main.pack(fill="both",expand=True,padx=p(26),pady=(p(20),p(14)))
        panel = tk.Frame(main,bg=PAPER,highlightthickness=1,highlightbackground="#E1E7F0")
        panel.pack(fill="x")
        form = tk.Frame(panel,bg=PAPER)
        form.pack(fill="x",padx=p(22),pady=p(18))
        self.label(form,"Sursă",16,INK,True).pack(anchor="w")
        self.label(form,"Lipește un link public GitHub sau GitLab ori alege un folder, ZIP, fișier Markdown sau manifest.",
                   13,DIM).pack(anchor="w",pady=(p(2),p(9)))
        row = tk.Frame(form,bg=PAPER)
        row.pack(fill="x")
        for text,cmd in [("Fișier…",self.choose_file),("Folder…",self.choose_folder)]:
            btn = self.button(row,text,cmd)
            btn.pack(side="right",padx=(p(8),0))
            self.inputs.append(btn)
        self.entry(row,self.source).pack(fill="both",expand=True)
        self.inputs[-1].focus_set()
        sub = tk.Frame(form,bg=PAPER)
        sub.pack(fill="x",pady=(p(16),p(17)))
        name = tk.Frame(sub,bg=PAPER)
        name.pack(side="right",fill="y",padx=(p(20),0))
        self.label(name,"Nume nou (opțional)",14,INK,True).pack(anchor="w",pady=(0,p(6)))
        self.entry(name,self.name,21).pack(fill="both",expand=True)
        dest = tk.Frame(sub,bg=PAPER)
        dest.pack(fill="both",expand=True)
        self.label(dest,"Folder de destinație",14,INK,True).pack(anchor="w",pady=(0,p(6)))
        btn = self.button(dest,"Alege…",self.choose_dest)
        btn.pack(side="right",padx=(p(8),0))
        self.inputs.append(btn)
        self.entry(dest,self.destination).pack(fill="both",expand=True)
        self.inputs[-1].xview_moveto(1)
        tk.Frame(form,bg="#E4EAF3",height=1).pack(fill="x",pady=(0,p(15)))
        row = tk.Frame(form,bg=PAPER)
        row.pack(fill="x")
        self.convert_btn = self.button(row,"Convertește și verifică",self.start,primary=True)
        self.convert_btn.pack(side="right")
        self.inputs.append(self.convert_btn)
        check = tk.Checkbutton(row,text="Doar skill-uri",variable=self.skills_only,fg=INK,bg=PAPER,
                               activebackground=PAPER,activeforeground=BLUE,font=self.f(14,True),cursor="hand2",
                               padx=p(3),highlightthickness=0,bd=0)
        check.pack(side="left")
        self.inputs.append(check)
        self.label(row,"Fără hook-uri și servere MCP",13,DIM).pack(side="left",padx=(p(6),0))
        track = tk.Frame(main,bg=BG,height=p(5))
        track.pack(fill="x",pady=(p(7),p(7)))
        self.bar = ttk.Progressbar(track,mode="indeterminate")
        area = tk.Frame(main,bg=PAPER,highlightthickness=1,highlightbackground="#E1E7F0")
        area.pack(fill="both",expand=True)
        content = tk.Frame(area,bg=PAPER)
        content.pack(fill="both",expand=True,padx=p(22),pady=p(17))
        self.title = self.label(content,"Rezultatul conversiei",17,INK,True)
        self.title.pack(fill="x")
        self.detail = self.label(content,"Aici vei vedea ce recunoaște Codex și ce necesită adaptare.",14,DIM)
        self.detail.pack(fill="x",pady=(p(4),p(12)))
        controls = tk.Frame(content,bg=PAPER)
        controls.pack(fill="x")
        self.install_btn = self.button(controls,"Instalează în Codex",self.confirm_install,subtle=True)
        self.install_btn.pack(side="right",padx=(p(10),0))
        self.report_btn = self.button(controls,"Vezi raportul",self.show_report)
        self.report_btn.pack(side="right",padx=(p(8),0))
        self.folder_btn = self.button(controls,"Deschide folderul",self.open_folder)
        self.folder_btn.pack(side="right",padx=(p(8),0))
        self.combo = ttk.Combobox(controls,font=self.f(14),state="disabled",width=15)
        self.combo.set("Niciun plugin")
        self.combo.pack(fill="both",expand=True)
        self.combo.bind("<<ComboboxSelected>>",lambda event:self.select())
        self.actions = [self.report_btn,self.folder_btn,self.install_btn]
        for btn in self.actions:
            btn.config(state="disabled")
        footer = tk.Frame(main,bg=BG)
        footer.pack(fill="x",pady=(p(13),0))
        self.label(footer,"Verificarea citește pachetul fără să-i execute comenzile. Inspectează-l înainte de instalare.",12,DIM).pack(side="left")
        self.label(footer,"v" + VERSION,12,DIM).pack(side="right")

    def choose_folder(self):
        path = filedialog.askdirectory(parent=self.root,title="Alege folderul Claude Code",mustexist=True)
        if path:
            self.source.set(path)

    def choose_file(self):
        path = filedialog.askopenfilename(parent=self.root,title="Alege o arhivă sau un fișier",
            filetypes=[("Extensii Claude","*.zip *.md *.json"),("Arhivă ZIP","*.zip"),
                       ("Skill, comandă, stil sau agent","*.md"),("Plugin, LSP sau MCP","*.json")])
        if path:
            self.source.set(path)

    def choose_dest(self):
        path = filedialog.askdirectory(parent=self.root,title="Alege destinația")
        if path:
            self.destination.set(path)

    def invalidate(self,*_):
        if self.busy:
            return
        self.result = None
        self.title.config(text="Rezultatul conversiei",fg=INK)
        self.detail.config(text="Aici vei vedea ce recunoaște Codex și ce necesită adaptare.")
        self.combo.config(state="disabled",values=[])
        self.combo.set("Niciun plugin")
        for button in self.actions:
            button.config(state="disabled")

    def begin(self, fn):
        self.busy = True
        self.bar.place(relwidth=1,relheight=1)
        self.bar.start(12)
        for item in self.inputs + self.actions + [self.combo]:
            item.config(state="disabled")
        def background():
            try:
                self.events.put(fn())
            except Exception as exc:
                message = str(exc) if isinstance(exc,(ConversionError,OSError,ValueError)) else (
                    f"Nu am putut procesa pachetul ({type(exc).__name__}). Verifică sursa și structura fișierelor.")
                self.events.put(("error",message))
        threading.Thread(target=background,daemon=True).start()

    def start(self):
        if self.busy:
            return
        if not self.source.get().strip() or not self.destination.get().strip():
            self.title.config(text="Completează sursa și destinația.",fg=GOLD)
            return
        self.invalidate()
        args = self.source.get(), self.destination.get(), self.name.get(), self.skills_only.get()
        self.title.config(text="Conversie în curs…",fg=BLUE)
        self.detail.config(text="Citesc sursa…")
        self.begin(lambda:("done", convert(args[0],args[1],name=args[2],skills_only=args[3],
                                progress=lambda msg:self.events.put(("progress",msg)))))

    def poll(self):
        while not self.events.empty():
            kind, data = self.events.get()
            if kind == "progress":
                self.detail.config(text=data[:95])
                continue
            self.busy = False
            self.bar.stop()
            self.bar.place_forget()
            for item in self.inputs:
                item.config(state="normal")
            if kind == "done":
                self.result = data
            elif kind == "installed":
                self.installed.add(data)
            self.render()
            if kind == "error":
                self.title.config(text="Operația s-a oprit",fg=RED)
                self.detail.config(text=data[:91] + ("…" if len(data)>91 else ""))
                messagebox.showerror("Verifică pachetul",data,parent=self.root)
            elif kind == "installed":
                self.title.config(text="Plugin instalat și activat",fg=GREEN)
                pkg = self.selected()
                hint = f" Încearcă ${pkg.name}:{pkg.skills[0]}." if pkg and pkg.skills else ""
                self.detail.config(text="Deschide un chat nou în Codex." + hint)
        self.root.after(85,self.poll)

    def render(self):
        if not self.result:
            return
        report = self.result[1]
        totals = report.totals()
        status = f"{totals['verified']} din {len(report.packages)} pluginuri recunoscute de Codex"
        if not totals["plugins"]:
            status = "Niciun plugin generat"
        elif len(report.packages) == 1 and totals["verified"] == 1:
            status = "Plugin recunoscut de Codex"
        elif not totals["verified"] and not totals["errors"]:
            status = "Catalog generat · verificare locală"
        if totals["errors"]:
            status += f"  ·  Erori {totals['errors']}"
        elif totals["manual"]:
            status += "  ·  Adaptări necesare"
        self.title.config(text=status,fg=RED if totals["errors"] else GOLD if totals["manual"] or
                          totals["verified"] != len(report.packages) else GREEN)
        summary = [f"{totals[key]} {label}" for key,label in (("skills","skill-uri"),("mcp","MCP"),
                   ("hooks","hook-uri"),("lsp","LSP"),("palettes","palete"),("skipped","omise")) if totals[key]]
        summary += [f"De adaptat {totals['manual']}", f"De verificat {totals['review']}"]
        self.detail.config(text="   ·   ".join(summary))
        self.report_btn.config(state="normal")
        self.folder_btn.config(state="normal")
        if report.active:
            previous = self.combo.get()
            names = [p.name for p in report.active]
            self.combo.config(state="readonly",values=names)
            self.combo.current(names.index(previous) if previous in names else 0)
        self.select()

    def selected(self):
        if self.result:
            return next((p for p in self.result[1].active if p.name == self.combo.get()),None)

    def select(self):
        pkg = self.selected()
        installed = pkg and (pkg.name + "@" + self.result[1].catalog) in self.installed
        active = pkg and pkg.installable and not self.busy and not installed
        self.install_btn.config(state="normal" if active else "disabled",text="Instalat" if installed else "Instalează în Codex")

    def confirm_install(self):
        pkg = self.selected()
        if self.busy or not pkg or not pkg.installable:
            return
        folder, report = self.result
        notes = [n for n in pkg.notes if n.level in ("review","manual")]
        msg = (f"Instalezi {pkg.name} în profilul Codex curent?\n\n"
               f"{len(pkg.skills)} skill-uri, {len(pkg.hooks)} hook-uri și {len(pkg.servers)} servere MCP.\n"
               f"Puncte de verificat sau adaptat în raport — {len(notes)}.\n\n"
               "Codex va înregistra catalogul local și va activa pluginul. Păstrează folderul rezultat. "
               "Scripturile pot rula la utilizare. Continuă doar dacă ai verificat sursa și permisiunile.")
        if messagebox.askyesno("Confirmă instalarea",msg,default="no",parent=self.root):
            self.title.config(text="Instalez pluginul selectat…",fg=BLUE)
            self.begin(lambda:("installed",codex_cli.install(folder,report,pkg)))

    def open_folder(self):
        if self.result:
            folder = self.result[0]
            if not folder.is_dir():
                messagebox.showerror("Folder indisponibil","Rezultatul a fost mutat sau șters.",parent=self.root)
                return
            if os.name == "nt":
                os.startfile(str(folder))
            else:
                subprocess.Popen(["open" if sys.platform=="darwin" else "xdg-open",str(folder)])

    def open_gallery(self, package, parent):
        try:
            root = self.result[0] / "plugins" / package.name
            file = root / package.gallery
            if (not package.gallery or not file.is_file() or file.name != "galerie.html"
                    or not file.resolve().is_relative_to(root.resolve()) or fingerprint(root) != package.digest):
                raise ConversionError("Galeria s-a schimbat după verificare. Repetă conversia.")
            if os.name == "nt":
                os.startfile(str(file))
            else:
                subprocess.Popen(["open" if sys.platform=="darwin" else "xdg-open",str(file)])
        except (OSError, ConversionError) as exc:
            messagebox.showerror("Galerie indisponibilă",str(exc),parent=parent)

    def show_report(self):
        if not self.result:
            return
        p = self.p
        folder, report = self.result
        win = tk.Toplevel(self.root)
        win.title("Raport de compatibilitate")
        win.configure(bg=PAPER)
        win.geometry(f"{p(785)}x{p(610)}+{self.root.winfo_x()+p(25)}+{self.root.winfo_y()+p(10)}")
        win.transient(self.root)
        win.bind("<Escape>",lambda event:win.destroy())
        if report.external:
            row = tk.Frame(win,bg=BG)
            row.pack(fill="x")
            self.label(row,f"Surse externe ({len(report.external)})",14,INK,True).pack(side="left",padx=p(14))
            links = sorted(report.external,key=lambda s:s["name"])
            options = ttk.Combobox(row,font=self.f(14),state="readonly",values=[s["name"] for s in links])
            options.current(0)
            def use_source():
                if self.busy or options.current() < 0:
                    return
                self.source.set(links[options.current()]["url"])
                self.name.set("")
                win.destroy()
                self.title.config(text="Sursă externă selectată",fg=BLUE)
                self.detail.config(text="Verifică linkul și apasă Convertește și verifică pentru a începe descărcarea.")
            self.button(row,"Folosește linkul",use_source,subtle=True).pack(side="right",padx=p(14),pady=p(10))
            options.pack(fill="x",expand=True,pady=p(12))
        galleries = [pkg for pkg in report.active if pkg.gallery]
        if galleries:
            bar = tk.Frame(win,bg=BG)
            bar.pack(fill="x")
            self.label(bar,"Palete pentru Codex",14,INK,True).pack(side="left",padx=p(14))
            select = ttk.Combobox(bar,font=self.f(14),state="readonly",
                                  values=[f"{pkg.name}  ·  {len(pkg.palettes)} palete" for pkg in galleries])
            select.current(0)
            self.button(bar,"Deschide galeria",lambda:self.open_gallery(galleries[select.current()],win),
                        subtle=True).pack(side="right",padx=p(14),pady=p(8))
            select.pack(fill="x",expand=True,pady=p(10))
        frame = tk.Frame(win,bg=PAPER)
        frame.pack(fill="both",expand=True,padx=p(18),pady=(p(15),p(6)))
        note = tk.Text(frame,wrap="word",relief="flat",padx=p(7),pady=p(5),fg=INK,bg=PAPER,
                       font=self.f(14),spacing1=p(2),spacing3=p(3),height=6)
        scroll = ttk.Scrollbar(frame,orient="vertical",command=note.yview)
        note.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        note.pack(fill="both",expand=True)
        for tag,size,fg,weight in [("main",21,INK,True),("sub",17,BLUE,True),("code",14,DARK,False),
                                  ("manual",14,GOLD,True),("review",14,GOLD,True),
                                  ("info",14,GREEN,True),("error",14,RED,True)]:
            note.tag_configure(tag,font=self.f(size,weight),foreground=fg)
        note.insert("end","Raport de compatibilitate\n","main")
        note.insert("end",f"{report.codex or 'Doar verificare locală'}   ·   {report.catalog}\n\n")
        note.insert("end","Verificarea confirmă ce poate citi Codex. Testează separat serviciile externe, "
                    "dependențele, permisiunile și comportamentul fiecărui skill.\n")
        totals = report.totals()
        note.insert("end",f"\n{totals['verified']} din {len(report.packages)} recunoscute  ·  "
                    f"{totals['skipped']} omise  ·  {totals['manual']} de adaptat  ·  {totals['review']} de verificat\n","sub")
        if totals["lsp"]:
            note.insert("end",f"{totals['on_path']} din {totals['lsp']} servere de limbaj găsite în PATH. "
                        "Inspecția locală folosește Python 3.10+. Testează separat analiza semantică.\n")
        for item in [report,*report.packages]:
            if item is not report:
                note.insert("end",f"\n{item.name}   ·   {item.status()}\n","sub")
                note.insert("end",f"{item.mode}   ·   {len(item.skills)} skill-uri   ·   {len(item.servers)} MCP   ·   {len(item.hooks)} hook-uri\n")
                if item.palettes and item.included:
                    note.insert("end",f"{len(item.palettes)} palete statice pentru aplicație și terminal\n")
                for lang in item.languages if item.included else []:
                    state = "găsit în PATH" if lang["on_path"] else "lipsește din PATH"
                    mode = "MCP" if lang["server"] else "doar inspecție locală"
                    note.insert("end",f"{lang['command']}  ·  {state}  ·  {mode}\n")
                for skill in item.skills if item.included else []:
                    note.insert("end",f"  ${item.name}:{skill}\n","code")
                for label,vals in [("MCP",item.servers),("Hook-uri",item.hooks),("Variabile",item.required_env)]:
                    if vals:
                        note.insert("end",label + "   ·   " + ", ".join(vals) + "\n")
            for n in item.notes:
                note.insert("end",TOPIC[n.level] + "   ",n.level)
                note.insert("end",f"{n.where} — {n.message}\n")
        note.config(state="disabled")
        actions = tk.Frame(win,bg=PAPER)
        actions.pack(fill="x",padx=p(20),pady=p(12))
        def copy():
            win.clipboard_clear()
            win.clipboard_append(report.markdown())
            copy_btn.config(text="Copiat")
        copy_btn = self.button(actions,"Copiază raportul",copy)
        copy_btn.pack(side="left")
        self.button(actions,"Închide",win.destroy,primary=True).pack(side="right")
        win.focus_set()

    def close(self):
        if self.busy:
            messagebox.showinfo("Operație în curs","Așteaptă finalizarea operației înainte să închizi aplicația.",parent=self.root)
        else:
            self.root.destroy()


def launch(source="",destination="",name="",skills_only=False):
    if os.name == "nt":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError,OSError):
            pass
    root = tk.Tk()
    App(root,source,destination,name,skills_only)
    root.mainloop()
