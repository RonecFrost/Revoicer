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
        self.clock=(self.clock+n)%(RATE*3600)
        if bypass: return dry
        wet=p["wet"]/100
        x=(dry*(1-wet)+x*wet)*10**(p["gain"]/20)
        return np.clip(x,-.98,.98).astype(np.float32)
