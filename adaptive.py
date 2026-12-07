"""Reference analysis and streaming CPU-only adaptive pitch/EQ controller."""
import numpy as np
from scipy.signal import resample_poly
from math import gcd

def features(x):
    # Input is 12 kHz, ~40 ms. Reject low-energy and unvoiced frames.
    x=np.asarray(x,dtype=np.float64)
    x=x-x.mean()
    rms=np.sqrt(np.mean(x*x))
    if rms<.006:return None
    n=len(x)
    ac=np.fft.irfft(abs(np.fft.rfft(x,2*n))**2,2*n)[:n]
    ac=ac/np.maximum(ac[0],1e-12)
    lo,hi=27,min(200,n-2)
    peaks=np.where((ac[lo:hi]>ac[lo-1:hi-1])&(ac[lo:hi]>=ac[lo+1:hi+1]))[0]+lo
    if not len(peaks):return None
    best=max(ac[peaks])
    if best<.50:return None
    lag=next(int(k) for k in peaks if ac[k]>=max(.50,.88*best))
    a,b,c=ac[lag-1:lag+2]
    lag=lag+float(np.clip(.5*(a-c)/(a-2*b+c),-.5,.5)) if abs(a-2*b+c)>1e-9 else lag
    spec=abs(np.fft.rfft(x*np.hanning(n)))**2
    hz=np.fft.rfftfreq(n,1/12000)
    def band(a,b):return np.sum(spec[(hz>=a)&(hz<b)])+1e-9
    mid=band(350,1800)
    return np.array([12*np.log2(12000/lag/100),10*np.log10(band(70,350)/mid),10*np.log10(band(1800,5500)/mid)])

def profile_file(path):
    """Bounded memory, evenly sample up to 120 x 2s from long files."""
    import soundfile as sf
    values=[]
    with sf.SoundFile(path) as f:
        if not f.frames or not f.samplerate:raise ValueError("Empty audio")
        rate=f.samplerate; span=min(f.frames,rate*2)
        count=min(120,max(1,int(np.ceil(f.frames/span))))
        for offset in np.linspace(0,max(0,f.frames-span),count,dtype=np.int64):
            f.seek(int(offset)); x=f.read(span,dtype="float32",always_2d=True).mean(axis=1)
            g=gcd(rate,12000);x=resample_poly(x,12000//g,rate//g)
            for i in range(0,len(x)-479,480):
                v=features(x[i:i+480])
                if v is not None:values.append(v)
    if len(values)<10:raise ValueError("Not enough clean voiced speech; try another reference.")
    vals=np.array(values); p,b,t=np.median(vals,axis=0)
    spread=np.clip((np.percentile(vals[:,0],75)-np.percentile(vals[:,0],25))/1.35,1,8)
    return dict(target_pitch=float(np.clip(100*2**(p/12),60,440)),target_bass=float(np.clip(b,-45,45)),target_treble=float(np.clip(t,-45,45)),target_range=float(spread),adaptive=100)

class Adaptive:
    def __init__(self):
        self.buf=np.zeros(480);self.blocks=0;self.correction=np.zeros(3);self.baseline=None;self.target=None;self.spread=3.
    def adjust(self,x,p):
        if p.get("adaptive",0)<=0:
            if self.target is not None:self.__init__()
            return p
        target=(p["target_pitch"],p["target_bass"],p["target_treble"],p["target_range"])
        if target!=self.target:
            self.__init__();self.target=target
        low=x[::4]
        self.buf=np.concatenate((self.buf,low))[-480:]
        self.blocks+=1
        if self.blocks%4==0:
            f=features(self.buf)
            if f is not None:
                if self.baseline is None:self.baseline=f.copy()
                else:
                    self.spread=.98*self.spread+.02*abs(f[0]-self.baseline[0])*1.25
                    self.baseline=.98*self.baseline+.02*f
                base=self.baseline
                desired=12*np.log2(target[0]/100)+(f[0]-base[0])*p["expression"]/100*np.clip(target[3]/max(1,self.spread),.5,2.)
                aim=np.array([desired-f[0],target[1]-base[1]-.25*(f[1]-base[1]),target[2]-base[2]-.25*(f[2]-base[2])])
                aim=np.clip(aim,[-12,-10,-10],[12,10,10])
                self.correction+=.18*(aim-self.correction)
        out=p.copy()
        for key,delta in zip(("pitch","bass","treble"),self.correction):
            out[key]=float(np.clip(p[key]+delta*p["adaptive"]/100,-12,12))
        return out
