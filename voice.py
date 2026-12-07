"""CPU-only, stateful real-time voice DSP. Mono float32, 48 kHz."""
import numpy as np
from scipy.signal import butter, sosfilt
from adaptive import Adaptive

RATE = 48000
BLOCK = 480
DEFAULT = dict(pitch=0, resonance=0, bass=0, treble=0, gain=0, gate=-65,
               drive=0, robot=0, robot_hz=45, chorus=0, echo=0,
               echo_ms=220, reverb=0, wet=100, compressor=0)
CONTROLS = [
 ("pitch","Pitch (semitones)",-12,12,0.5),
 ("resonance","Resonance / tone",-12,12,1),
 ("bass","Bass (dB)",-12,12,1), ("treble","Treble (dB)",-12,12,1),
 ("gain","Output gain (dB)",-20,12,1), ("gate","Noise gate (dBFS)",-80,-25,1),
 ("compressor","Compression (%)",0,100,1), ("drive","Distortion (%)",0,100,1),
 ("robot","Ring modulation (%)",0,100,1), ("robot_hz","Robot frequency (Hz)",15,150,1),
 ("chorus","Chorus / doubling (%)",0,100,1), ("echo","Echo (%)",0,100,1),
 ("echo_ms","Echo delay (ms)",40,650,10), ("reverb","Room reverb (%)",0,100,1),
 ("wet","Effect mix (%)",0,100,1)]
PRESETS = {
 "Natural": {},
 "Goblin": dict(pitch=5,resonance=7,bass=-5,treble=3,compressor=15),
 "Dwarven Smith": dict(pitch=-3,resonance=-4,bass=5,drive=9),
 "Ancient Dragon": dict(pitch=-7,bass=7,resonance=-5,drive=24,chorus=35,reverb=25),
 "Lich": dict(pitch=-3,resonance=-5,robot=13,chorus=22,echo=20,reverb=32),
 "Warforged": dict(pitch=-2,robot=65,robot_hz=65,drive=12,compressor=40),
 "Ghost": dict(pitch=2,bass=-4,chorus=45,echo=25,reverb=50),
 "Demon": dict(pitch=-5,bass=5,drive=32,chorus=40,robot=15,reverb=18),
 "Sending Stone": dict(bass=-12,treble=-8,resonance=8,drive=20,robot=8),
}
ADAPTIVE_CONTROLS=[("adaptive","Adaptive strength (%)",0,150,1),("target_pitch","Reference pitch (Hz)",60,440,1),("target_bass","Reference low/mid ratio (dB)",-45,45,1),("target_treble","Reference high/mid ratio (dB)",-45,45,1),("target_range","Reference pitch spread",1,8,.1),("expression","Preserve expression (%)",0,100,1)]
DEFAULT.update(adaptive=0,target_pitch=150,target_bass=0,target_treble=-15,target_range=3,expression=80)
EXTRA_CONTROLS=[
 ("lowpass","Low-pass / muffled (Hz)",300,12000,100),
 ("highpass","High-pass / thin voice (Hz)",40,4000,20),
 ("telephone","Telephone / radio (%)",0,100,1),
 ("nasal","Nasal / honk (%)",0,100,1),
 ("presence","Presence / clarity (%)",0,100,1),
 ("tremolo","Tremolo (%)",0,100,1),
 ("tremolo_hz","Tremolo speed (Hz)",1,25,0.5),
 ("vibrato","Vibrato (%)",0,100,1),
 ("vibrato_hz","Vibrato speed (Hz)",1,12,0.5),
 ("flanger","Flanger (%)",0,100,1),
 ("phaser","Phaser (%)",0,100,1),
 ("crusher","Bitcrusher (%)",0,100,1),
 ("downsample","Sample-rate reduction (%)",0,100,1),
 ("fuzz","Fuzz (%)",0,100,1),
 ("hardclip","Hard clipping (%)",0,100,1),
 ("whisper","Breathy / whisper texture (%)",0,100,1),
 ("radio_noise","Radio static (%)",0,100,1),
 ("octave_down","Sub-octave doubling (%)",0,100,1),
 ("octave_up","High octave doubling (%)",0,100,1),
 ("slapback","Slapback delay (%)",0,100,1),
 ("cave","Cavern reflections (%)",0,100,1),
 ("metal","Metallic resonance (%)",0,100,1),
 ("sibilance","De-esser (%)",0,100,1),
 ("limiter","Soft limiter (%)",0,100,1)]
