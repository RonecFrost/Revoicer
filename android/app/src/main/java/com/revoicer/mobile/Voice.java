package com.revoicer.mobile;
import org.json.*;
import java.util.*;
final class Voice {
 static final int RATE=48000;
 static final String[] KEYS={"pitch","resonance","bass","treble","gain","gate","compressor","drive","robot","robot_hz","chorus","echo","echo_ms","reverb","wet","adaptive","target_pitch","target_bass","target_treble","target_range","expression"};
 static final String[] LABELS={"Pitch (semitones)","Resonance / tone","Bass (dB)","Treble (dB)","Output gain (dB)","Noise gate (dBFS)","Compression (%)","Distortion (%)","Ring modulation (%)","Robot frequency (Hz)","Chorus / doubling (%)","Echo (%)","Echo delay (ms)","Room reverb (%)","Effect mix (%)","Adaptive strength (%)","Reference pitch (Hz)","Reference low/mid (dB)","Reference high/mid (dB)","Reference pitch spread","Preserve expression (%)"};
 static final double[] MIN={-12,-12,-12,-12,-20,-80,0,0,0,15,0,0,40,0,0,0,60,-45,-45,1,0}, MAX={12,12,12,12,12,-25,100,100,100,150,100,100,650,100,100,150,440,45,45,8,100}, DEF={0,0,0,0,0,-65,0,0,0,45,0,0,220,0,100,0,150,0,-15,3,80}, STEP={.5,1,1,1,1,1,1,1,1,1,1,1,10,1,1,1,1,1,1,.1,1};
 static JSONObject defaults(){JSONObject p=new JSONObject();for(int i=0;i<KEYS.length;i++)put(p,KEYS[i],DEF[i]);return p;}
 static void put(JSONObject o,String k,Object v){try{o.put(k,v);}catch(JSONException e){throw new IllegalArgumentException(e);}}
 static JSONObject preset(Object... args){JSONObject p=defaults();for(int i=0;i<args.length;i+=2)put(p,(String)args[i],args[i+1]);return p;}
 static LinkedHashMap<String,JSONObject> presets(){LinkedHashMap<String,JSONObject> m=new LinkedHashMap<>();
 m.put("Natural",defaults());
 m.put("Goblin",preset("pitch",5,"resonance",7,"bass",-5,"treble",3,"compressor",15));
 m.put("Dwarven Smith",preset("pitch",-3,"resonance",-4,"bass",5,"drive",9));
 m.put("Ancient Dragon",preset("pitch",-7,"bass",7,"resonance",-5,"drive",24,"chorus",35,"reverb",25));
 m.put("Lich",preset("pitch",-3,"resonance",-5,"robot",13,"chorus",22,"echo",20,"reverb",32));
 m.put("Warforged",preset("pitch",-2,"robot",65,"robot_hz",65,"drive",12,"compressor",40));
 m.put("Ghost",preset("pitch",2,"bass",-4,"chorus",45,"echo",25,"reverb",50));
 m.put("Demon",preset("pitch",-5,"bass",5,"drive",32,"chorus",40,"robot",15,"reverb",18));
 m.put("Sending Stone",preset("bass",-12,"treble",-8,"resonance",8,"drive",20,"robot",8));return m;}
 static double clamp(double x,double a,double b){return Math.max(a,Math.min(b,x));}
 static class Ring{
  float[] b=new float[RATE];int pos;
  double read(double delay){double idx=pos-delay;idx-=Math.floor(idx/b.length)*b.length;int i=(int)idx;double f=idx-i;return b[i%b.length]*(1-f)+b[(i+1)%b.length]*f;}
  void push(double v){b[pos]=(float)v;pos=(pos+1)%b.length;}
 }
 static class Filter {
  double b0,b1,b2,a1,a2,z1,z2;
  Filter(double hz,boolean high){double w=2*Math.PI*hz/RATE,c=Math.cos(w),alpha=Math.sin(w)/Math.sqrt(2),a=1+alpha;
   b0=(high?(1+c):(1-c))/2/a;b1=(high?-(1+c):(1-c))/a;b2=b0;a1=-2*c/a;a2=(1-alpha)/a;}
  double next(double x){double y=b0*x+z1;z1=b1*x-a1*y+z2;z2=b2*x-a2*y;return y;}
 }
 static double[] features(short[] input,int start){
  int n=480;if(start<0||start+1920>input.length)return null;
  double[] x=new double[n],ac=new double[201];double mean=0;
  for(int i=0;i<n;i++){x[i]=input[start+i*4]/32768.;mean+=x[i]/n;}
  double sum=0;for(int i=0;i<n;i++){x[i]-=mean;sum+=x[i]*x[i];}
  if(sum/n<.000036)return null;
  for(int k=26;k<=200;k++){double s=0;for(int i=0;i<n-k;i++)s+=x[i]*x[i+k];ac[k]=s/sum;}
  double best=0;for(int k=27;k<200;k++)if(ac[k]>ac[k-1]&&ac[k]>=ac[k+1])best=Math.max(best,ac[k]);
  if(best<.5)return null;int lag=0;for(int k=27;k<200;k++)if(ac[k]>ac[k-1]&&ac[k]>=ac[k+1]&&ac[k]>=Math.max(.5,best*.88)){lag=k;break;}
  if(lag==0)return null;
  double[] energy={1e-9,1e-9,1e-9};
  for(int k=3;k<220;k++){double w=2*Math.PI*k/n,coeff=2*Math.cos(w),a=0,b=0;for(int i=0;i<n;i++){double c=x[i]*(.5-.5*Math.cos(2*Math.PI*i/(n-1)))+coeff*a-b;b=a;a=c;}double e=a*a+b*b-coeff*a*b;energy[k<14?0:k<72?1:2]+=e;}
  return new double[]{12*Math.log(12000./lag/100)/Math.log(2),10*Math.log10(energy[0]/energy[1]),10*Math.log10(energy[2]/energy[1])};
 }
 static short[] apply(short[] input,JSONObject p){
  double[] v=DEF.clone();for(int i=0;i<v.length;i++){double x=p.optDouble(KEYS[i],v[i]);if(Double.isFinite(x))v[i]=clamp(x,MIN[i],MAX[i]);}
  short[] out=new short[input.length];Ring pitch=new Ring(),chorus=new Ring(),echo=new Ring();Ring[] rooms={new Ring(),new Ring(),new Ring()};int[] delays={2064,3216,4272};
  Filter low=new Filter(220,false),high=new Filter(2600,true),tone=new Filter(900,false);
  double phase=0,gate=1,ratio=Math.pow(2,v[0]/12),bass=Math.pow(10,v[2]/20)-1,treble=Math.pow(10,v[3]/20)-1,res=Math.pow(10,v[1]/30)-1,gain=Math.pow(10,v[4]/20),comp=v[6]/100,drive=v[7]/100,robot=v[8]/100,c=v[10]/100,e=v[11]/100,r=v[13]/100,wet=v[14]/100,target=1;
  double[] base=null,correction={0,0,0};double spread=3;
  for(int i=0;i<input.length;i++){
   if(v[15]>0&&i%1920==0&&i>=1920){double[] f=features(input,i-1920);if(f!=null){if(base==null)base=f.clone();else{spread=.98*spread+.02*Math.abs(f[0]-base[0])*1.25;for(int q=0;q<3;q++)base[q]=.98*base[q]+.02*f[q];}double[] aim={12*Math.log(v[16]/100)/Math.log(2)+(f[0]-base[0])*v[20]/100*clamp(v[19]/Math.max(1,spread),.5,2)-f[0],v[17]-base[1]-.25*(f[1]-base[1]),v[18]-base[2]-.25*(f[2]-base[2])};for(int q=0;q<3;q++)correction[q]+=.18*(clamp(aim[q],q==0?-12:-10,q==0?12:10)-correction[q]);double s=v[15]/100;ratio=Math.pow(2,clamp(v[0]+correction[0]*s,-12,12)/12);bass=Math.pow(10,clamp(v[2]+correction[1]*s,-12,12)/20)-1;treble=Math.pow(10,clamp(v[3]+correction[2]*s,-12,12)/20)-1;}}
   if(i%480==0){double sum=0;int end=Math.min(i+480,input.length);for(int j=i;j<end;j++){double s=input[j]/32768.;sum+=s*s;}target=20*Math.log10(Math.sqrt(sum/(end-i)+1e-12))>v[5]?1:0;}
   double dry=input[i]/32768.,x=dry;pitch.push(dry);
   if(Math.abs(ratio-1)>.0006){x=0;for(int j=0;j<2;j++){double ph=(phase+j*.5)%1;double a=Math.sin(Math.PI*ph);x+=pitch.read(33+ph*1920)*a*a;}phase+=(1-ratio)/1920;phase-=Math.floor(phase);}
   double l=low.next(x),h=high.next(x),t=tone.next(x);
   x=x+l*bass+h*treble;x+=(x-t)*res;
   gate=target+(gate-target)*Math.exp(-1/(RATE*(target==1?.008:.08)));x*=gate;
   x=x*(1-comp)+Math.tanh(x*3)/2*comp;x=x*(1-drive)+Math.tanh(x*(1+drive*12))*drive;
   double time=i/(double)RATE;x=x*(1-robot)+x*Math.sin(2*Math.PI*v[9]*time)*robot;
   double d=chorus.read(1100+300*Math.sin(2*Math.PI*.35*time));chorus.push(x);x=x*(1-.35*c)+d*.5*c;
   d=echo.read((int)(v[12]*RATE/1000));echo.push(x+d*.35*e);x+=d*e*.65;
   double room=0;for(int j=0;j<3;j++){double tail=rooms[j].read(delays[j]);rooms[j].push(x+tail*.48*r);room+=tail/3;}x+=room*r*.85;
   out[i]=(short)Math.round(clamp((dry*(1-wet)+x*wet)*gain,-.98,.98)*32767);
  }return out;
 }
}
