"""Qt preset browser, using the existing Revoicer DSP and LAN controller."""
import json, sys, threading, queue, hashlib, shutil
from pathlib import Path
import numpy as np
import sounddevice as sd
from PySide6.QtCore import Qt, QTimer, QSize, Signal, QObject
from PySide6.QtGui import QPixmap, QPainter, QColor, QLinearGradient, QFont, QIcon, QImageReader
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QFrame,QLabel,QPushButton,QToolButton,
 QHBoxLayout,QVBoxLayout,QGridLayout,QFormLayout,QTreeWidget,QTreeWidgetItem,QListWidget,QListWidgetItem,
 QLineEdit,QComboBox,QProgressBar,QSplitter,QDialog,QDialogButtonBox,QFileDialog,QInputDialog,
 QMessageBox,QScrollArea,QDoubleSpinBox,QSlider,QTextEdit,QCheckBox,QAbstractItemView,QSizePolicy)
from audio_engine import Audio
from voice import RATE,BLOCK,DEFAULT,CONTROLS,ADAPTIVE_CONTROLS,PRESETS,Voice,sanitize
from adaptive import profile_file
from remote import Remote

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
        super().__init__(main);self.main=main;self.key=key;self.setWindowTitle("Voice Workshop");self.resize(800,780)
        self.data=sanitize(main.lib.all().get(key,{}));self.meta=main.lib.info(key).copy();self.sample=None;self.busy=False
        self.bridge=Bridge(self);self.bridge.done.connect(self.completed)
        root=QVBoxLayout(self);root.addWidget(label("Preset Workshop","heading"))
        form=QFormLayout();root.addLayout(form)
        self.name=QLineEdit((key.rsplit("/",1)[-1]+(" copy" if key in PRESETS else "")) if key else "")
        self.folder=QLineEdit(key.rpartition("/")[0] if key else main.folder);self.tags=QLineEdit(", ".join(self.meta.get("tags",[])));self.desc=QTextEdit(self.meta.get("description",""));self.desc.setMaximumHeight(75)
        form.addRow("Preset name",self.name);form.addRow("Folder path",self.folder);form.addRow("Tags (comma separated)",self.tags);form.addRow("Description",self.desc)
        row=QHBoxLayout();root.addLayout(row)
        self.picture=QLabel();self.picture.setPixmap(art(key or "",main.lib,144,86));row.addWidget(self.picture)
        row.addWidget(button("Choose portrait",self.choose_image));row.addWidget(button("Import reference audio",self.analyze,"violet"));row.addStretch()
        audition=QHBoxLayout();root.addLayout(audition)
        audition.addWidget(button("Record 5s",self.record));audition.addWidget(button("Play original",lambda:self.play(False)));audition.addWidget(button("Play processed",lambda:self.play(True)))
        self.status=label("Private editing — save and activate to go live.","muted");self.status.setWordWrap(True);root.addWidget(self.status)
        scroll=QScrollArea();scroll.setWidgetResizable(True);root.addWidget(scroll,1);inner=QWidget();scroll.setWidget(inner);rows=QGridLayout(inner);self.spins={}
        for i,(k,title,lo,hi,step) in enumerate(CONTROLS+ADAPTIVE_CONTROLS):
            spin=QDoubleSpinBox();spin.setRange(lo,hi);spin.setSingleStep(step);spin.setDecimals(1 if step<1 else 0);spin.setValue(self.data[k]);self.spins[k]=spin
            slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(0,round((hi-lo)/step));slider.setValue(round((spin.value()-lo)/step))
            slider.valueChanged.connect(lambda x,s=spin,l=lo,d=step:s.setValue(l+x*d))
            spin.valueChanged.connect(lambda x,s=slider,l=lo,d=step:s.setValue(round((x-l)/d)))
            rows.addWidget(label(title),i,0);rows.addWidget(slider,i,1);rows.addWidget(spin,i,2)
        actions=QHBoxLayout();root.addLayout(actions);actions.addStretch();actions.addWidget(button("Cancel",self.reject));actions.addWidget(button("Save preset",self.save,"primary"))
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
        self.busy=True;self.status.setText(msg)
        def run():
            try:result=fn();err=""
            except Exception as e:result=None;err=str(e)
            try:self.bridge.done.emit(result,err)
            except RuntimeError:pass
        threading.Thread(target=run,daemon=True).start()
    def completed(self,result,error):
        self.busy=False
        if error:self.status.setText(error);return
        if isinstance(result,dict):
            for k,v in result.items():
                if k in self.spins:self.spins[k].setValue(v)
            self.status.setText("Reference profile ready. Audition or save.")
        elif isinstance(result,np.ndarray):self.sample=result;self.status.setText("Voice sample recorded.")
        else:self.status.setText("Preview complete.")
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
            self.meta.update(tags=[t.strip() for t in self.tags.text().split(",") if t.strip()],description=self.desc.toPlainText())
            self.main.lib.save(dest,self.params(),self.meta);self.main.folder=folder;self.main.selected=dest;self.accept()
        except Exception as e:self.status.setText(str(e))

