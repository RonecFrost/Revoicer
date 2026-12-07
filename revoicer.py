import json
import queue
import threading
from tkinter import filedialog
from adaptive import profile_file
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
import numpy as np
import sounddevice as sd
from remote import Remote
from voice import RATE, BLOCK, DEFAULT, CONTROLS, ADAPTIVE_CONTROLS, PRESETS, Voice, sanitize

DATA = Path.home()/ "Revoicer"
DATA.mkdir(exist_ok=True)
FILE = DATA/"presets.json"

class Audio:
    def __init__(self):
        self.streams=[]
        self.params=DEFAULT.copy()
        self.bypass=False
        self.level=-80.
        self.output_level=-80.
        self.drops=0
        self.error=""
    def start(self,source,dest,monitor):
        self.stop()
        self.engine=Voice()
        self.drops=0
        self.error=""
        self.queues=[queue.Queue(maxsize=5) for _ in range(1+(monitor is not None))]
        def capture(data,frames,timing,status):
            try:
                if status: self.drops+=1
                x=data[:,0]
                self.level=float(20*np.log10(np.sqrt(np.mean(x*x))+1e-8))
                y=self.engine.process(x,self.params,self.bypass)
                self.output_level=float(20*np.log10(np.sqrt(np.mean(y*y))+1e-8))
                for q in self.queues:
                    try: q.put_nowait(y)
                    except queue.Full:
                        self.drops+=1
                        try: q.get_nowait()
                        except queue.Empty: pass
                        try: q.put_nowait(y)
                        except queue.Full: pass
            except Exception as e:
                self.error=str(e)
        def output(q):
            pending=np.empty(0,np.float32)
            def play(data,frames,timing,status):
                nonlocal pending
                if status: self.drops+=1
                data.fill(0)
                pos=0
                while pos<frames:
                    if not len(pending):
                        try: pending=q.get_nowait()
                        except queue.Empty: break
                    take=min(frames-pos,len(pending))
                    data[pos:pos+take,:]=pending[:take,None]
                    pending=pending[take:]
                    pos+=take
            return play
        try:
            for i,dev in enumerate([dest]+([monitor] if monitor is not None else [])):
                info=sd.query_devices(dev)
                channels=min(2,info["max_output_channels"])
                s=sd.OutputStream(device=dev,samplerate=RATE,blocksize=BLOCK,
                                  channels=channels,dtype="float32",callback=output(self.queues[i]))
                self.streams.append(s)
            s=sd.InputStream(device=source,samplerate=RATE,blocksize=BLOCK,
                             channels=1,dtype="float32",callback=capture)
            self.streams.append(s)
            s.start()
            for stream in self.streams[:-1]: stream.start()
        except Exception:
            self.stop()
            raise
    def stop(self):
        for s in reversed(self.streams):
            try: s.abort()
            except Exception: pass
            try: s.close()
            except Exception: pass
        self.streams=[]
        self.level=self.output_level=-80.

