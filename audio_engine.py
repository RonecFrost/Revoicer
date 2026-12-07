import queue
import numpy as np
import sounddevice as sd
from voice import RATE, BLOCK, DEFAULT, Voice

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

