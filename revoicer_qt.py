"""Qt preset browser, using the existing Revoicer DSP and LAN controller."""
import json, sys, threading, queue, hashlib, shutil, time
from pathlib import Path
import numpy as np
import sounddevice as sd
from PySide6.QtCore import Qt, QTimer, QSize, Signal, QObject
from PySide6.QtGui import QPixmap, QPainter, QColor, QLinearGradient, QFont, QIcon, QImageReader, QShortcut, QKeySequence
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QLabel,QPushButton,QToolButton,
 QHBoxLayout,QVBoxLayout,QGridLayout,QFormLayout,QTreeWidget,QTreeWidgetItem,QListWidget,QListWidgetItem,
 QLineEdit,QComboBox,QProgressBar,QSplitter,QDialog,QDialogButtonBox,QFileDialog,QInputDialog,
 QMessageBox,QScrollArea,QDoubleSpinBox,QSlider,QTextEdit,QCheckBox,QAbstractItemView,QSizePolicy)
from audio_engine import Audio
from voice import RATE,BLOCK,DEFAULT,CONTROLS,ADAPTIVE_CONTROLS,PRESETS,Voice,sanitize
from adaptive import profile_file
from remote import Remote
from seed_runtime import SeedRuntime, extract_reference
from version import __version__

DATA=Path.home()/"Revoicer"
STYLE="""
QWidget {background:#101721;color:#e8edf5;font-family:'Segoe UI';font-size:14px;}
QFrame#panel {background:#171f2d;border:1px solid #2b394b;border-radius:13px;}
QLabel {background:transparent;}
QLabel#heading {font-size:23px;font-weight:700;}
QLabel#brand {font-size:29px;font-weight:750;color:#eaf7fa;}
QLabel#muted {color:#a1afc2;}
QPushButton,QToolButton {background:#253345;border:1px solid #405168;border-radius:9px;padding:9px 13px;}
QPushButton:hover,QToolButton:hover {background:#33495e;border-color:#64c7ce;}
QPushButton:disabled {color:#657488;background:#1c2633;}
QPushButton#primary {background:#087b84;border-color:#23c5c9;color:white;font-weight:700;}
QPushButton#primary:hover {background:#0b949c;}
QPushButton#violet {background:#443267;border-color:#7056a4;}
QLineEdit,QTextEdit,QComboBox,QDoubleSpinBox {background:#101a28;border:1px solid #384960;border-radius:8px;padding:8px;selection-background-color:#087b84;}
QTreeWidget,QListWidget {background:#171f2d;border:0;outline:0;}
QTreeWidget::item {padding:8px;border-radius:5px;}
QTreeWidget::item:selected {background:#19434d;color:#e9ffff;}
QListWidget::item {background:#202c3c;border:1px solid #37485b;border-radius:12px;padding:8px;}
QListWidget::item:hover {border-color:#5fabb6;}
QListWidget::item:selected {background:#244451;border:2px solid #33cbd1;color:white;}
QScrollBar:vertical {width:11px;background:#15202e;}
QScrollBar::handle:vertical {background:#526278;border-radius:5px;min-height:30px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QProgressBar {background:#263447;border:0;border-radius:4px;max-height:8px;}
QProgressBar::chunk {background:#2dc5b9;border-radius:4px;}
QSlider::groove:horizontal {height:6px;background:#344258;border-radius:3px;}
QSlider::handle:horizontal {background:#32c4c5;width:16px;margin:-5px 0;border-radius:8px;}
QSplitter::handle {background:#101721;width:7px;}
QDialog {background:#151f2c;}
"""
def label(s="",kind=None):
    w=QLabel(s)
    if kind:w.setObjectName(kind)
    return w
def button(s,fn,kind=None):
    w=QPushButton(s)
    if kind:w.setObjectName(kind)
    w.clicked.connect(fn)
    return w
def panel():
    w=QFrame();w.setObjectName("panel");l=QVBoxLayout(w);l.setContentsMargins(15,15,15,15);l.setSpacing(10);return w,l
def valid(key):
    if not key or len(key)>240:raise ValueError("Invalid path")
    for p in key.split("/"):
        if not p.strip() or p in (".","..") or p[-1] in " ." or any(c in p for c in '<>:"\\|?*') or any(ord(c)<32 for c in p) or p.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*[f"COM{i}" for i in range(1,10)],*[f"LPT{i}" for i in range(1,10)]}:raise ValueError("Invalid folder or preset name")
    return key
class Library:
    def __init__(self,root=DATA):
        self.root=root;self.dir=root/"library";self.dir.mkdir(parents=True,exist_ok=True)
        self.images=root/"portraits";self.images.mkdir(exist_ok=True)
        self.meta_path=root/"appearance.json";self.meta={}
        try:
            data=json.loads(self.meta_path.read_text(encoding="utf8"))
            if isinstance(data,dict):self.meta=data
        except (OSError,ValueError):pass
        self.custom={};self.folders=set();self.reload()
        legacy=root/"presets.json"
        if legacy.exists():
            try:
                old=json.loads(legacy.read_text(encoding="utf8"))
                for k,v in old.items():
                    if k not in self.custom and k not in PRESETS and isinstance(v,dict):self.save(k,v)
                legacy.rename(root/"presets-v04-backup.json")
            except (OSError,ValueError,AttributeError):pass
    def reload(self):
        self.custom={};self.folders=set()
        for p in self.dir.rglob("*"):
            if p.is_dir():self.folders.add(p.relative_to(self.dir).as_posix())
            elif p.suffix.lower()==".json":
                try:
                    k=p.relative_to(self.dir).as_posix()[:-5];self.custom[k]=sanitize(json.loads(p.read_text(encoding="utf8")))
                except (OSError,ValueError,AttributeError):pass
    def all(self):return {**PRESETS,**self.custom}
    def info(self,k):
        v=self.meta.get(k,{})
        return v if isinstance(v,dict) else {}
    def write_meta(self):
        p=self.meta_path.with_suffix(".tmp");p.write_text(json.dumps(self.meta,indent=2),encoding="utf8");p.replace(self.meta_path)
    def save(self,k,params,meta=None):
        valid(k)
        if k in PRESETS:raise ValueError("Choose a custom name")
        path=self.dir/(k+".json");path.parent.mkdir(parents=True,exist_ok=True)
        v=sanitize(params);tmp=path.with_suffix(".tmp");tmp.write_text(json.dumps(v,indent=2),encoding="utf8");tmp.replace(path)
        if meta is not None:self.meta[k]=meta;self.write_meta()
        self.reload()
    def portrait(self,path):
        reader=QImageReader(path);reader.setAutoTransform(True)
        size=reader.size()
        if size.isValid() and max(size.width(),size.height())>900:
            size.scale(900,900,Qt.AspectRatioMode.KeepAspectRatio);reader.setScaledSize(size)
        img=reader.read()
        if img.isNull():raise ValueError("Cannot read image")
        key=hashlib.sha256(Path(path).read_bytes()).hexdigest()[:24]+".png"
        if not img.save(str(self.images/key),"PNG"):raise OSError("Cannot save portrait")
        return key
    def move(self,k,new):
        valid(new)
        if k not in self.custom or new in self.all():raise ValueError("Choose an unused custom path")
        dst=self.dir/(new+".json");dst.parent.mkdir(parents=True,exist_ok=True)
        (self.dir/(k+".json")).replace(dst)
        if k in self.meta:self.meta[new]=self.meta.pop(k);self.write_meta()
        self.reload()
    def delete(self,k):
        if k not in self.custom:raise ValueError("Built-in voices cannot be deleted")
        (self.dir/(k+".json")).unlink();self.meta.pop(k,None);self.write_meta();self.reload()