class Main(QMainWindow):
    def __init__(self,lib=None,smoke=False):
        super().__init__();self.lib=lib or Library();self.audio=Audio();self.remote=None;self.folder="";self.selected="Natural";self.active="Natural";self.smoke=smoke
        self.setWindowTitle("Revoicer  |  NPC Voice Library  |  v0.4");self.resize(1440,900);self.setMinimumSize(900,600)
        root=QWidget();self.setCentralWidget(root);outer=QVBoxLayout(root);outer.setContentsMargins(15,12,15,12);outer.setSpacing(12)
        header=QHBoxLayout();outer.addLayout(header);header.addWidget(label("REVOICER","brand"));header.addWidget(label("  /  NPC Voice Library","muted"));header.addStretch()
        self.active_label=label("Active: Natural");header.addWidget(self.active_label);self.start=button("Start audio",self.toggle,"primary");header.addWidget(self.start);header.addWidget(button("Natural voice",self.bypass));header.addWidget(button("Audio settings",self.settings));header.addWidget(button("Phone remote",self.phone))
        bar=QHBoxLayout();outer.addLayout(bar);self.search=QLineEdit();self.search.setPlaceholderText("Search voices, folders or tags…");self.search.textChanged.connect(self.grid);bar.addWidget(self.search,1)
        self.sort=QComboBox();self.sort.addItems(["Name","Favorites first"]);self.sort.currentIndexChanged.connect(self.grid);bar.addWidget(self.sort)
        bar.addWidget(button("New folder",self.new_folder));bar.addWidget(button("New preset",lambda:self.edit(None),"primary"))
        split=QSplitter(Qt.Orientation.Horizontal);outer.addWidget(split,1)
        left,l=panel();l.addWidget(label("Library","heading"));self.tree=QTreeWidget();self.tree.setHeaderHidden(True);self.tree.itemSelectionChanged.connect(self.folder_changed);l.addWidget(self.tree,1);l.addWidget(button("Delete empty folder",self.delete_folder));split.addWidget(left)
        middle,m=panel();self.title=label("Voice Library","heading");m.addWidget(self.title)
        self.cards=QListWidget();self.cards.setViewMode(QListWidget.ViewMode.IconMode);self.cards.setResizeMode(QListWidget.ResizeMode.Adjust);self.cards.setMovement(QListWidget.Movement.Static);self.cards.setWrapping(True);self.cards.setUniformItemSizes(True);self.cards.setIconSize(QSize(184,112));self.cards.setGridSize(QSize(208,166));self.cards.setWordWrap(True);self.cards.setSpacing(5);self.cards.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.cards.currentItemChanged.connect(self.card_selected);self.cards.itemDoubleClicked.connect(lambda item:self.activate(item.data(Qt.ItemDataRole.UserRole)));m.addWidget(self.cards,1);split.addWidget(middle)
        right,r=panel();self.preview=QLabel();self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter);self.preview.setMinimumHeight(170);r.addWidget(self.preview)
        self.detail=label("Natural","heading");self.detail.setWordWrap(True);r.addWidget(self.detail);self.path=label("","muted");self.path.setWordWrap(True);r.addWidget(self.path)
        self.tags=label("","muted");self.tags.setWordWrap(True);r.addWidget(self.tags);self.description=label();self.description.setWordWrap(True);r.addWidget(self.description)
        r.addWidget(button("Activate voice",lambda:self.activate(self.selected),"primary"));r.addWidget(button("Edit preset / duplicate",lambda:self.edit(self.selected)));r.addWidget(button("Adaptive match / preview",lambda:self.edit(self.selected),"violet"));self.fav=button("Add to favorites",self.favorite);r.addWidget(self.fav)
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
        info=self.lib.info(k);self.preview.setPixmap(art(k,self.lib,260,170));self.detail.setText(k.rsplit("/",1)[-1]);self.path.setText(k.rpartition("/")[0] or ("Built-in voice" if k in PRESETS else "Voice Library"));self.tags.setText("  •  ".join(info.get("tags",[])));self.description.setText(info.get("description","") or ("Adaptive voice profile" if self.lib.all()[k].get("adaptive",0)>0 else "Manual voice preset"));self.fav.setText("Remove from favorites" if info.get("favorite") else "Add to favorites")
    def activate(self,k):
        if k in self.lib.all():self.active=k;self.audio.params=sanitize(self.lib.all()[k]);self.audio.bypass=False;self.active_label.setText("Active: "+k.rsplit("/",1)[-1])
    def bypass(self):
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
        for m,v in zip(self.meters,[self.audio.level,self.audio.output_level]):m.setValue(int(max(0,min(60,v+60))))
        self.status.setText("Audio error: "+self.audio.error if self.audio.error else (f"Live  /  interruptions: {self.audio.drops}" if self.audio.streams else "Stopped")+("  /  Phone connected" if self.remote else ""))
        if not self.remote:return
        for _ in range(8):
            try:path,p,f=self.remote.inbox.get_nowait()
            except queue.Empty:break
            if not f.set_running_or_notify_cancel():continue
            try:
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
        if self.remote:self.remote.stop()
        self.audio.stop();event.accept()

def main():
    app=QApplication(sys.argv);app.setStyle("Fusion");app.setStyleSheet(STYLE);w=Main();w.show();sys.exit(app.exec())
if __name__=="__main__":main()