DEFAULT.update({k:0 for k,_,_,_,_ in EXTRA_CONTROLS})
DEFAULT.update(lowpass=12000,highpass=40,tremolo_hz=5,vibrato_hz=5)
CONTROLS+=EXTRA_CONTROLS
def sanitize(values):
    out = DEFAULT.copy()
    for key, _, lo, hi, _ in CONTROLS+ADAPTIVE_CONTROLS:
        try:
            v = float(values.get(key, out[key]))
            if np.isfinite(v):
                out[key] = float(np.clip(v,lo,hi))
        except (TypeError,ValueError):
            pass
    return out

class Delay:
    def __init__(self, size):
        self.buf = np.zeros(size, np.float32)
        self.pos = 0
    def read(self,n,delay):
        idx = (self.pos+np.arange(n)-delay)%len(self.buf)
        return self.buf[idx.astype(int)]
    def write(self,x):
        idx=(self.pos+np.arange(len(x)))%len(self.buf)
        self.buf[idx]=x
        self.pos=(self.pos+len(x))%len(self.buf)

class Voice:
    def __init__(self):
        self.adaptive=Adaptive()
        self.pitchbuf=Delay(RATE)
        self.phase=0.
        self.clock=0
        self.gate=1.
        self.echo=Delay(RATE)
        self.chorus=Delay(RATE)
        self.rooms=[Delay(RATE) for _ in range(3)]
        self.sos=[butter(2,f,fs=RATE,btype=t,output="sos") for f,t in [(220,"low"),(2600,"high"),(900,"low")]]
        self.zi=[np.zeros((len(s),2)) for s in self.sos]
        self.extra=ExtraEffects()

    def process(self,x,p,bypass=False):
        x=np.asarray(x,dtype=np.float32).reshape(-1)
        n=len(x)
        if not n: return x
        dry=x.copy()
        if not bypass:p=self.adaptive.adjust(x,p)
        pos=self.pitchbuf.pos
        self.pitchbuf.write(x)
        if abs(p["pitch"])>0.01:
            ratio=2**(p["pitch"]/12)
            window=1920
            step=(1-ratio)/window
            phase=(self.phase+np.arange(n)*step)%1.
            self.phase=(self.phase+n*step)%1.
            y=np.zeros(n)
            for shift in (0.,0.5):
                ph=(phase+shift)%1.
                idx=(pos+np.arange(n)-32-ph*window)%len(self.pitchbuf.buf)
                i=idx.astype(int)
                frac=idx-i
                sample=self.pitchbuf.buf[i%len(self.pitchbuf.buf)]*(1-frac)+self.pitchbuf.buf[(i+1)%len(self.pitchbuf.buf)]*frac
                y+=sample*np.sin(np.pi*ph)**2
            x=y.astype(np.float32)
        bands=[]
        for i,s in enumerate(self.sos):
            y,self.zi[i]=sosfilt(s,x,zi=self.zi[i])
            bands.append(y)
        x=x+bands[0]*(10**(p["bass"]/20)-1)+bands[1]*(10**(p["treble"]/20)-1)
        x=x+(x-bands[2])*(10**(p["resonance"]/30)-1)
        rms=np.sqrt(np.mean(dry**2)+1e-12)
        target=1. if 20*np.log10(rms)>p["gate"] else 0.
        g=target+(self.gate-target)*np.exp(-np.arange(1,n+1)/(RATE*(.008 if target else .08)))
        self.gate=float(g[-1]); x=x*g
        comp=p["compressor"]/100
        x=x*(1-comp)+np.tanh(x*3)/2*comp
        drive=p["drive"]/100
        x=x*(1-drive)+np.tanh(x*(1+drive*12))*drive
        t=(self.clock+np.arange(n))/RATE
        robot=p["robot"]/100
        x=x*(1-robot)+x*np.sin(2*np.pi*p["robot_hz"]*t)*robot
        c=p["chorus"]/100
        cd=1100+300*np.sin(2*np.pi*.35*t)
        doubled=self.chorus.read(n,cd)
        self.chorus.write(x)
        x=x*(1-.35*c)+doubled*.5*c
        e=p["echo"]/100
        delayed=self.echo.read(n,int(p["echo_ms"]*RATE/1000))
        self.echo.write(x+delayed*.35*e)
        x=x+delayed*e*.65
        r=p["reverb"]/100
        room=np.zeros(n)
        for delay,ms in zip(self.rooms,(43,67,89)):
            tail=delay.read(n,int(ms*RATE/1000))
            delay.write(x+tail*.48*r)
            room+=tail/3
        x=x+room*r*.85
        if not bypass:x=self.extra.process(x,p,self.clock)
        self.clock=(self.clock+n)%(RATE*3600)
        if bypass: return dry
        wet=p["wet"]/100
        x=(dry*(1-wet)+x*wet)*10**(p["gain"]/20)
        return np.clip(x,-.98,.98).astype(np.float32)