class App:
    def __init__(self,root):
        self.root=root
        root.title("Revoicer | NPC Voice Workshop v0.3")
        root.geometry("1020x820")
        root.minsize(760,610)
        root.configure(bg="#151821")
        self.audio=Audio()
        self.remote=None
        self.custom={}
        self.folder=""
        self.active="Natural"
        self.folders=set()
        self.library=DATA/"library"
        self.library.mkdir(exist_ok=True)
        try:
            raw=json.loads(FILE.read_text(encoding="utf8"))
            if isinstance(raw,dict):
                self.custom={str(k):sanitize(v) for k,v in raw.items() if isinstance(v,dict)}
        except (OSError,ValueError): pass
        for p in self.library.rglob("*"):
            if p.is_dir():self.folders.add(p.relative_to(self.library).as_posix())
            elif p.suffix==".json":
                try:self.custom[p.relative_to(self.library).as_posix()[:-5]]=sanitize(json.loads(p.read_text(encoding="utf8")))
                except (ValueError,OSError):pass
        self.persist()
        style=ttk.Style(root); style.theme_use("clam")
        style.configure(".",background="#202431",foreground="#e4e7ee",fieldbackground="#303645",font=("Segoe UI",10))
        style.configure("TFrame",background="#151821")
        style.configure("TLabel",background="#151821",foreground="#e4e7ee")
        style.configure("TButton",background="#303645",padding=6)
        style.map("TButton",background=[("active","#465269")])
        style.configure("TCombobox",fieldbackground="#303645",foreground="#e4e7ee",arrowcolor="#e4e7ee")
        style.map("TCombobox",fieldbackground=[("readonly","#303645")],foreground=[("readonly","#e4e7ee")])
        style.configure("TCheckbutton",background="#151821")
        style.configure("Title.TLabel",font=("Segoe UI",22,"bold"))
        style.configure("Sub.TLabel",foreground="#a3afc1")
        style.configure("Horizontal.TProgressbar",background="#55b6a8",troughcolor="#303645")
        base=ttk.Frame(root,padding=18); base.pack(fill="both",expand=True)
        ttk.Label(base,text="REVOICER",style="Title.TLabel").pack(anchor="w")
        ttk.Label(base,text="NPC voice workshop  /  Local CPU processing  /  v0.3",style="Sub.TLabel").pack(anchor="w",pady=(0,10))
        routes=ttk.Frame(base); routes.pack(fill="x")
        self.inbox=ttk.Combobox(routes,state="readonly"); self.outbox=ttk.Combobox(routes,state="readonly"); self.monbox=ttk.Combobox(routes,state="readonly")
        for i,(label,box) in enumerate([("Microphone input",self.inbox),("Discord output (CABLE Input)",self.outbox),("Headphone monitor (optional)",self.monbox)]):
            ttk.Label(routes,text=label).grid(row=0,column=i,sticky="w")
            box.grid(row=1,column=i,sticky="ew",padx=(0,8))
            routes.columnconfigure(i,weight=1)
        transport=ttk.Frame(base); transport.pack(fill="x",pady=8)
        self.startbtn=ttk.Button(transport,text="Start audio",command=self.toggle); self.startbtn.pack(side="left")
        ttk.Button(transport,text="Refresh devices",command=self.refresh).pack(side="left",padx=6)
        self.bypass=tk.BooleanVar()
        ttk.Checkbutton(transport,text="Natural voice bypass",variable=self.bypass,command=self.update_params).pack(side="left",padx=8)
        ttk.Button(transport,text="Phone remote",command=self.toggle_remote).pack(side="left",padx=6)
        self.status=ttk.Label(transport,text="Stopped",style="Sub.TLabel"); self.status.pack(side="right")
        meters=ttk.Frame(base); meters.pack(fill="x",pady=(0,10))
        self.meters=[]
        for i,name in enumerate(["Input","Processed output"]):
            ttk.Label(meters,text=name).grid(row=0,column=i,sticky="w")
            m=ttk.Progressbar(meters,maximum=60); m.grid(row=1,column=i,sticky="ew",padx=(0,8)); self.meters.append(m)
            meters.columnconfigure(i,weight=1)
        self.active_label=ttk.Label(base,text="Active voice: Natural",style="Title.TLabel")
        self.active_label.pack(anchor="w",pady=8)
        nav=ttk.Frame(base);nav.pack(fill="x")
        ttk.Button(nav,text="Up",command=self.up).pack(side="left")
        self.path_label=ttk.Label(nav,text="Voice Library");self.path_label.pack(side="left",padx=12)
        ttk.Button(nav,text="New folder",command=self.new_folder).pack(side="right")
        ttk.Button(nav,text="New preset",command=lambda:self.edit_preset(None)).pack(side="right",padx=8)
        self.list=ttk.Treeview(base,columns=("type",),show="tree headings",selectmode="browse")
        self.list.heading("#0",text="Name");self.list.heading("type",text="Kind")
        self.list.column("type",width=110,stretch=False);self.list.pack(fill="both",expand=True,pady=8)
        self.list.bind("<Double-1>",lambda e:self.select())
        self.list.bind("<Return>",lambda e:self.select())
        actions=ttk.Frame(base);actions.pack(fill="x")
        for text,fn in [("Open / Activate",self.select),("Edit / duplicate",self.edit_selected),("Move / rename",self.move_selected),("Delete",self.delete)]:
            ttk.Button(actions,text=text,command=fn).pack(side="left",padx=4)
        ttk.Label(base,text="Use headphones for monitoring. In Discord select CABLE Output as the microphone.",style="Sub.TLabel").pack(anchor="w",pady=(10,0))
        self.refresh(); self.populate(); self.update_params()
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.after(100,self.tick)
    def refresh(self):
        if self.audio.streams:
            messagebox.showinfo("Audio running","Stop audio before refreshing devices."); return
        try:
            devices=sd.query_devices(); apis=sd.query_hostapis()
            self.inputs={}; self.outputs={}
            for i,d in enumerate(devices):
                name=f"{i}: {d['name']} [{apis[d['hostapi']]['name']}]"
                if d["max_input_channels"]: self.inputs[name]=i
                if d["max_output_channels"]: self.outputs[name]=i
            ins=list(self.inputs); outs=list(self.outputs)
            self.inbox["values"]=ins; self.outbox["values"]=outs; self.monbox["values"]=["Off"]+outs
            def pick(items,idx): return next((s for s in items if s.startswith(str(idx)+":")),items[0] if items else "")
            self.inbox.set(pick(ins,sd.default.device[0]))
            self.outbox.set(next((s for s in outs if "cable input" in s.lower() and "wasapi" in s.lower()),next((s for s in outs if "cable input" in s.lower()),"")))
            self.monbox.set("Off")
        except Exception as e: messagebox.showerror("Audio devices",str(e))
    def toggle(self):
        if self.audio.streams:
            self.audio.stop(); self.startbtn.configure(text="Start audio"); return
        try:
            src=self.inputs[self.inbox.get()]; dest=self.outputs[self.outbox.get()]
            mon=self.outputs.get(self.monbox.get())
            if mon==dest: raise ValueError("Monitor and Discord output must be different devices.")
            self.audio.start(src,dest,mon); self.startbtn.configure(text="Stop audio")
        except Exception as e: messagebox.showerror("Cannot start audio",str(e)+"\nSelect compatible 48 kHz devices. Install VB-CABLE if needed.")
    def update_params(self):
        self.audio.bypass=self.bypass.get()
        self.active_label.configure(text="Active voice: "+("Natural (bypass)" if self.audio.bypass else self.active))
    def load(self,values):
        self.audio.params=sanitize(values)
        self.update_params()
    def key(self,name):
        return self.folder+"/"+name if self.folder else name
    def valid(self,key):
        if not key or len(key)>240:raise ValueError("Invalid path")
        for part in key.split("/"):
            if not part.strip() or part in (".","..") or part[-1] in " ." or any(ch in part for ch in '<>:"\\|?*') or any(ord(ch)<32 for ch in part) or part.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*[f"COM{i}" for i in range(1,10)],*[f"LPT{i}" for i in range(1,10)]}:
                raise ValueError("Invalid folder or preset name")
        return key
    def populate(self):
        children=self.list.get_children()
        if children:self.list.delete(*children)
        self.path_label.configure(text="Voice Library / "+self.folder)
        prefix=self.folder+"/" if self.folder else ""
        folders=set(self.folders)
        for key in self.custom:
            parts=key.split("/")
            folders.update("/".join(parts[:i]) for i in range(1,len(parts)))
        for key in sorted(folders):
            if key.startswith(prefix) and "/" not in key[len(prefix):]:
                self.list.insert("","end",text=key[len(prefix):],values=("Folder",),iid="f:"+key)
        for key in sorted({**PRESETS,**self.custom}):
            if key.startswith(prefix) and "/" not in key[len(prefix):]:
                self.list.insert("","end",text=key[len(prefix):],values=("Built-in" if key in PRESETS else "Preset",),iid="p:"+key)
    def selected(self):
        sel=self.list.selection()
        return sel[0] if sel else ""
    def select(self):
        item=self.selected()
        if item.startswith("f:"):
            self.folder=item[2:];self.populate()
        elif item.startswith("p:"):
            self.active=item[2:];self.bypass.set(False);self.load({**PRESETS,**self.custom}[self.active])
    def up(self):
        self.folder=self.folder.rpartition("/")[0];self.populate()
    def new_folder(self):
        name=simpledialog.askstring("New folder","Folder name:",parent=self.root)
        if not name:return
        try:
            key=self.valid(self.key(name.strip()));(self.library/key).mkdir(parents=True,exist_ok=True);self.folders.add(key);self.populate()
        except (ValueError,OSError) as e:messagebox.showerror("Folder",str(e))
    def persist(self):
        for key,p in self.custom.items():
            try:
                path=self.library/(self.valid(key)+".json");path.parent.mkdir(parents=True,exist_ok=True)
                tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(p,indent=2),encoding="utf8");tmp.replace(path)
            except (OSError,ValueError):continue
        # Keep the previous presets.json as a migration backup, not a live store.
        if FILE.exists():
            try:FILE.rename(DATA/"presets-v02-backup.json")
            except OSError:pass
    def edit_selected(self):
        item=self.selected()
        if item.startswith("p:"):self.edit_preset(item[2:])
    def edit_preset(self,key):
        win=tk.Toplevel(self.root);win.title("Preset Workshop");win.geometry("740x730")
        name=tk.StringVar(value=key.split("/")[-1] if key and key not in PRESETS else (key+" copy" if key else ""))
        top=ttk.Frame(win,padding=10);top.pack(fill="x")
        ttk.Label(top,text="Preset name").pack(side="left");ttk.Entry(top,textvariable=name).pack(side="left",fill="x",expand=True,padx=8)
        data=sanitize({**PRESETS,**self.custom}.get(key,{}))
        vars={};labels={}
        status=tk.StringVar(value="Changes are private until you save and activate.")
        def analyze():
            files=filedialog.askopenfilenames(parent=win,title="Choose clean reference speech",filetypes=[("Audio","*.wav *.flac *.ogg *.mp3"),("All files","*.*")])
            if not files:return
            status.set("Analyzing reference recordings...")
            def work():
                try:
                    profiles=[profile_file(f) for f in files]
                    result={k:float(np.median([p[k] for p in profiles])) for k in profiles[0]}
                    def apply():
                        if not win.winfo_exists():return
                        for k,v in result.items():vars[k].set(v)
                        status.set("Reference analyzed. Save preset, then activate to try adaptive matching.")
                    self.root.after(0,apply)
                except Exception as e:
                    msg=str(e);self.root.after(0,lambda:status.set(msg) if win.winfo_exists() else None)
            threading.Thread(target=work,daemon=True).start()
        ttk.Button(top,text="Import reference audio",command=analyze).pack(side="right")
        sample=[None]
        preview=ttk.Frame(win,padding=8);preview.pack(fill="x")
        def record_sample():
            if self.audio.streams:
                status.set("Stop live audio first to record privately.");return
            try:src=self.inputs[self.inbox.get()]
            except KeyError:status.set("Select a microphone first.");return
            status.set("Recording five seconds...")
            def work():
                try:
                    with sd.InputStream(device=src,samplerate=RATE,channels=1,dtype="float32") as stream:
                        x,_=stream.read(RATE*5)
                    sample[0]=x[:,0].copy();self.root.after(0,lambda:status.set("Sample recorded."))
                except Exception as e:
                    msg=str(e);self.root.after(0,lambda:status.set(msg))
            threading.Thread(target=work,daemon=True).start()
        def play_sample(processed):
            if sample[0] is None:status.set("Record a sample first.");return
            monitor=self.outputs.get(self.monbox.get())
            if monitor is None or monitor==self.outputs.get(self.outbox.get()):
                status.set("Select a separate headphone monitor device first.");return
            p=sanitize({k:v.get() for k,v in vars.items()})
            def work():
                try:
                    x=sample[0]
                    if processed:
                        engine=Voice();x=np.concatenate([engine.process(x[i:i+BLOCK],p) for i in range(0,len(x),BLOCK)])
                    with sd.OutputStream(device=monitor,samplerate=RATE,channels=1,dtype="float32") as stream:stream.write(x.reshape(-1,1))
                except Exception as e:
                    msg=str(e);self.root.after(0,lambda:status.set(msg))
            threading.Thread(target=work,daemon=True).start()
        ttk.Button(preview,text="Record 5s privately",command=record_sample).pack(side="left")
        ttk.Button(preview,text="Play original",command=lambda:play_sample(False)).pack(side="left",padx=5)
        ttk.Button(preview,text="Play processed",command=lambda:play_sample(True)).pack(side="left")

        ttk.Label(win,textvariable=status,wraplength=650).pack(fill="x",padx=10)
        canvas=tk.Canvas(win,bg="#151821",highlightthickness=0);bar=ttk.Scrollbar(win,command=canvas.yview);canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y");canvas.pack(fill="both",expand=True)
        rows=ttk.Frame(canvas,padding=10);wid=canvas.create_window((0,0),window=rows,anchor="nw")
        rows.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(wid,width=e.width))
        for i,(k,label,lo,hi,step) in enumerate(CONTROLS+ADAPTIVE_CONTROLS):
            v=tk.DoubleVar(value=data[k]);vars[k]=v
            ttk.Label(rows,text=label).grid(row=i,column=0,sticky="w",pady=5)
            ttk.Scale(rows,from_=lo,to=hi,variable=v).grid(row=i,column=1,sticky="ew",padx=8)
            lab=ttk.Label(rows,width=9);lab.grid(row=i,column=2)
            v.trace_add("write",lambda *_,v=v,lab=lab:lab.configure(text=f"{v.get():.1f}"));lab.configure(text=f"{v.get():.1f}")
        rows.columnconfigure(1,weight=1)
        def save():
            try:
                dest=self.valid(self.key(name.get().strip()))
                if dest in PRESETS:raise ValueError("Choose a custom name")
                if dest in self.custom and dest!=key and not messagebox.askyesno("Replace?",dest,parent=win):return
                self.custom[dest]=sanitize({k:v.get() for k,v in vars.items()});self.persist();self.populate();win.destroy()
            except (ValueError,OSError) as e:messagebox.showerror("Save",str(e),parent=win)
        ttk.Button(rows,text="Save preset",command=save).grid(row=len(vars),column=0,pady=10)
        ttk.Button(rows,text="Cancel",command=win.destroy).grid(row=len(vars),column=1,pady=10)
    def move_selected(self):
        item=self.selected()
        if not item.startswith("p:") or item[2:] not in self.custom:return
        old=item[2:];new=simpledialog.askstring("Move / rename","Full path relative to Voice Library:",initialvalue=old,parent=self.root)
        if not new or new==old:return
        try:
            new=self.valid(new.strip())
            if new in self.custom or new in PRESETS:raise ValueError("Name exists")
            path=self.library/(new+".json");path.parent.mkdir(parents=True,exist_ok=True)
            (self.library/(old+".json")).replace(path);self.custom[new]=self.custom.pop(old)
            if self.active==old:self.active=new;self.update_params()
            self.populate()
        except (OSError,ValueError) as e:messagebox.showerror("Move",str(e))
    def delete(self):
        item=self.selected()
        if item.startswith("p:") and item[2:] in self.custom and messagebox.askyesno("Delete preset?",item[2:]):
            key=item[2:]
            try:(self.library/(key+".json")).unlink(missing_ok=True);del self.custom[key];self.populate()
            except OSError as e:messagebox.showerror("Delete",str(e))
        elif item.startswith("f:"):
            key=item[2:]
            try:(self.library/key).rmdir();self.folders.discard(key);self.populate()
            except OSError:messagebox.showinfo("Folder","Only empty folders can be deleted.")
    def toggle_remote(self):
        if self.remote:
            self.remote.stop();self.remote=None
            messagebox.showinfo("Phone remote","Remote stopped.");return
        ip=simpledialog.askstring("Phone remote","Enter this PC private IPv4 address (ipconfig). Trusted Wi-Fi only; no port forwarding.",parent=self.root)
        if not ip:return
        try:
            self.remote=Remote(ip.strip())
            messagebox.showinfo("Phone remote",f"PC: {ip.strip()}:8765\nSession token: {self.remote.token}\n\nEnter both in Revoicer Android. Close this window to enable requests. Click Phone remote again to stop.")
        except Exception as e:messagebox.showerror("Phone remote",str(e))
    def remote_tick(self):
        if not self.remote:return
        for _ in range(8):
            try:path,p,f=self.remote.inbox.get_nowait()
            except queue.Empty:break
            if not f.set_running_or_notify_cancel():continue
            try:
                library={**PRESETS,**self.custom}
                if path=="/presets":result={"presets":{k:sanitize(v) for k,v in library.items()}}
                elif path=="/bypass":
                    self.bypass.set(True);self.update_params();result={"message":"Natural voice bypass enabled"}
                elif path=="/activate":
                    name=p.get("name")
                    if name not in library:raise ValueError("Unknown preset")
                    self.active=name;self.bypass.set(False);self.load(library[name]);result={"message":"Activated "+name}
                elif path=="/apply":
                    self.active="Remote preview";self.bypass.set(False);self.load(p);result={"message":"Applied current sliders"}
                elif path=="/upload":
                    name=str(p.get("name","")).strip();params=p.get("params")
                    if not name or len(name)>240 or not isinstance(params,dict):raise ValueError("Invalid preset")
                    self.valid(name)
                    if name in library:raise ValueError("Name already exists; choose a new name")
                    if len(self.custom)>=500:raise ValueError("Preset library full")
                    self.custom[name]=sanitize(params);self.persist();self.populate();result={"message":"Uploaded "+name,"presets":{k:sanitize(v) for k,v in {**PRESETS,**self.custom}.items()}}
                f.set_result(result)
            except Exception as e:f.set_exception(e)
    def tick(self):
        self.remote_tick()
        for meter,level in zip(self.meters,[self.audio.level,self.audio.output_level]):
            meter["value"]=max(0,min(60,level+60))
        self.status.configure(text=("Audio error: "+self.audio.error if self.audio.error else f"Live | interruptions: {self.audio.drops}" if self.audio.streams else "Stopped"))
        self.root.after(100,self.tick)
    def close(self):
        if self.remote:self.remote.stop()
        self.audio.stop(); self.root.destroy()

if __name__=="__main__":
    App(tk.Tk())
    tk.mainloop()
