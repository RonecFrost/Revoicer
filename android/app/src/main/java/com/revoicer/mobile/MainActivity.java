package com.revoicer.mobile;
import android.Manifest;
import android.app.*;
import android.os.*;
import android.content.pm.PackageManager;
import android.media.*;
import android.graphics.Color;
import android.text.InputType;
import android.view.View;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;

public class MainActivity extends Activity {
 final ExecutorService worker=Executors.newSingleThreadExecutor();
 final LinkedHashMap<String,JSONObject> built=Voice.presets(), custom=new LinkedHashMap<>(), remote=new LinkedHashMap<>();
 JSONObject params=Voice.defaults(); SeekBar[] bars=new SeekBar[Voice.KEYS.length]; TextView[] values=new TextView[Voice.KEYS.length];
 LinearLayout body; Spinner presets,pcPresets; EditText host,token,name; TextView status;
 Button record,play,original; volatile boolean recording=false, destroyed=false; volatile AudioTrack track; volatile short[] clip;
 boolean updating=false; int bg=0xff151821,fg=0xffe5e8ef;
 @Override public void onCreate(Bundle state){super.onCreate(state);getWindow().setStatusBarColor(bg);getWindow().setNavigationBarColor(bg);
  try{JSONObject saved=new JSONObject(getPreferences(0).getString("presets","{}"));Iterator<String> it=saved.keys();while(it.hasNext()){String k=it.next();JSONObject p=saved.optJSONObject(k);if(p!=null&&!built.containsKey(k))custom.put(k,p);}}catch(Exception ignored){}
  ScrollView scroll=new ScrollView(this);scroll.setFillViewport(true);body=new LinearLayout(this);body.setOrientation(1);body.setPadding(20,16,20,24);body.setBackgroundColor(bg);scroll.addView(body);setContentView(scroll);
  title("REVOICER");line("Mobile voice workshop / v0.1");title("Record & audition");
  record=button("Record voice",()->toggleRecord());play=button("Play processed",()->audition(true));original=button("Play original",()->audition(false));
  button("Stop playback",()->stopPlayback());status=line("Record up to 30 seconds. Audio stays on this phone.");
  title("NPC presets");presets=new Spinner(this);body.addView(presets);refreshPresets();
  presets.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){public void onNothingSelected(AdapterView<?> p){}public void onItemSelected(AdapterView<?> p,View v,int i,long id){String k=(String)p.getItemAtPosition(i);if(!updating)load(custom.containsKey(k)?custom.get(k):built.get(k));}});
  name=edit("Preset name","");button("Save current preset",()->save());button("Delete selected custom preset",()->{String k=(String)presets.getSelectedItem();if(custom.remove(k)!=null){persist();refreshPresets();}else show("Built-in preset cannot be deleted.");});
  button("Reset controls",()->load(Voice.defaults()));
  title("Voice effects");
  for(int i=0;i<Voice.KEYS.length;i++){final int j=i;values[i]=line(Voice.LABELS[i]);SeekBar s=new SeekBar(this);bars[i]=s;s.setMax((int)Math.round((Voice.MAX[i]-Voice.MIN[i])/Voice.STEP[i]));body.addView(s);
   s.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener(){public void onStartTrackingTouch(SeekBar b){}public void onStopTrackingTouch(SeekBar b){}public void onProgressChanged(SeekBar b,int p,boolean user){double v=Voice.MIN[j]+p*Voice.STEP[j];values[j].setText(Voice.LABELS[j]+": "+v);if(user&&!updating)Voice.put(params,Voice.KEYS[j],v);}});}
  load(params);
  title("Desktop remote / trusted Wi-Fi only");line("Start Phone remote on your PC. Enter the displayed address and session token. No audio is uploaded.");
  host=edit("PC address (e.g. 192.168.1.10:8765)",getPreferences(0).getString("host",""));token=edit("Session token","");token.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
  button("Connect / refresh PC presets",()->request("GET","/presets",null,()->{}));
  pcPresets=new Spinner(this);body.addView(pcPresets);
  button("Activate selected PC preset",()->{Object k=pcPresets.getSelectedItem();if(k==null){show("Connect first");return;}JSONObject p=new JSONObject();Voice.put(p,"name",k.toString());request("POST","/activate",p,()->{});});
  button("Apply current sliders to PC",()->request("POST","/apply",copy(params),()->{}));
  button("Upload current preset to PC",()->{String k=name.getText().toString().trim();if(k.isEmpty()){show("Enter a preset name first");return;}JSONObject p=new JSONObject();Voice.put(p,"name",k);Voice.put(p,"params",copy(params));request("POST","/upload",p,()->{});});
  button("Copy selected PC preset into editor",()->{Object k=pcPresets.getSelectedItem();if(k!=null&&remote.containsKey(k.toString())){load(remote.get(k.toString()));name.setText(k.toString());}});
  button("Desktop natural voice bypass",()->request("POST","/bypass",new JSONObject(),()->{}));
 }
 JSONObject copy(JSONObject p){try{return new JSONObject(p.toString());}catch(Exception e){return Voice.defaults();}}
 void title(String s){TextView t=line(s);t.setTextSize(23);t.setPadding(0,18,0,6);}
 TextView line(String s){TextView t=new TextView(this);t.setTextColor(fg);t.setTextSize(15);t.setText(s);t.setPadding(0,5,0,5);body.addView(t);return t;}
 EditText edit(String hint,String v){EditText e=new EditText(this);e.setSingleLine(true);e.setHint(hint);e.setText(v);body.addView(e);return e;}
 Button button(String text,Runnable r){Button b=new Button(this);b.setAllCaps(false);b.setText(text);body.addView(b);b.setOnClickListener(v->r.run());return b;}
 void show(String s){if(!destroyed){status.setText(s);Toast.makeText(this,s,Toast.LENGTH_SHORT).show();}}
 void load(JSONObject p){if(p==null)return;updating=true;params=Voice.defaults();for(int i=0;i<bars.length;i++){double v=Voice.clamp(p.optDouble(Voice.KEYS[i],Voice.DEF[i]),Voice.MIN[i],Voice.MAX[i]);Voice.put(params,Voice.KEYS[i],v);if(bars[i]!=null){bars[i].setProgress((int)Math.round((v-Voice.MIN[i])/Voice.STEP[i]));values[i].setText(Voice.LABELS[i]+": "+v);}}updating=false;}
 void refreshPresets(){ArrayList<String> keys=new ArrayList<>(built.keySet());keys.addAll(custom.keySet());ArrayAdapter<String> a=new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,keys);presets.setAdapter(a);}
 void persist(){JSONObject o=new JSONObject();for(String k:custom.keySet())Voice.put(o,k,custom.get(k));getPreferences(0).edit().putString("presets",o.toString()).apply();}
 void save(){String k=name.getText().toString().trim();if(k.isEmpty()||built.containsKey(k)){show("Enter a unique custom name.");return;}if(custom.containsKey(k)){new AlertDialog.Builder(this).setMessage("Replace "+k+"?").setPositiveButton("Replace",(d,w)->saveNow(k)).setNegativeButton("Cancel",null).show();}else saveNow(k);}
 void saveNow(String k){custom.put(k,copy(params));persist();refreshPresets();presets.setSelection(built.size()+new ArrayList<>(custom.keySet()).indexOf(k));show("Saved "+k);}
 void toggleRecord(){if(recording){recording=false;record.setEnabled(false);return;}if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO},1);return;}stopPlayback();recording=true;record.setText("Stop recording");play.setEnabled(false);original.setEnabled(false);status.setText("Recording...");worker.execute(()->{
  AudioRecord ar=null;short[] data=new short[Voice.RATE*30];int count=0;String error=null;
  try{int min=AudioRecord.getMinBufferSize(Voice.RATE,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT);if(min<=0)throw new IOException("48 kHz microphone unavailable");ar=new AudioRecord(MediaRecorder.AudioSource.MIC,Voice.RATE,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT,Math.max(min,3840));ar.startRecording();
   while(recording&&!destroyed&&count<data.length){int n=ar.read(data,count,Math.min(960,data.length-count));if(n<0)throw new IOException("Microphone error "+n);count+=n;}if(count>0)clip=Arrays.copyOf(data,count);
  }catch(Exception e){error=e.getMessage();}finally{if(ar!=null){try{ar.stop();}catch(Exception ignored){}ar.release();}recording=false;}
  final String msg=error==null?"Recorded "+String.format(Locale.US,"%.1f",count/(double)Voice.RATE)+" seconds.":error;runOnUiThread(()->{if(destroyed)return;record.setText("Record voice");record.setEnabled(true);play.setEnabled(true);original.setEnabled(true);show(msg);});
 });}
 @Override public void onRequestPermissionsResult(int r,String[] p,int[] results){super.onRequestPermissionsResult(r,p,results);if(r==1&&results.length>0&&results[0]==PackageManager.PERMISSION_GRANTED)toggleRecord();}
 volatile int playbackGeneration=0;
 void stopPlayback(){playbackGeneration++;AudioTrack t=track;if(t!=null){try{t.pause();t.flush();}catch(Exception ignored){}}}
 void audition(boolean effects){if(recording||clip==null){show("Record a voice sample first.");return;}stopPlayback();int gen=playbackGeneration;short[] dry=clip;JSONObject p=copy(params);status.setText(effects?"Rendering voice...":"Playing original...");
 worker.execute(()->{AudioTrack t=null;try{short[] samples=effects?Voice.apply(dry,p):dry;if(gen!=playbackGeneration||destroyed)return;
  int min=AudioTrack.getMinBufferSize(Voice.RATE,AudioFormat.CHANNEL_OUT_MONO,AudioFormat.ENCODING_PCM_16BIT);t=new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()).setAudioFormat(new AudioFormat.Builder().setSampleRate(Voice.RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build()).setBufferSizeInBytes(Math.max(min,3840)).setTransferMode(AudioTrack.MODE_STREAM).build();track=t;t.play();
  for(int i=0;i<samples.length&&gen==playbackGeneration&&!destroyed;){int n=t.write(samples,i,Math.min(960,samples.length-i));if(n<=0)break;i+=n;}if(gen==playbackGeneration)Thread.sleep(120);
 }catch(Exception e){runOnUiThread(()->show("Playback: "+e.getMessage()));}finally{if(t!=null){try{t.stop();}catch(Exception ignored){}t.release();}track=null;runOnUiThread(()->{if(gen==playbackGeneration&&!destroyed)status.setText("Ready to audition again.");});}});}
 void request(String method,String path,JSONObject payload,Runnable done){String addr=host.getText().toString().trim(),secret=token.getText().toString().trim();
  if(!addr.matches("(10\\.[0-9.]+|192\\.168\\.[0-9.]+|172\\.(1[6-9]|2[0-9]|3[01])\\.[0-9.]+)(:[0-9]{1,5})?")||secret.length()<16){show("Enter a private IPv4 address and the PC session token.");return;}
  if(!addr.contains(":"))addr+=":8765";final String base="http://"+addr;getPreferences(0).edit().putString("host",host.getText().toString().trim()).apply();
  new Thread(()->{HttpURLConnection c=null;try{c=(HttpURLConnection)new URL(base+path).openConnection();c.setInstanceFollowRedirects(false);c.setConnectTimeout(4000);c.setReadTimeout(4000);c.setRequestMethod(method);c.setRequestProperty("Authorization","Bearer "+secret);
   if(payload!=null){c.setDoOutput(true);c.setRequestProperty("Content-Type","application/json");try(OutputStream os=c.getOutputStream()){os.write(payload.toString().getBytes(StandardCharsets.UTF_8));}}
   int code=c.getResponseCode();if(code!=200)throw new IOException("PC returned "+code);ByteArrayOutputStream b=new ByteArrayOutputStream();try(InputStream in=c.getInputStream()){byte[] buf=new byte[4096];int n;while((n=in.read(buf))!=-1){b.write(buf,0,n);if(b.size()>1048576)throw new IOException("Response too large");}}
   JSONObject response=new JSONObject(b.toString("UTF-8"));runOnUiThread(()->{if(destroyed)return;JSONObject list=response.optJSONObject("presets");if(list!=null){remote.clear();Iterator<String> it=list.keys();while(it.hasNext()){String k=it.next();remote.put(k,list.optJSONObject(k));}pcPresets.setAdapter(new ArrayAdapter<>(this,android.R.layout.simple_spinner_dropdown_item,new ArrayList<>(remote.keySet())));}show(response.optString("message","PC connected"));done.run();});
  }catch(Exception e){runOnUiThread(()->show("Remote: "+e.getMessage()));}finally{if(c!=null)c.disconnect();}}).start();
 }
 @Override protected void onStop(){recording=false;stopPlayback();super.onStop();}
 @Override protected void onDestroy(){destroyed=true;recording=false;stopPlayback();worker.shutdownNow();super.onDestroy();}
}
