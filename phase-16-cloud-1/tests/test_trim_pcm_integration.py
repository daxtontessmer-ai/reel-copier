import sys, os, tempfile, pathlib, json, subprocess, threading, urllib.request, urllib.error, time

root=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import envguard  # noqa: E402  (OpenCV 5 Pythons such as venv-rc16 segfault: re-run under setup_env.sh's)
envguard.reexec_if_needed(__file__)
sys.path.insert(0,str(root))
from remake import server
from http.server import ThreadingHTTPServer

with tempfile.TemporaryDirectory(prefix='trim-pcm-test-') as temp:
 d=pathlib.Path(temp)/'test';d.mkdir();source=d/'source.mov'
 subprocess.run(['ffmpeg','-v','error','-y','-f','lavfi','-i','testsrc2=size=160x284:rate=15:duration=8','-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=8','-c:v','libx264','-preset','ultrafast','-pix_fmt','yuv420p','-c:a','pcm_s16be',str(source)],check=True)
 t=dict(id='test',name='Isolated PCM trim test',reference=str(source),w=160,h=284,fps=15,fps_num=15,fps_den=1,n_frames=90,duration=6,audio={'use_original':False},slots=[dict(id=i+1,index=i,start=i*45,end=(i+1)*45,fill=None,speed=[{'t':0,'rate':1}]) for i in range(2)])
 (d/'template.json').write_text(json.dumps(t));srv=ThreadingHTTPServer(('127.0.0.1',0),server.make_handler(temp));threading.Thread(target=srv.serve_forever,daemon=True).start();base='http://127.0.0.1:'+str(srv.server_port)
 def req(path,method='GET',data=None,headers={}):
  if isinstance(data,dict):data=json.dumps(data).encode()
  response=urllib.request.urlopen(urllib.request.Request(base+path,data=data,method=method,headers=headers),timeout=60)
  return json.load(response)
 try:
  req('/api/t/test/upload?kind=media','POST',source.read_bytes(),{'X-Filename':'sony-pcm.mov'})
  t=req('/api/t/test');p='media/'+t['media_files'][0];preview=d/'browser-previews'/(pathlib.Path(p).name+'.mp4')
  for _ in range(600):   # the upload returns at once; the preview is made in the background (server.PREVIEW_Q)
   if preview.exists():break
   time.sleep(0.1)
  assert source.exists() and preview.exists()
  streams=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',str(preview)]))['streams']
  assert next(s for s in streams if s['codec_type']=='audio')['codec_name']=='aac'
  request=urllib.request.Request(base+'/files/test/browser-previews/'+preview.name,headers={'Range':'bytes=0-127'})
  with urllib.request.urlopen(request,timeout=10) as response:
   assert response.status==206 and len(response.read())==128 and response.headers['Accept-Ranges']=='bytes'
  for s,at in zip(t['slots'],[1,4]):s['fill']={'path':p,'in':at,'pretimed':True}
  t['audio']['swap']=p
  req('/api/t/test','PUT',t);saved=req('/api/t/test');assert [s['fill']['in'] for s in saved['slots']]==[1,4]
  job=req('/api/t/test/render','POST')['job'];deadline=time.time()+90
  while time.time()<deadline:
   j=req('/api/job/'+job)
   if j['state']!='running':break
   time.sleep(.25)
  assert j['state']=='done',j
  out=d/req('/api/t/test')['last_render'];probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(out)]));v=next(s for s in probe['streams'] if s['codec_type']=='video');a=next(s for s in probe['streams'] if s['codec_type']=='audio')
  assert int(v['nb_frames'])==90,v
  assert abs(float(probe['format']['duration'])-6)<0.08,probe['format']
  assert a['codec_name']=='aac',a
  levels=subprocess.check_output(['ffmpeg','-nostdin','-i',str(out),'-af','volumedetect','-f','null','-'],stderr=subprocess.STDOUT).decode('utf-8','replace')
  assert 'mean_volume: -inf' not in levels,levels
  print('PASS: PCM upload preserved; automatic H.264/AAC preview served byte ranges; trim saved; render is 90 frames / 6s with audible AAC audio.')
 finally:srv.shutdown();srv.server_close()
