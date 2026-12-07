import json
import queue
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
from pathlib import Path
import numpy as np
import sounddevice as sd
from remote import Remote
from voice import RATE, BLOCK, DEFAULT, CONTROLS, PRESETS, Voice, sanitize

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
        root.title("Revoicer | NPC Voice Workshop v0.2")
        root.geometry("1020x820")
        root.minsize(760,610)
        root.configure(bg="#151821")
        self.audio=Audio()
        self.remote=None
        self.custom={}
        try:
            raw=json.loads(FILE.read_text(encoding="utf8"))
            if isinstance(raw,dict):
                self.custom={str(k):sanitize(v) for k,v in raw.items() if isinstance(v,dict)}
        except (OSError,ValueError): pass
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
        ttk.Label(base,text="NPC voice workshop  /  Local CPU processing  /  v0.2",style="Sub.TLabel").pack(anchor="w",pady=(0,10))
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
        panel=ttk.Frame(base); panel.pack(fill="both",expand=True)
        side=ttk.Frame(panel); side.pack(side="left",fill="y",padx=(0,16))
        ttk.Label(side,text="NPC presets").pack(anchor="w",pady=(0,4))
        self.list=tk.Listbox(side,width=25,bg="#202431",fg="#e4e7ee",selectbackground="#4b6382",highlightthickness=0,exportselection=False,font=("Segoe UI",11))
        self.list.pack(fill="both",expand=True)
        self.list.bind("<<ListboxSelect>>",self.select)
        ttk.Button(side,text="Save as new preset",command=self.save).pack(fill="x",pady=(6,0))
        ttk.Button(side,text="Delete custom preset",command=self.delete).pack(fill="x",pady=4)
        ttk.Button(side,text="Reset all controls",command=lambda:self.load(DEFAULT)).pack(fill="x")
        editor=ttk.Frame(panel); editor.pack(side="left",fill="both",expand=True)
        ttk.Label(editor,text="Voice effects (changes apply live)").pack(anchor="w")
        canvas=tk.Canvas(editor,bg="#151821",highlightthickness=0)
        bar=ttk.Scrollbar(editor,orient="vertical",command=canvas.yview)
        canvas.configure(yscrollcommand=bar.set)
        bar.pack(side="right",fill="y"); canvas.pack(side="left",fill="both",expand=True)
        rows=ttk.Frame(canvas); win=canvas.create_window((0,0),window=rows,anchor="nw")
        rows.bind("<Configure>",lambda e:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(win,width=e.width))
        canvas.bind("<Enter>",lambda e:canvas.bind_all("<MouseWheel>",lambda ev:canvas.yview_scroll(int(-ev.delta/120),"units")))
        canvas.bind("<Leave>",lambda e:canvas.unbind_all("<MouseWheel>"))
        self.vars={}; self.labels={}
        for i,(key,label,lo,hi,step) in enumerate(CONTROLS):
            ttk.Label(rows,text=label).grid(row=i,column=0,sticky="w",pady=6)
            v=tk.DoubleVar(value=DEFAULT[key]); self.vars[key]=v
            lab=ttk.Label(rows,text=str(DEFAULT[key]),width=7); self.labels[key]=lab
            slider=ttk.Scale(rows,from_=lo,to=hi,variable=v,command=lambda value,k=key,s=step:self.changed(k,s,value))
            slider.grid(row=i,column=1,sticky="ew",padx=10)
            lab.grid(row=i,column=2,sticky="e")
        rows.columnconfigure(1,weight=1)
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
    def changed(self,key,step,value):
        v=round(float(value)/step)*step
        self.vars[key].set(v); self.update_params()
    def update_params(self):
        self.audio.params=sanitize({k:v.get() for k,v in self.vars.items()})
        self.audio.bypass=self.bypass.get()
        for k,v in self.audio.params.items(): self.labels[k].configure(text=f"{v:g}")
    def load(self,values):
        for k,v in sanitize(values).items(): self.vars[k].set(v)
        self.update_params()
    def populate(self):
        self.list.delete(0,"end")
        for name in [*PRESETS,*self.custom]: self.list.insert("end",name)
    def select(self,event=None):
        sel=self.list.curselection()
        if sel:
            name=self.list.get(sel[0]); self.load(self.custom.get(name,PRESETS.get(name,{})))
    def persist(self):
        try:
            tmp=FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.custom,indent=2),encoding="utf8"); tmp.replace(FILE)
        except OSError as e: messagebox.showerror("Preset save failed",str(e))
    def save(self):
        name=simpledialog.askstring("Save voice","NPC or preset name:",parent=self.root)
        if not name or not name.strip(): return
        name=name.strip()
        if name in PRESETS: messagebox.showinfo("Built-in preset","Choose a different name."); return
        if name in self.custom and not messagebox.askyesno("Overwrite?",name): return
        self.custom[name]=self.audio.params.copy(); self.persist(); self.populate()
        idx=self.list.get(0,"end").index(name); self.list.selection_set(idx); self.list.see(idx)
    def delete(self):
        sel=self.list.curselection()
        if not sel:return
        name=self.list.get(sel[0])
        if name in self.custom and messagebox.askyesno("Delete preset?",name):
            del self.custom[name]; self.persist(); self.populate()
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
                    self.bypass.set(False);self.load(library[name]);result={"message":"Activated "+name}
                elif path=="/apply":
                    self.bypass.set(False);self.load(p);result={"message":"Applied current sliders"}
                elif path=="/upload":
                    name=str(p.get("name","")).strip();params=p.get("params")
                    if not name or len(name)>80 or not isinstance(params,dict):raise ValueError("Invalid preset")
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