class ExtraEffects:
    """Stateful optional CPU effects; neutral settings bypass each stage."""
    def __init__(self):
        self.filters={};self.delay=Delay(RATE);self.oct=Delay(RATE);self.phases=[0.,0.]
        self.rng=np.random.default_rng();self.last_sample=0.;self.down_phase=0
    def filt(self,x,key,cut,typ):
        old=self.filters.get(key)
        if old is None or old[0]!=cut:
            sos=butter(2,cut,fs=RATE,btype=typ,output="sos")
            zi=np.zeros((len(sos),2)) if old is None else old[2]
        else:_,sos,zi=old
        y,zi=sosfilt(sos,x,zi=zi);self.filters[key]=(cut,sos,zi);return y
    def process(self,x,p,clock):
        n=len(x);t=(clock+np.arange(n))/RATE
        def amount(k):return p.get(k,0)/100
        def mix(y,k):
            a=amount(k)
            return x*(1-a)+y*a
        if p.get("lowpass",12000)<12000:x=self.filt(x,"lp",p["lowpass"],"low")
        if p.get("highpass",40)>40:x=self.filt(x,"hp",p["highpass"],"high")
        if amount("telephone"):x=mix(self.filt(x,"tel",(350,3200),"bandpass"),"telephone")
        if amount("nasal"):x=x+self.filt(x,"nasal",(800,1600),"bandpass")*amount("nasal")*2
        if amount("presence"):x=x+self.filt(x,"presence",(1800,4500),"bandpass")*amount("presence")
        if amount("sibilance"):x=x-self.filt(x,"deess",(4500,8500),"bandpass")*amount("sibilance")*.85
        if amount("tremolo"):x=x*(1-amount("tremolo")*(.5+.5*np.sin(2*np.pi*p["tremolo_hz"]*t)))
        if amount("fuzz"):x=mix(np.tanh(x*18)*.65,"fuzz")
        if amount("hardclip"):x=mix(np.clip(x*5,-.35,.35),"hardclip")
        if amount("crusher"):
            levels=2**max(2,round(14-12*amount("crusher")));x=np.round(x*levels)/levels
        if amount("downsample"):
            stride=max(1,round(1+amount("downsample")*31))
            idx=np.arange(n);last=idx-(idx+self.down_phase)%stride
            y=x[np.maximum(0,last)].copy();y[last<0]=self.last_sample
            self.last_sample=float(y[-1]);self.down_phase=(self.down_phase+n)%stride;x=y
        if amount("whisper"):
            noise=self.rng.standard_normal(n)*np.minimum(.45,np.abs(x)*1.8)
            x=mix(.25*x+noise,"whisper")
        if amount("radio_noise"):x=x+self.rng.standard_normal(n)*.025*amount("radio_noise")*np.minimum(1,np.abs(x)*25)
        pos=self.oct.pos;self.oct.write(x)
        for j,(k,ratio) in enumerate((("octave_down",.5),("octave_up",2.))):
            a=amount(k)
            if a:
                step=(1-ratio)/1920;phase=(self.phases[j]+np.arange(n)*step)%1;y=np.zeros(n)
                for shift in (0,.5):
                    ph=(phase+shift)%1
                    idx=(pos+np.arange(n)-32-ph*1920)%len(self.oct.buf)
                    i=idx.astype(int);f=idx-i
                    y+=(self.oct.buf[i%RATE]*(1-f)+self.oct.buf[(i+1)%RATE]*f)*np.sin(np.pi*ph)**2
                x=x+y*a*.65;self.phases[j]=(self.phases[j]+n*step)%1
        pos=self.delay.pos;self.delay.write(x)
        def tap(d):
            idx=(pos+np.arange(n)-d)%RATE;i=idx.astype(int);f=idx-i
            return self.delay.buf[i%RATE]*(1-f)+self.delay.buf[(i+1)%RATE]*f
        if amount("vibrato"):x=mix(tap(300+180*np.sin(2*np.pi*p["vibrato_hz"]*t)),"vibrato")
        if amount("flanger"):x=x+tap(120+100*np.sin(2*np.pi*.4*t))*amount("flanger")*.65
        if amount("phaser"):x=x-tap(55+40*np.sin(2*np.pi*.6*t))*amount("phaser")*.65
        if amount("slapback"):x=x+tap(4800)*amount("slapback")*.65
        if amount("cave"):x=x+sum(tap(d)*w for d,w in [(7200,.35),(13920,.25),(24000,.18),(36000,.12)])*amount("cave")
        if amount("metal"):x=x+(tap(151)-tap(229)+tap(311))*amount("metal")*.35
        if amount("limiter"):x=mix(np.tanh(x*1.7)/1.2,"limiter")
        return x
