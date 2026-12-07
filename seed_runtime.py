"""Optional, isolated Seed-VC runtime. No user audio is sent over the network."""
import json, os, re, shutil, subprocess, tempfile, time, urllib.request, zipfile, threading
from pathlib import Path
from math import gcd
import numpy as np
from scipy.signal import resample_poly

REV="51383efd921027683c89e5348211d93ff12ac2a8"
UPSTREAM="https://github.com/Plachtaa/seed-vc"
# Torch 2.4 CUDA 12.1 supports Pascal and the reported 536.99 driver.
DEPS=["numpy==1.26.4","scipy==1.13.1","librosa==0.10.2","huggingface-hub==0.28.1",
      "munch==4.0.0","einops==0.8.0","transformers==4.46.3","soundfile==0.12.1",
      "sounddevice==0.5.0","pyyaml","python-dotenv","hydra-core==1.3.2",
      "accelerate==1.2.1","FreeSimpleGUI==5.1.1","modelscope==1.18.1","funasr==1.1.5",
      "matplotlib","pydub==0.25.1","descript-audio-codec==1.0.0","setuptools<81"]
WORKER=r'''
import argparse, json, time, os, sys
from pathlib import Path
print("REVOICER_STAGE=Initializing Python and GPU",flush=True)
import torch
from huggingface_hub import hf_hub_download
import inference
def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",required=True);p.add_argument("--target",required=True);p.add_argument("--output",required=True)
    p.add_argument("--steps",type=int,default=4)
    a=p.parse_args()
    if not torch.cuda.is_available():raise RuntimeError("CUDA unavailable. Check NVIDIA driver and CUDA PyTorch installation.")
    device=torch.cuda.get_device_properties(0)
    torch.cuda.reset_peak_memory_stats()
    print("REVOICER_STAGE=Downloading or checking Seed-VC weights",flush=True)
    checkpoint=hf_hub_download("Plachta/Seed-VC","DiT_uvit_tat_xlsr_ema.pth",cache_dir="./checkpoints")
    config=str(Path("configs/presets/config_dit_mel_seed_uvit_xlsr_tiny.yml").resolve())
    start=time.perf_counter()
    print("REVOICER_STAGE=Loading remaining models and converting speech",flush=True)
    inference.main(argparse.Namespace(source=a.source,target=a.target,output=a.output,
        diffusion_steps=a.steps,length_adjust=1.0,inference_cfg_rate=0.0,f0_condition=False,
        auto_f0_adjust=False,semi_tone_shift=0,checkpoint=checkpoint,config=config,fp16=True))
    print("REVOICER_STAGE=Finalizing converted audio",flush=True)
    torch.cuda.synchronize()
    print("REVOICER_RESULT="+json.dumps(dict(gpu=device.name,peak_mib=round(torch.cuda.max_memory_allocated()/1048576),
         reserved_mib=round(torch.cuda.max_memory_reserved()/1048576),total_mib=round(device.total_memory/1048576),
         elapsed_seconds=round(time.perf_counter()-start,2))),flush=True)
if __name__=="__main__":main()
'''
def flags():return getattr(subprocess,"CREATE_NO_WINDOW",0)
class SeedRuntime:
    def __init__(self,root):
        self.root=Path(root).expanduser().resolve()
        self.code=self.root/("seed-vc-"+REV)
        self.python=self.root/"venv"/"Scripts"/"python.exe"
        self.marker=self.root/"ready.json"
        self.log=self.root/"revoicer-seed.log"
        self.live=None
        self.convert_log=self.root/"revoicer-conversion.log"
        self.live_log=self.root/"revoicer-live.log"
        self.convert_cancel=threading.Event();self.convert_lock=threading.Lock()
        self.cancel_event=threading.Event()
        self.stage=0;self.stage_text="Preparing setup";self.download_fraction=None;self.transfer=None;self.last_progress=None
    def cancel(self):self.cancel_event.set()
    def check_cancel(self):
        if self.cancel_event.is_set():raise InterruptedError("Setup cancelled. Retry to reuse installed packages and caches.")
    def progress(self,stage,message):
        self.check_cancel();self.stage=stage;self.stage_text=message;self.download_fraction=None;self.transfer=None;self.last_progress=None
        self.root.mkdir(parents=True,exist_ok=True)
        with self.log.open("a",encoding="utf8") as f:f.write("\n[Setup] "+message+"\n")
    def env(self):
        env=os.environ.copy()
        # Do not let PyInstaller's bundled Qt/Python libraries leak into the isolated runtime.
        for key in ("PYTHONHOME","PYTHONPATH","QT_PLUGIN_PATH","QT_QPA_PLATFORM_PLUGIN_PATH","_MEIPASS2"):
            env.pop(key,None)
        env["HF_HOME"]=str(self.root/"hf-cache")
        env["HF_HUB_DISABLE_TELEMETRY"]="1"
        env["MODELSCOPE_CACHE"]=str(self.root/"modelscope-cache")
        env["PYTHONUTF8"]="1"
        env["PYTHONUNBUFFERED"]="1"
        env["PIP_CACHE_DIR"]=str(self.root/"pip-cache")
        env["TEMP"]=env["TMP"]=str(self.root/"tmp")
        (self.root/"tmp").mkdir(parents=True,exist_ok=True)
        return env
    def run(self,cmd,cwd=None):
        self.check_cancel()
        self.root.mkdir(parents=True,exist_ok=True)
        with self.log.open("ab") as f:
            f.write(("\n> "+str(cmd)+"\n").encode());f.flush()
            p=subprocess.Popen([str(x) for x in cmd],cwd=cwd or self.root,env=self.env(),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=flags())
            def read_output():
                for line in iter(p.stdout.readline,b""):
                    f.write(line);f.flush()
                    m=re.search(rb"Progress (\d+) of (\d+)",line)
                    if m:
                        current,total=map(int,m.groups());now=time.monotonic()
                        prev=self.last_progress
                        speed=(current-prev[0])/(now-prev[2]) if prev and prev[1]==total and current>=prev[0] and now>prev[2] else 0
                        self.last_progress=(current,total,now)
                        self.transfer=(current,total,speed,now)
                        self.download_fraction=min(1.,current/total) if total else None
                    elif b"Downloading " in line or b"Installing collected packages" in line:
                        self.transfer=None;self.last_progress=None;self.download_fraction=None
            reader=threading.Thread(target=read_output,daemon=True);reader.start()
            while p.poll() is None:
                if self.cancel_event.wait(.2):
                    if os.name=="nt":
                        try:subprocess.run(["taskkill","/PID",str(p.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags(),timeout=10)
                        except (OSError,subprocess.TimeoutExpired):pass
                    if p.poll() is None:p.kill()
                    p.wait();reader.join(timeout=3)
                    self.check_cancel()
            reader.join(timeout=3)
        self.check_cancel()
        if p.returncode:raise RuntimeError(f"Seed-VC command failed ({p.returncode}). See {self.log}")
    def ready(self):
        return self.marker.exists() and self.python.exists() and (self.code/"inference.py").exists() and (self.code/"revoicer_worker.py").exists()
    def install(self):
        if os.name!="nt":raise RuntimeError("This installer targets Windows.")
        self.root.mkdir(parents=True,exist_ok=True)
        self.marker.unlink(missing_ok=True)
        self.progress(1,"Preparing Python 3.10 virtual environment")
        if not self.python.exists():
            if not shutil.which("py"):raise RuntimeError("Install Python 3.10 x64 from python.org with the Windows py launcher, then retry.")
            self.run(["py","-3.10","-m","venv",self.root/"venv"])
        self.progress(2,"Downloading and extracting Seed-VC source")
        if not (self.code/"inference.py").exists() or not (self.code/"configs/presets/config_dit_mel_seed_uvit_xlsr_tiny.yml").exists():
            # Fixed upstream revision, no arbitrary URL or shell execution.
            archive=self.root/"source.zip"
            with urllib.request.urlopen(f"https://github.com/Plachtaa/seed-vc/archive/{REV}.zip",timeout=15) as src,archive.open("wb") as dst:
                total=int(src.headers.get("Content-Length") or 0);received=0
                while True:
                    self.check_cancel();chunk=src.read(65536)
                    if not chunk:break
                    dst.write(chunk);received+=len(chunk)
                    if total:self.download_fraction=min(1.,received/total)
            self.download_fraction=None
            with zipfile.ZipFile(archive) as z:
                for entry in z.infolist():
                    target=(self.root/entry.filename).resolve()
                    if not target.is_relative_to(self.root):raise ValueError("Unsafe archive path")
                for entry in z.infolist():
                    self.check_cancel();z.extract(entry,self.root)
            archive.unlink()
        if not (self.code/"inference.py").exists():raise RuntimeError("Upstream extraction failed")
        self.progress(3,"Updating pip")
        self.run([self.python,"-m","pip","install","--upgrade","pip"])
        self.progress(4,"Installing CUDA PyTorch (large download)")
        self.run([self.python,"-m","pip","install","--progress-bar","raw","--timeout","60","--retries","5","torch==2.4.0","torchvision==0.19.0","torchaudio==2.4.0","--index-url","https://download.pytorch.org/whl/cu121"])
        self.progress(5,"Installing Seed-VC dependencies")
        self.run([self.python,"-m","pip","install","--progress-bar","raw","--timeout","60","--retries","5",*DEPS])
        (self.code/"revoicer_worker.py").write_text(WORKER,encoding="utf8")
        self.progress(6,"Testing Python imports and CUDA GPU")
        self.run([self.python,"-c","import torch, inference; print(torch.__version__,torch.cuda.is_available()); assert torch.cuda.is_available(), 'CUDA not available'; print(torch.cuda.get_device_name(0)); print((torch.ones(16,device='cuda',dtype=torch.float16)*2).sum().item())"],self.code)
        self.check_cancel();self.marker.write_text(json.dumps({"revision":REV}),encoding="utf8");self.stage=7;self.stage_text="Setup complete"
        return f"Installed on {self.root}. Model weights download on first conversion."
    def cancel_conversion(self):
        self.convert_cancel.set()
    def convert(self,sample,reference,steps=4):
        if not self.convert_lock.acquire(blocking=False):raise RuntimeError("A conversion is already running.")
        try:return self._convert(sample,reference,steps)
        finally:self.convert_lock.release()
    def _convert(self,sample,reference,steps):
        if not self.ready():raise RuntimeError("Install Seed-VC first.")
        if self.live and self.live.poll() is None:raise RuntimeError("Stop Seed-VC live first.")
        import soundfile as sf
        steps=max(4,min(10,int(steps)))
        # Refresh the worker even on previously installed runtimes.
        (self.code/"revoicer_worker.py").write_text(WORKER,encoding="utf8")
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            tmp=Path(tmp);src=tmp/"source.wav";out=tmp/"output";out.mkdir();sf.write(src,sample,48000)
            cmd=[str(self.python),"-u",str(self.code/"revoicer_worker.py"),"--source",str(src),"--target",str(Path(reference).resolve()),"--output",str(out),"--steps",str(steps)]
            with self.convert_log.open("wb") as f:
                f.write(b"REVOICER_STAGE=Starting sample conversion\n");f.flush()
                p=subprocess.Popen(cmd,cwd=self.code,env=self.env(),stdout=f,stderr=subprocess.STDOUT,creationflags=flags())
                while p.poll() is None:
                    if self.convert_cancel.wait(.2):
                        self.terminate_tree(p)
                        raise InterruptedError("Conversion cancelled. Downloaded models are retained.")
            if self.convert_cancel.is_set():raise InterruptedError("Conversion cancelled.")
            output=self.convert_log.read_text(encoding="utf8",errors="replace")
            if p.returncode:
                tail="\n".join(output.strip().splitlines()[-6:])
                raise RuntimeError(f"AI conversion failed (exit {p.returncode}). See {self.convert_log}\n{tail}")
            files=list(out.glob("*.wav"))
            if len(files)!=1:raise RuntimeError(f"Seed-VC did not produce one WAV. See {self.convert_log}")
            audio,rate=sf.read(files[0],dtype="float32",always_2d=True)
            g=gcd(rate,48000);audio=resample_poly(audio.mean(axis=1),48000//g,rate//g).astype(np.float32)
            match=re.search(r"RTF:\s*([0-9.eE+-]+)",output)
            stats=re.search(r"REVOICER_RESULT=(\{[^\n]+\})",output)
            info=json.loads(stats.group(1)) if stats else {}
            if match:info["rtf"]=float(match.group(1))
            return audio,info
    @staticmethod
    def terminate_tree(p):
        if p.poll() is not None:return
        if os.name=="nt":
            try:subprocess.run(["taskkill","/PID",str(p.pid),"/T","/F"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=flags(),timeout=10)
            except (OSError,subprocess.TimeoutExpired):pass
        if p.poll() is None:p.kill()
        p.wait()
    def launch_live(self,reference,steps=4,block=.7,host="",source="",dest=""):
        if not self.ready():raise RuntimeError("Install Seed-VC first.")
        if self.live and self.live.poll() is None:raise RuntimeError("Seed-VC live window already open.")
        cfg={"reference_audio_path":str(Path(reference).resolve()),"sg_hostapi":host,"sg_wasapi_exclusive":False,
             "sg_input_device":source,"sg_output_device":dest,"sr_type":"sr_device","diffusion_steps":max(4,min(10,int(steps))),
             "inference_cfg_rate":0.0,"max_prompt_length":3.0,"block_time":max(.3,min(1.,float(block))),
             "crossfade_length":.04,"extra_time_ce":2.5,"extra_time":.5,"extra_time_right":.02}
        path=self.code/"configs"/"inuse"/"config.json";path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(cfg),encoding="utf8")
        if self.convert_lock.locked():raise RuntimeError("Cancel or finish the sample conversion first.")
        with self.live_log.open("wb") as f:
            f.write(b"Starting Seed-VC live process\n");f.flush()
            self.live=subprocess.Popen([str(self.python),str(self.code/"real-time-gui.py"),"--fp16","True"],cwd=self.code,env=self.env(),stdout=f,stderr=subprocess.STDOUT,creationflags=flags())
    def stop_live(self):
        if self.live and self.live.poll() is None:
            self.terminate_tree(self.live)
        self.live=None

def extract_reference(source,dest,seconds=3):
    """Select a high-activity continuous clip from bounded samples; not speaker separation."""
    import soundfile as sf
    from adaptive import features
    best=None;score=-1.
    with sf.SoundFile(source) as f:
        rate=f.samplerate;span=min(f.frames,int(seconds*rate))
        if span<rate:raise ValueError("Reference must contain at least one second of clean speech.")
        count=min(120,max(1,int(np.ceil(f.frames/span))))
        for offset in np.linspace(0,max(0,f.frames-span),count,dtype=np.int64):
            f.seek(int(offset));x=f.read(span,dtype="float32",always_2d=True).mean(axis=1)
            g=gcd(rate,12000);y=resample_poly(x,12000//g,rate//g)
            voiced=sum(features(y[i:i+480]) is not None for i in range(0,len(y)-479,480))
            quality=voiced/max(1,len(y)//480)-2*float(np.mean(np.abs(x)>.98))
            if quality>score:best=x;score=quality
    if best is None or score<.12:raise ValueError("No sufficiently voiced clip found. Try isolated speech.")
    dest=Path(dest);dest.parent.mkdir(parents=True,exist_ok=True)
    sf.write(dest,best,rate)
    return dest