# Scalable, generated-in-code category artwork; custom portraits replace it.
ART={"Natural":("#155b6b","#29394c","wave"),"Goblin":("#456b38","#172c32","goblin"),
"Dwarven Smith":("#875a36","#322b36","hammer"),"Ancient Dragon":("#ab4533","#3c263b","dragon"),
"Lich":("#633f95","#292539","skull"),"Warforged":("#8a724c","#243b4b","robot"),
"Ghost":("#237e92","#24344c","ghost"),"Demon":("#983d48","#35253e","horns"),
"Sending Stone":("#6854a2","#263553","gem")}
def art(k,lib,w=440,h=260):
    info=lib.info(k);file=info.get("image","")
    if isinstance(file,str) and file and Path(file).name==file:
        img=QPixmap(str(lib.images/file))
        if not img.isNull():
            img=img.scaled(w,h,Qt.AspectRatioMode.KeepAspectRatioByExpanding,Qt.TransformationMode.SmoothTransformation)
            return img.copy((img.width()-w)//2,(img.height()-h)//2,w,h)
    a,b,kind=ART.get(k,("#315a70","#30334d","wave"))
    pm=QPixmap(w,h);pm.fill(QColor(b));p=QPainter(pm);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    grad=QLinearGradient(0,0,w,h);grad.setColorAt(0,QColor(a));grad.setColorAt(1,QColor(b));p.fillRect(0,0,w,h,grad)
    p.translate(w/2,h/2);p.scale(h/160,h/160)
    from PySide6.QtGui import QPen,QPolygonF,QPainterPath
    from PySide6.QtCore import QPointF,QRectF
    ink=QColor("#e1f0ec");p.setPen(QPen(ink,3));p.setBrush(QColor(255,255,255,20));p.drawEllipse(QRectF(-62,-62,124,124))
    def poly(points,fill=ink):
        p.setBrush(fill);p.setPen(Qt.PenStyle.NoPen);p.drawPolygon(QPolygonF([QPointF(x,y) for x,y in points]))
    def ellipse(x,y,w,h,fill=ink):
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(fill);p.drawEllipse(QRectF(x,y,w,h))
    dark=QColor(b)
    if kind in ("goblin","skull","robot","horns"):
        if kind=="goblin":
            poly([(-28,-14),(-68,-38),(-46,12),(-24,20)]);poly([(28,-14),(68,-38),(46,12),(24,20)])
        if kind=="horns":
            poly([(-30,-22),(-49,-57),(-8,-32)]);poly([(30,-22),(49,-57),(8,-32)])
        if kind=="robot":
            poly([(-38,-32),(38,-32),(43,30),(27,44),(-27,44),(-43,30)])
        else:ellipse(-38,-42,76,78)
        ellipse(-24,-13,16,12,dark);ellipse(8,-13,16,12,dark)
        if kind=="skull":poly([(-7,4),(7,4),(0,17)],dark);poly([(-24,27),(24,27),(21,45),(-21,45)])
        else:poly([(-19,22),(19,22),(12,28),(-12,28)],dark)
    elif kind=="dragon":
        poly([(-52,36),(-26,-6),(-39,-47),(-5,-21),(29,-49),(23,-12),(57,-2),(35,15),(11,14),(-5,44)])
        poly([(24,-6),(33,-4),(24,1)],dark)
    elif kind=="ghost":
        ellipse(-34,-43,68,72);poly([(-34,-9),(-36,46),(-13,31),(4,45),(20,28),(36,42),(34,-8)])
        ellipse(-19,-15,11,20,dark);ellipse(8,-15,11,20,dark)
    elif kind=="hammer":
        poly([(-13,-8),(1,2),(-28,47),(-41,36)]);poly([(-35,-37),(-12,-54),(40,-9),(16,11)])
    elif kind=="gem":
        poly([(-35,-16),(0,-49),(36,-16),(27,30),(0,48),(-27,30)])
        poly([(-35,-16),(0,-49),(0,48),(-27,30)],QColor("#a9b7eb"))
    else:
        p.setPen(QPen(ink,7,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        for i,height in enumerate([14,30,53,78,53,30,14]):p.drawLine(int((i-3)*13),-height//2,int((i-3)*13),height//2)
    p.end();return pm

class Bridge(QObject):
    done=Signal(object,str)
class Editor(QDialog):
    def __init__(self,main,key=None):
        super().__init__(main);self.main=main;self.key=key;self.setWindowTitle("Voice Workshop")
        self.data=sanitize(main.lib.all().get(key,{}));self.meta=main.lib.info(key).copy();self.sample=None;self.busy=False;self.converted=None;self.preview_audio=Audio();self.conversion_dialog=None
        self.bridge=Bridge(self);self.bridge.done.connect(self.completed)
        outer=QVBoxLayout(self);outer.setContentsMargins(10,10,10,10);outer.setSpacing(6)
        self.scroll=QScrollArea();self.scroll.setWidgetResizable(True);self.scroll.setMinimumSize(0,0);self.scroll.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored);outer.addWidget(self.scroll,1)
        inner=QWidget();self.scroll.setWidget(inner);root=QVBoxLayout(inner);root.addWidget(label("Preset Workshop","heading"))
        form=QFormLayout();form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);root.addLayout(form)
        self.name=QLineEdit((key.rsplit("/",1)[-1]+(" copy" if key in PRESETS else "")) if key else "")
        self.folder=QLineEdit(key.rpartition("/")[0] if key else main.folder);self.tags=QLineEdit(", ".join(self.meta.get("tags",[])));self.desc=QTextEdit(self.meta.get("description",""));self.desc.setMaximumHeight(75)
        form.addRow("Preset name",self.name);form.addRow("Folder path",self.folder);form.addRow("Tags (comma separated)",self.tags);form.addRow("Description",self.desc)
        self.engine=QComboBox();self.engine.addItems(["Manual / Adaptive DSP","Seed-VC Tiny (local AI)"]);self.engine.setCurrentIndex(1 if self.meta.get("engine")=="seed" else 0);form.addRow("Processing engine",self.engine)
        self.steps=QComboBox();self.steps.addItems([str(i) for i in range(4,11)]);self.steps.setCurrentText(str(self.meta.get("seed_steps",4)));form.addRow("AI diffusion steps",self.steps)
        self.ref_status=label("AI reference: "+str(self.meta.get("seed_reference","None")),"muted");self.ref_status.setWordWrap(True);root.addWidget(self.ref_status)
        refrow=QVBoxLayout();root.addLayout(refrow);refrow.addWidget(button("Choose AI reference",self.seed_reference,"violet"));refrow.addWidget(button("Convert / benchmark AI",self.seed_test,"primary"));refrow.addWidget(button("Play AI result",self.seed_play))
        row=QVBoxLayout();root.addLayout(row)
        self.picture=QLabel();self.picture.setPixmap(art(key or "",main.lib,144,86));row.addWidget(self.picture)
        row.addWidget(button("Choose portrait",self.choose_image));row.addWidget(button("Import reference audio",self.analyze,"violet"));row.addStretch()
        audition=QVBoxLayout();root.addLayout(audition)
        audition.addWidget(button("Record 5s",self.record));audition.addWidget(button("Play original",lambda:self.play(False)));audition.addWidget(button("Play processed",lambda:self.play(True)))
        self.status=label("Private editing — save and activate to go live.","muted");self.status.setWordWrap(True);self.status.setMaximumHeight(52);self.status.setToolTip(self.status.text());outer.addWidget(self.status)
        self.effects_search=QLineEdit();self.effects_search.setPlaceholderText("Search effects: radio, pitch, cave, distortion…");root.addWidget(label("Effects","heading"));root.addWidget(self.effects_search)
        rows=QGridLayout();root.addLayout(rows);rows.setColumnStretch(1,1);self.spins={};self.effect_rows=[]
        for i,(k,title,lo,hi,step) in enumerate(CONTROLS+ADAPTIVE_CONTROLS):
            spin=QDoubleSpinBox();spin.setRange(lo,hi);spin.setSingleStep(step);spin.setDecimals(1 if step<1 else 0);spin.setValue(self.data[k]);self.spins[k]=spin
            slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(0,round((hi-lo)/step));slider.setValue(round((spin.value()-lo)/step))
            slider.valueChanged.connect(lambda x,s=spin,l=lo,d=step:s.setValue(l+x*d))
            spin.valueChanged.connect(lambda x,s=slider,l=lo,d=step:s.setValue(round((x-l)/d)))
            name_label=label(title);rows.addWidget(name_label,i,0);rows.addWidget(slider,i,1);rows.addWidget(spin,i,2)
            self.effect_rows.append((k,title,name_label,slider,spin));spin.valueChanged.connect(self.preview_changed)
        self.effects_search.textChanged.connect(self.filter_effects)
        self.listen_btn=button("Live listen (headphones)",self.toggle_preview,"violet");outer.addWidget(self.listen_btn)
        actions=QHBoxLayout();outer.addLayout(actions);actions.addStretch();actions.addWidget(button("Cancel",self.reject));self.save_button=button("Save preset",self.save,"primary");actions.addWidget(self.save_button)
        self.save_shortcut=QShortcut(QKeySequence("Ctrl+S"),self);self.save_shortcut.activated.connect(self.save)
        screen=main.screen() or QApplication.primaryScreen();available=screen.availableGeometry()
        self.setMinimumSize(0,0);self.resize(min(800,max(260,available.width()-40)),min(780,max(180,available.height()-70)))
        self.move(available.center()-self.rect().center())
    def filter_effects(self,text):
        words=text.casefold().split()
        aliases={"telephone":"radio walkie talkie communication","lowpass":"muffle underwater distant","highpass":"thin filter","crusher":"distortion digital pixel retro","downsample":"distortion digital retro","fuzz":"distortion demon","hardclip":"distortion","whisper":"breath ghost","cave":"reverb echo cavern","metal":"robot metallic","octave_down":"deep bass monster harmony","octave_up":"high harmony","sibilance":"deesser sibilance","phaser":"modulation comb"}
        for k,title,*widgets in self.effect_rows:
            hay=(k+" "+title+" "+aliases.get(k,"")).casefold()
            for w in widgets:w.setVisible(all(word in hay for word in words))
    def preview_changed(self,*_):
        if self.preview_audio.streams:
            p=self.params()
            if self.engine.currentIndex()==1:p["adaptive"]=0
            self.preview_audio.params=p
    def toggle_preview(self):
        if self.preview_audio.streams:self.stop_preview();return
        if self.busy:self.status.setText("Finish the current preview or analysis first.");return
        if self.main.audio.streams:self.status.setText("Stop Discord audio before private live listening.");return
        if self.main.seed.live and self.main.seed.live.poll() is None:self.status.setText("Close Seed-VC live first.");return
        src=self.main.src.currentData();dev=self.main.mon.currentData()
        if src is None or dev is None or dev==self.main.dst.currentData():self.status.setText("Select microphone and separate headphones in Audio settings.");return
        try:
            name=sd.query_devices(dev)["name"].casefold()
            if "cable" in name or "virtual" in name or "voicemod" in name:raise ValueError("Choose physical headphones, not a virtual cable.")
            self.preview_audio.params=self.params()
            if self.engine.currentIndex()==1:self.preview_audio.params["adaptive"]=0
            self.preview_audio.start(src,dev,None);self.listen_btn.setText("Stop live listen")
            self.status.setText("Private live DSP preview. AI conversion requires the recorded test. Use headphones at low volume.")
        except Exception as e:self.status.setText(str(e))
    def stop_preview(self):
        self.preview_audio.stop();self.listen_btn.setText("Live listen (headphones)")
    def done(self,result):
        if self.conversion_dialog and not self.conversion_dialog.finished:
            self.conversion_dialog.show();self.conversion_dialog.raise_();return
        self.stop_preview();super().done(result)
    def params(self):return sanitize({k:s.value() for k,s in self.spins.items()})
    def choose_image(self):
        path,_=QFileDialog.getOpenFileName(self,"Choose portrait","","Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            try:
                self.meta["image"]=self.main.lib.portrait(path)
                pm=QPixmap(str(self.main.lib.images/self.meta["image"]));self.picture.setPixmap(pm.scaled(144,86,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
            except Exception as e:self.status.setText(str(e))
    def work(self,fn,msg):
        if self.busy:return
        self.stop_preview()
        self.busy=True;self.status.setText(msg)
        def run():
            try:result=fn();err=""
            except Exception as e:result=None;err=str(e)
            try:self.bridge.done.emit(result,err)
            except RuntimeError:pass
        threading.Thread(target=run,daemon=True).start()
    def completed(self,result,error):
        self.busy=False
        if self.conversion_dialog and not self.conversion_dialog.finished:self.conversion_dialog.finish(result,error)
        if error:self.status.setText(error);self.status.setToolTip(error);return
        if isinstance(result,dict):
            for k,v in result.items():
                if k in self.spins:self.spins[k].setValue(v)
            self.status.setText("Reference profile ready. Audition or save.")
        elif isinstance(result,tuple) and len(result)==2:
            self.converted,stats=result
            self.status.setText(f"AI conversion complete. RTF: {stats.get('rtf','unknown')} | GPU allocated: {stats.get('peak_mib','?')} MiB, reserved: {stats.get('reserved_mib','?')} / {stats.get('total_mib','?')} MiB. RTF < 1 is faster than audio duration; streaming still needs testing.")
            self.status.setToolTip(self.status.text());self.main.last_seed_stats=stats
        elif isinstance(result,Path):
            self.meta["seed_reference"]=result.name;self.engine.setCurrentIndex(1);self.ref_status.setText("AI reference: "+result.name);self.status.setText("Reference clip extracted. Listen/test with recorded speech.")
        elif isinstance(result,np.ndarray):self.sample=result;self.converted=None;self.status.setText("Voice sample recorded.")
        else:self.status.setText("Preview complete.")
    def seed_reference(self):
        path,_=QFileDialog.getOpenFileName(self,"Choose clean single-speaker reference","","Audio (*.wav *.flac *.ogg *.mp3);;All files (*)")
        if not path:return
        folder=self.main.lib.root/"references";folder.mkdir(exist_ok=True)
        f=Path(path);key=hashlib.sha256((str(f.resolve())+str(f.stat().st_mtime_ns)+str(f.stat().st_size)).encode()).hexdigest()[:20]+".wav"
        self.converted=None
        self.work(lambda:extract_reference(path,folder/key),"Selecting a three-second reference clip…")
    def seed_path(self):
        name=self.meta.get("seed_reference","")
        if not name or Path(name).name!=name:raise ValueError("Choose an AI reference first.")
        p=self.main.lib.root/"references"/name
        if not p.is_file():raise ValueError("Reference file missing.")
        return p
    def seed_test(self):
        if self.busy:return
        if self.main.seed.live and self.main.seed.live.poll() is None:self.status.setText("Stop Seed-VC live in the main window first.");return
        if self.sample is None:self.status.setText("Record a voice sample first.");return
        if self.main.audio.streams:self.status.setText("Stop live audio before benchmarking.");return
        if self.main.seed_busy:self.status.setText("Seed-VC setup is running.");return
        try:ref=self.seed_path()
        except ValueError as e:self.status.setText(str(e));return
        if not self.main.seed.ready():self.status.setText("Use Seed-VC setup in the main window first.");return
        sample=self.sample.copy();steps=int(self.steps.currentText())
        self.converted=None;self.main.seed.convert_cancel.clear()
        self.main.seed.convert_log.write_text("REVOICER_STAGE=Preparing conversion\n",encoding="utf8")
        self.conversion_dialog=ConversionProgress(self,self.main.seed);self.conversion_dialog.show()
        self.work(lambda:self.main.seed.convert(sample,ref,steps),"AI conversion running. See conversion window.")
    def seed_play(self):
        if self.converted is None:self.status.setText("Convert a sample first.");return
        dev=self.main.mon.currentData()
        if dev is None or dev==self.main.dst.currentData():self.status.setText("Choose a separate headphone monitor in Audio settings.");return
        x=self.converted.copy();params=self.params();params["adaptive"]=0
        def task():
            engine=Voice();y=np.concatenate([engine.process(x[i:i+BLOCK],params) for i in range(0,len(x),BLOCK)])
            with sd.OutputStream(device=dev,samplerate=RATE,channels=1,dtype="float32") as s:s.write(y.reshape(-1,1))
        self.work(task,"Playing AI result with manual post-effects…")
    def analyze(self):
        files,_=QFileDialog.getOpenFileNames(self,"Reference speech","","Audio (*.wav *.flac *.ogg *.mp3);;All files (*)")
        if files:
            def task():
                profiles=[profile_file(f) for f in files];return {k:float(np.median([p[k] for p in profiles])) for k in profiles[0]}
            self.work(task,"Analyzing reference audio…")
    def record(self):
        if self.main.audio.streams:self.status.setText("Stop live audio before recording privately.");return
        src=self.main.src.currentData()
        if src is None:self.status.setText("Select microphone in Audio settings.");return
        def task():
            with sd.InputStream(device=src,samplerate=RATE,channels=1,dtype="float32") as s:
                x,_=s.read(RATE*5);return x[:,0].copy()
        self.work(task,"Recording five seconds…")
    def play(self,processed):
        if self.sample is None:self.status.setText("Record a sample first.");return
        dev=self.main.mon.currentData()
        if dev is None or dev==self.main.dst.currentData():self.status.setText("Select a separate headphone monitor in Audio settings.");return
        sample=self.sample;params=self.params()
        def task():
            x=sample
            if processed:
                engine=Voice();x=np.concatenate([engine.process(x[i:i+BLOCK],params) for i in range(0,len(x),BLOCK)])
            with sd.OutputStream(device=dev,samplerate=RATE,channels=1,dtype="float32") as s:s.write(x.reshape(-1,1))
        self.work(task,"Playing preview…")
    def save(self):
        if self.busy:self.status.setText("Finish current preview or analysis before saving.");return
        try:
            name=self.name.text().strip();folder=self.folder.text().strip();dest=valid((folder+"/" if folder else "")+name)
            if not name or "/" in name:raise ValueError("Enter a preset name, not a path.")
            if dest in self.main.lib.all() and dest!=self.key:
                if QMessageBox.question(self,"Replace preset?",dest)!=QMessageBox.StandardButton.Yes:return
            self.meta.update(tags=[t.strip() for t in self.tags.text().split(",") if t.strip()],description=self.desc.toPlainText(),engine="seed" if self.engine.currentIndex()==1 else "dsp",seed_steps=int(self.steps.currentText()))
            if self.engine.currentIndex()==1:self.seed_path()
            self.main.lib.save(dest,self.params(),self.meta);self.main.folder=folder;self.main.selected=dest;self.accept()
        except Exception as e:self.status.setText(str(e));self.status.setToolTip(str(e))

class ConversionProgress(QDialog):
    def __init__(self,editor,runtime):
        super().__init__(editor);self.runtime=runtime;self.editor=editor;self.finished=False;self.started=time.monotonic();self.last_log="";self.setWindowTitle("AI voice conversion");self.setWindowModality(Qt.WindowModality.WindowModal)
        layout=QVBoxLayout(self);layout.addWidget(label("Converting voice sample","heading"))
        self.stage=label("Starting AI worker…");self.stage.setWordWrap(True);layout.addWidget(self.stage)
        self.bar=QProgressBar();self.bar.setRange(0,0);layout.addWidget(self.bar)
        self.elapsed=label("Elapsed: 0s","muted");self.elapsed.setWordWrap(True);layout.addWidget(self.elapsed)
        self.note=label("First use may download model weights. Percentage is shown only when reported by the AI.","muted");self.note.setWordWrap(True);layout.addWidget(self.note)
        self.output=QTextEdit();self.output.setReadOnly(True);self.output.document().setMaximumBlockCount(200);self.output.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored);layout.addWidget(self.output,1)
        row=QHBoxLayout();layout.addLayout(row);self.cancel_btn=button("Cancel conversion",self.cancel);row.addWidget(self.cancel_btn);row.addStretch()
        self.play_btn=button("Play AI result",self.play,"primary");self.play_btn.setEnabled(False);row.addWidget(self.play_btn)
        self.timer=QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(500)
        g=(editor.screen() or QApplication.primaryScreen()).availableGeometry();self.resize(min(680,max(280,g.width()-40)),min(480,max(200,g.height()-70)));self.refresh()
    def refresh(self):
        self.elapsed.setText(f"Elapsed: {int(time.monotonic()-self.started)}s")
        try:
            with self.runtime.convert_log.open("rb") as f:
                f.seek(0,2);f.seek(max(0,f.tell()-24000));txt=f.read().decode("utf8",errors="replace").replace("\r","\n")
            if txt!=self.last_log:
                self.last_log=txt;self.output.setPlainText(txt);self.output.verticalScrollBar().setValue(self.output.verticalScrollBar().maximum())
            if not self.finished and not self.runtime.convert_cancel.is_set():
                stages=[line.split("=",1)[1] for line in txt.splitlines() if line.startswith("REVOICER_STAGE=")]
                if stages:self.stage.setText(stages[-1])
                last=[line.strip() for line in txt.splitlines() if line.strip()]
                self.note.setText(last[-1][:220] if last else "Waiting for worker output.")
        except OSError:pass
        if self.runtime.convert_cancel.is_set() and not self.finished:self.stage.setText("Cancelling…")
    def cancel(self):
        if self.finished:self.close();return
        self.runtime.cancel_conversion();self.cancel_btn.setEnabled(False);self.stage.setText("Cancelling…")
    def finish(self,result,error):
        self.finished=True;self.refresh();self.timer.stop();self.bar.setRange(0,1);self.bar.setValue(0 if error else 1);self.cancel_btn.setEnabled(True);self.cancel_btn.setText("Close")
        if error:
            self.stage.setText("Conversion cancelled" if self.runtime.convert_cancel.is_set() else "Conversion failed");self.note.setText(error[-600:]);self.note.setToolTip(error)
        else:
            self.stage.setText("Conversion complete — ready to listen");self.note.setText("Click Play AI result to hear the converted sample.");self.play_btn.setEnabled(True)
    def play(self):
        self.close();self.editor.seed_play()
    def reject(self):
        if not self.finished:self.cancel();return
        super().reject()
    def closeEvent(self,event):
        if not self.finished:self.cancel();event.ignore()
        else:event.accept()

class SetupProgress(QDialog):
    def __init__(self,main,runtime):
        super().__init__(main);self.main=main;self.runtime=runtime;self.finished=False;self.setWindowTitle("Seed-VC setup");self.setModal(False)
        l=QVBoxLayout(self);l.addWidget(label("Installing local AI","heading"));self.stage=label("Preparing setup");self.stage.setWordWrap(True);l.addWidget(self.stage)
        self.bar=QProgressBar();self.bar.setRange(0,6);self.bar.setFormat("%v / %m stages");self.bar.setStyleSheet("QProgressBar {max-height:24px;min-height:22px;text-align:center;}");l.addWidget(self.bar)
        self.activity=QProgressBar();self.activity.setRange(0,0);self.activity.setStyleSheet("QProgressBar {max-height:6px;}");l.addWidget(self.activity)
        self.note=label("Stage count, not total download percentage. PyTorch may take a while.","muted");self.note.setWordWrap(True);l.addWidget(self.note)
        self.output=QTextEdit();self.output.setReadOnly(True);self.output.document().setMaximumBlockCount(180);self.output.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Ignored);l.addWidget(self.output,1)
        row=QHBoxLayout();l.addLayout(row);self.cancel_btn=button("Cancel setup",self.cancel);row.addWidget(self.cancel_btn);row.addStretch();row.addWidget(button("Hide",self.hide))
        self.timer=QTimer(self);self.timer.timeout.connect(self.refresh);self.timer.start(750)
        self.last_log=None;screen=main.screen() or QApplication.primaryScreen();g=screen.availableGeometry();self.resize(min(700,max(260,g.width()-40)),min(500,max(180,g.height()-70)))
        self.refresh()
    def refresh(self):
        r=self.runtime
        if not self.finished:
            self.bar.setValue(max(0,r.stage-1));self.stage.setText("Cancelling setup…" if r.cancel_event.is_set() else f"Stage {r.stage} of 6: {r.stage_text}")
            if r.download_fraction is not None:self.activity.setRange(0,100);self.activity.setValue(round(r.download_fraction*100))
            else:self.activity.setRange(0,0)
            if r.transfer:
                current,total,speed,last=r.transfer;age=int(time.monotonic()-last)
                self.note.setText(f"{current/1e6:.1f} / {total/1e6:.1f} MB | {speed/1e6:.2f} MB/s | last update {age}s ago" if total else f"{current/1e6:.1f} MB received | last update {age}s ago")
            else:self.note.setText("Stage progress. Waiting for package output or installation.")
        try:
            with r.log.open("rb") as f:
                f.seek(0,2);f.seek(max(0,f.tell()-18000));txt=f.read().decode("utf8",errors="replace")
            if txt!=self.last_log:
                self.last_log=txt;self.output.setPlainText(txt.replace("\r","\n"));self.output.verticalScrollBar().setValue(self.output.verticalScrollBar().maximum())
        except OSError:pass
    def cancelling(self):
        self.cancel_btn.setEnabled(False);self.stage.setText("Cancelling setup…")
    def cancel(self):
        if self.finished:self.close();return
        self.runtime.cancel();self.cancelling()
    def finish(self,result,error):
        self.finished=True;self.refresh();self.timer.stop();self.activity.hide();self.cancel_btn.setEnabled(True);self.cancel_btn.setText("Close")
        if error:self.stage.setText("Setup cancelled." if self.runtime.cancel_event.is_set() else "Setup failed.");self.note.setText(error)
        else:self.bar.setValue(6);self.stage.setText("Setup complete");self.note.setText(str(result))
        self.show()
    def closeEvent(self,event):
        if not self.finished:self.hide();event.ignore()
        else:event.accept()

class Main(QMainWindow):
    def __init__(self,lib=None,smoke=False):
        super().__init__();self.lib=lib or Library();self.audio=Audio();self.remote=None;self.folder="";self.selected="Natural";self.active="Natural";self.smoke=smoke
        self.seed_config=self.lib.root/"seed_settings.json";self.seed_busy=False;self.seed_dialog=None;self.seed_close_requested=False;self.last_seed_stats={};self.seed_bridge=Bridge(self);self.seed_bridge.done.connect(self.seed_setup_finished)
        default=Path("D:/RevoicerAI") if Path("D:/").exists() else self.lib.root/"AI"
        try:default=Path(json.loads(self.seed_config.read_text(encoding="utf8"))["path"])
        except (OSError,ValueError,KeyError,TypeError):pass
        self.seed=SeedRuntime(default)
        self.setWindowTitle(f"Revoicer v{__version__}  |  NPC Voice Library");self.resize(1440,900);self.setMinimumSize(900,600)
        root=QWidget();self.setCentralWidget(root);outer=QVBoxLayout(root);outer.setContentsMargins(15,12,15,12);outer.setSpacing(12)
        header=QHBoxLayout();outer.addLayout(header);header.addWidget(label("REVOICER","brand"));header.addWidget(label(f"v{__version__}  /  NPC Voice Library","muted"));header.addStretch()
        self.active_label=label("Active: Natural");header.addWidget(self.active_label);self.start=button("Start audio",self.toggle,"primary");header.addWidget(self.start);header.addWidget(button("Natural voice",self.bypass));header.addWidget(button("Audio settings",self.settings));header.addWidget(button("Phone remote",self.phone));header.addWidget(button("Seed-VC setup",self.seed_setup,"violet"))
        bar=QHBoxLayout();outer.addLayout(bar);self.search=QLineEdit();self.search.setPlaceholderText("Search voices, folders or tags…");self.search.textChanged.connect(self.grid);bar.addWidget(self.search,1)
        self.sort=QComboBox();self.sort.addItems(["Name","Favorites first"]);self.sort.currentIndexChanged.connect(self.grid);bar.addWidget(self.sort)
        bar.addWidget(button("New folder",self.new_folder));bar.addWidget(button("New preset",lambda:self.edit(None),"primary"))
        split=QSplitter(Qt.Orientation.Horizontal);outer.addWidget(split,1)
        left,l=panel();l.addWidget(label("Library","heading"));self.tree=QTreeWidget();self.tree.setHeaderHidden(True);self.tree.itemSelectionChanged.connect(self.folder_changed);l.addWidget(self.tree,1);l.addWidget(button("Delete empty folder",self.delete_folder));split.addWidget(left)
        middle,m=panel();self.title=label("Voice Library","heading");m.addWidget(self.title)
        self.cards=QListWidget();self.cards.setViewMode(QListWidget.ViewMode.IconMode);self.cards.setResizeMode(QListWidget.ResizeMode.Adjust);self.cards.setMovement(QListWidget.Movement.Static);self.cards.setWrapping(True);self.cards.setUniformItemSizes(True);self.cards.setIconSize(QSize(184,112));self.cards.setGridSize(QSize(208,166));self.cards.setWordWrap(True);self.cards.setSpacing(5);self.cards.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.cards.currentItemChanged.connect(self.card_selected);self.cards.itemDoubleClicked.connect(lambda item:self.activate_ui(item.data(Qt.ItemDataRole.UserRole)));m.addWidget(self.cards,1);split.addWidget(middle)
        right,r=panel();self.preview=QLabel();self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter);self.preview.setMinimumHeight(170);r.addWidget(self.preview)
        self.detail=label("Natural","heading");self.detail.setWordWrap(True);r.addWidget(self.detail);self.path=label("","muted");self.path.setWordWrap(True);r.addWidget(self.path)
        self.tags=label("","muted");self.tags.setWordWrap(True);r.addWidget(self.tags);self.description=label();self.description.setWordWrap(True);r.addWidget(self.description)
        r.addWidget(button("Activate voice",lambda:self.activate_ui(self.selected),"primary"));r.addWidget(button("Edit preset / duplicate",lambda:self.edit(self.selected)));r.addWidget(button("Adaptive match / preview",lambda:self.edit(self.selected),"violet"));r.addWidget(button("Open Seed-VC live",self.seed_live,"violet"));r.addWidget(button("Stop AI process",self.seed_stop));self.fav=button("Add to favorites",self.favorite);r.addWidget(self.fav)
        r.addWidget(button("Move / rename preset",self.move));r.addWidget(button("Delete preset",self.delete));r.addStretch();split.addWidget(right);split.setSizes([250,850,310]);split.setStretchFactor(1,1)
        foot=QHBoxLayout();outer.addLayout(foot);self.status=label("Stopped","muted");foot.addWidget(self.status,1)
        self.meters=[]
        for s in ["Input","Output"]:
            foot.addWidget(label(s,"muted"));p=QProgressBar();p.setRange(0,60);p.setTextVisible(False);p.setFixedWidth(125);foot.addWidget(p);self.meters.append(p)
        self.src=QComboBox(self);self.dst=QComboBox(self);self.mon=QComboBox(self)
        for w in (self.src,self.dst,self.mon):w.hide()
        if not smoke:self.devices()
        self.rebuild();self.timer=QTimer(self);self.timer.timeout.connect(self.tick);self.timer.start(100)
    def error(self,e):QMessageBox.warning(self,"Revoicer",str(e))
    def rebuild(self):
        self.tree.blockSignals(True);self.tree.clear();nodes={}
        root=QTreeWidgetItem(["Voice Library"]);root.setData(0,Qt.ItemDataRole.UserRole,"");self.tree.addTopLevelItem(root);nodes[""]=root
        folders=set(self.lib.folders)
        for k in self.lib.custom:
            parts=k.split("/")[:-1]
            folders.update("/".join(parts[:i]) for i in range(1,len(parts)+1))
        for k in sorted(folders,key=lambda x:(x.count("/"),x.lower())):
            parent=nodes.get(k.rpartition("/")[0],root);n=QTreeWidgetItem([k.rsplit("/",1)[-1]]);n.setData(0,Qt.ItemDataRole.UserRole,k);parent.addChild(n);nodes[k]=n
        root.setExpanded(True)
        if self.folder not in nodes:self.folder=""
        n=nodes[self.folder];self.tree.setCurrentItem(n)
        while n:n.setExpanded(True);n=n.parent()
        self.tree.blockSignals(False);self.grid()
    def folder_changed(self):
        item=self.tree.currentItem()
        if item:self.folder=item.data(0,Qt.ItemDataRole.UserRole);self.search.clear();self.grid()
    def grid(self,*_):
        q=self.search.text().strip().casefold();allp=self.lib.all();keys=[]
        for k in allp:
            info=self.lib.info(k);hay=" ".join([k,*info.get("tags",[])]).casefold()
            if (q and q in hay) or (not q and k.rpartition("/")[0]==self.folder):keys.append(k)
        keys.sort(key=lambda k:(not bool(self.lib.info(k).get("favorite")) if self.sort.currentIndex()==1 else False,k.casefold()))
        self.title.setText(("Search results" if q else self.folder or "Voice Library")+f"  /  {len(keys)} voices")
        self.cards.blockSignals(True);self.cards.clear();selection=None
        for k in keys:
            info=self.lib.info(k);name=k.rsplit("/",1)[-1]
            item=QListWidgetItem(QIcon(art(k,self.lib,368,224)),("★  " if info.get("favorite") else "")+name)
            item.setData(Qt.ItemDataRole.UserRole,k);item.setToolTip(k+" • "+", ".join(info.get("tags",[])));item.setSizeHint(QSize(198,156));self.cards.addItem(item)
            if k==self.selected:selection=item
        if selection is None and self.cards.count():selection=self.cards.item(0)
        if selection:self.cards.setCurrentItem(selection);self.selected=selection.data(Qt.ItemDataRole.UserRole)
        else:self.selected=None
        self.cards.blockSignals(False);self.details()
    def card_selected(self,item,old):
        self.selected=item.data(Qt.ItemDataRole.UserRole) if item else None;self.details()
    def details(self):
        k=self.selected
        if not k:self.preview.clear();self.detail.setText("Empty folder");self.path.setText("");self.tags.setText("");self.description.setText("Create a preset to get started.");return
        info=self.lib.info(k);self.preview.setPixmap(art(k,self.lib,260,170));self.detail.setText(k.rsplit("/",1)[-1]);self.path.setText(k.rpartition("/")[0] or ("Built-in voice" if k in PRESETS else "Voice Library"));self.tags.setText("  •  ".join(info.get("tags",[])));self.description.setText(info.get("description","") or ("Seed-VC local AI preset" if info.get("engine")=="seed" else "Adaptive voice profile" if self.lib.all()[k].get("adaptive",0)>0 else "Manual voice preset"));self.fav.setText("Remove from favorites" if info.get("favorite") else "Add to favorites")
    def seed_setup(self):
        if self.seed_busy:
            if self.seed_dialog:self.seed_dialog.show();self.seed_dialog.raise_();self.seed_dialog.activateWindow()
            return
        if self.seed.live and self.seed.live.poll() is None:self.error("Close the live AI window first.");return
        path=QFileDialog.getExistingDirectory(self,"Select AI installation folder (prefer D:)",str(self.seed.root.parent))
        if not path:return
        dest=Path(path)
        if dest.name.lower()!="revoicerai":dest=dest/"RevoicerAI"
        if QMessageBox.question(self,"Install local AI",f"Install Seed-VC Tiny and CUDA PyTorch into {dest}? Several GB of downloads, Python 3.10 x64 required. No audio is uploaded.")!=QMessageBox.StandardButton.Yes:return
        self.seed=SeedRuntime(dest);self.seed_config.write_text(json.dumps({"path":str(dest)}),encoding="utf8");self.seed_busy=True
        def run():
            try:self.seed_bridge.done.emit(self.seed.install(),"")
            except Exception as e:self.seed_bridge.done.emit(None,str(e))
        self.seed_dialog=SetupProgress(self,self.seed);self.seed_dialog.show()
        threading.Thread(target=run,daemon=True).start()
    def seed_setup_finished(self,result,error):
        self.seed_busy=False
        if self.seed_dialog:self.seed_dialog.finish(result,error)
        if self.seed_close_requested:QTimer.singleShot(0,self.close)
    def seed_stop(self):
        self.seed.stop_live();self.active_label.setText("Active: "+self.active.rsplit("/",1)[-1])
    def seed_live(self):
        k=self.selected
        if not k:return
        info=self.lib.info(k)
        if info.get("engine")!="seed":self.error("Edit this preset, select Seed-VC and choose a reference first.");return
        name=info.get("seed_reference","")
        if not name or Path(name).name!=name:self.error("Missing reference");return
        ref=self.lib.root/"references"/name
        if not ref.is_file():self.error("Missing reference");return
        if self.seed_busy:self.error("Setup in progress.");return
        if not self.seed.ready():self.error("Install Seed-VC first.");return
        if QMessageBox.question(self,"Experimental live AI","This launches the upstream Seed-VC live window. Confirm microphone and CABLE Input there before pressing Start. Manual post-effects and phone switching are not available in this mode. Stop Revoicer audio first?")!=QMessageBox.StandardButton.Yes:return
        try:
            self.audio.stop();self.start.setText("Start audio")
            src,dst=self.src.currentData(),self.dst.currentData()
            if src is None or dst is None:raise ValueError("Select microphone and CABLE Input in Audio settings first.")
            si,di=sd.query_devices(src),sd.query_devices(dst)
            if si["hostapi"]!=di["hostapi"]:raise ValueError("Select microphone and cable from the same Windows host API.")
            host=sd.query_hostapis(si["hostapi"])["name"]
            self.seed.launch_live(ref,info.get("seed_steps",4),.7,host,si["name"],di["name"])
            self.active_label.setText("AI launched: "+k.rsplit("/",1)[-1]+" (Stop AI process to exit)")
        except Exception as e:self.error(e)
    def activate(self,k):
        if k in self.lib.all() and self.lib.info(k).get("engine")=="seed":
            raise ValueError("Select this AI preset and use Open Seed-VC live.")
        if self.seed.live and self.seed.live.poll() is None:
            raise ValueError("Close the Seed-VC live window before switching presets.")
        if k in self.lib.all():self.active=k;self.audio.params=sanitize(self.lib.all()[k]);self.audio.bypass=False;self.active_label.setText("Active: "+k.rsplit("/",1)[-1])
    def activate_ui(self,k):
        try:self.activate(k)
        except ValueError as e:self.error(e)
    def bypass(self):
        if self.seed.live and self.seed.live.poll() is None:self.error("Stop or close the Seed-VC live window first.");return
        self.audio.bypass=not self.audio.bypass;self.active_label.setText("Active: "+("Natural (bypass)" if self.audio.bypass else self.active.rsplit("/",1)[-1]))
    def edit(self,k):
        editor=Editor(self,k)
        if editor.exec()==QDialog.DialogCode.Accepted:self.search.clear();self.rebuild()
    def favorite(self):
        if not self.selected:return
        k=self.selected;info=self.lib.info(k).copy();info["favorite"]=not info.get("favorite",False);self.lib.meta[k]=info
        try:self.lib.write_meta();self.grid()
        except OSError as e:self.error(e)
    def new_folder(self):
        n,ok=QInputDialog.getText(self,"New folder","Folder name")
        if ok:
            try:
                if "/" in n:raise ValueError("Use a single folder name")
                k=valid((self.folder+"/" if self.folder else "")+n.strip());(self.lib.dir/k).mkdir(parents=True,exist_ok=True);self.lib.reload();self.folder=k;self.rebuild()
            except Exception as e:self.error(e)
    def delete_folder(self):
        if not self.folder:return
        try:(self.lib.dir/self.folder).rmdir();self.folder=self.folder.rpartition("/")[0];self.lib.reload();self.rebuild()
        except OSError:self.error("Only empty folders can be deleted.")
    def move(self):
        k=self.selected
        if k not in self.lib.custom:return
        new,ok=QInputDialog.getText(self,"Move / rename","New path relative to Voice Library",text=k)
        if ok and new!=k:
            try:
                self.lib.move(k,new)
                if self.active==k:self.active=new;self.active_label.setText("Active: "+new.rsplit("/",1)[-1])
                self.selected=new;self.folder=new.rpartition("/")[0];self.rebuild()
            except Exception as e:self.error(e)
    def delete(self):
        k=self.selected
        if k not in self.lib.custom:return
        if QMessageBox.question(self,"Delete preset?",k)==QMessageBox.StandardButton.Yes:
            try:self.lib.delete(k);self.rebuild()
            except Exception as e:self.error(e)
    def devices(self):
        try:
            self.src.clear();self.dst.clear();self.mon.clear();self.mon.addItem("Off",None);apis=sd.query_hostapis()
            for i,d in enumerate(sd.query_devices()):
                name=f"{i}: {d['name']} [{apis[d['hostapi']]['name']}]"
                if d["max_input_channels"]:self.src.addItem(name,i)
                if d["max_output_channels"]:self.dst.addItem(name,i);self.mon.addItem(name,i)
            i=self.src.findData(sd.default.device[0]);self.src.setCurrentIndex(max(0,i))
            choices=[i for i in range(self.dst.count()) if "cable input" in self.dst.itemText(i).lower()]
            self.dst.setCurrentIndex(next((i for i in choices if "wasapi" in self.dst.itemText(i).lower()),choices[0] if choices else -1))
        except Exception as e:self.status.setText(str(e))
    def settings(self):
        if self.audio.streams:self.error("Stop live audio before changing routes.");return
        d=QDialog(self);d.setWindowTitle("Audio settings");d.resize(700,260);l=QFormLayout(d)
        l.addRow("Microphone",self.src);l.addRow("Discord output (CABLE Input)",self.dst);l.addRow("Headphone monitor",self.mon)
        for w in (self.src,self.dst,self.mon):w.show()
        l.addRow(label("Discord input device: CABLE Output. Keep Discord output on headphones.","muted"));l.addRow(button("Refresh devices",self.devices))
        l.addRow(button("Done",d.accept,"primary"));d.exec()
        for w in (self.src,self.dst,self.mon):w.setParent(self);w.hide()
    def toggle(self):
        if self.seed.live and self.seed.live.poll() is None:self.error("Close the Seed-VC live window first.");return
        if self.audio.streams:self.audio.stop();self.start.setText("Start audio");return
        try:
            src,dst,mon=self.src.currentData(),self.dst.currentData(),self.mon.currentData()
            if src is None or dst is None:raise ValueError("Select microphone and CABLE Input in Audio settings.")
            if mon==dst:raise ValueError("Monitor and Discord output must differ.")
            self.audio.start(src,dst,mon);self.start.setText("Stop audio")
        except Exception as e:self.error(e)
    def phone(self):
        if self.remote:self.remote.stop();self.remote=None;self.status.setText("Phone remote stopped");return
        ip,ok=QInputDialog.getText(self,"Phone remote","Private PC IPv4 (ipconfig). Trusted LAN only.")
        if ok:
            try:self.remote=Remote(ip.strip());QMessageBox.information(self,"Phone remote",f"PC: {ip}:8765\nSession token: {self.remote.token}")
            except Exception as e:self.error(e)
    def tick(self):
        if self.seed.live and self.seed.live.poll() is not None:
            code=self.seed.live.returncode;self.seed.live=None;self.active_label.setText("Active: "+self.active.rsplit("/",1)[-1])
            if code:self.error(f"Seed-VC live exited ({code}). See {self.seed.live_log}")
        for m,v in zip(self.meters,[self.audio.level,self.audio.output_level]):m.setValue(int(max(0,min(60,v+60))))
        self.status.setText("Audio error: "+self.audio.error if self.audio.error else (f"Live  /  interruptions: {self.audio.drops}" if self.audio.streams else "Stopped")+("  /  Phone connected" if self.remote else ""))
        if not self.remote:return
        for _ in range(8):
            try:path,p,f=self.remote.inbox.get_nowait()
            except queue.Empty:break
            if not f.set_running_or_notify_cancel():continue
            try:
                if self.seed.live and self.seed.live.poll() is None and path in ("/activate","/apply","/bypass"):raise ValueError("Close Seed-VC live window first")
                if path=="/presets":res={"presets":{k:sanitize(v) for k,v in self.lib.all().items()}}
                elif path=="/bypass":self.audio.bypass=True;self.active_label.setText("Active: Natural (bypass)");res={"message":"Natural voice bypass enabled"}
                elif path=="/activate":
                    k=p.get("name")
                    if k not in self.lib.all():raise ValueError("Unknown preset")
                    self.activate(k);res={"message":"Activated "+k}
                elif path=="/apply":self.audio.params=sanitize(p);self.audio.bypass=False;self.active="Remote preview";self.active_label.setText("Active: Remote preview");res={"message":"Applied current sliders"}
                elif path=="/upload":
                    k=valid(str(p.get("name","")).strip());params=p.get("params")
                    if not isinstance(params,dict) or k in self.lib.all() or len(self.lib.custom)>=500:raise ValueError("Invalid or duplicate preset")
                    self.lib.save(k,params);self.rebuild();res={"message":"Uploaded "+k,"presets":{k:sanitize(v) for k,v in self.lib.all().items()}}
                else:raise ValueError("Unknown endpoint")
                f.set_result(res)
            except Exception as e:f.set_exception(e)
    def closeEvent(self,event):
        if self.seed_busy:
            event.ignore()
            if QMessageBox.question(self,"Cancel setup and exit?","Stop the installer and close Revoicer? Already installed packages and caches will be kept.")==QMessageBox.StandardButton.Yes:
                self.seed_close_requested=True;self.seed.cancel()
                if self.seed_dialog:self.seed_dialog.cancelling()
            return
        self.seed.stop_live()
        if self.remote:self.remote.stop()
        self.audio.stop();event.accept()

def main():
    app=QApplication(sys.argv);app.setStyle("Fusion");app.setStyleSheet(STYLE);w=Main();w.show();sys.exit(app.exec())
if __name__=="__main__":main()
