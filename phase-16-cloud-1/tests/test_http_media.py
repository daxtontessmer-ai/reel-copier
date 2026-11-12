import ast,http.client,json,mimetypes,os,re,sys,tempfile,threading
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

def check(source):
 tree=ast.parse(Path(source).read_text());methods=[n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name in ('_file','_send')]
 module=ast.Module(body=methods,type_ignores=[]);scope=dict(os=os,re=re,mimetypes=mimetypes,json=json);exec(compile(module,source,'exec'),scope)
 errors=[]
 class Handler(BaseHTTPRequestHandler):
  _file=scope['_file'];_send=scope['_send']
  def log_message(self,*args):pass
  def do_GET(self):self._file(self.server.payload)
 class Server(ThreadingHTTPServer):
  daemon_threads=True
  def handle_error(self,*args):errors.append('request handler crashed')
 with tempfile.TemporaryDirectory() as directory:
  path=Path(directory)/'clip.mp4';path.write_bytes(b'0123456789')
  srv=Server(('127.0.0.1',0),Handler);srv.payload=str(path)
  threading.Thread(target=srv.serve_forever,daemon=True).start();failed=[]
  cases=[('full',None,200,b'0123456789'),('normal','bytes=2-5',206,b'2345'),('suffix','bytes=-3',206,b'789'),('oversized end','bytes=2-999',206,b'23456789'),('past EOF','bytes=20-',416,b''),('reversed','bytes=8-2',416,b''),('malformed','bytes=abc-def',200,b'0123456789'),('multiple','bytes=0-1,4-5',200,b'0123456789'),('zero suffix','bytes=-0',416,b'')]
  for label,rng,status,body in cases:
   c=http.client.HTTPConnection('127.0.0.1',srv.server_port,timeout=2)
   try:
    c.request('GET','/',headers={'Range':rng} if rng else {});r=c.getresponse();actual=r.read();assert (r.status,actual)==(status,body),(r.status,actual)
    if status==416:assert r.getheader('Content-Range')=='bytes */10'
    print('PASS',label)
   except Exception as e:failed.append(label);print('FAIL',label,type(e).__name__,str(e)[:100])
   finally:c.close()
  for label,rng,status in [('empty full',None,200),('empty range','bytes=0-',416)]:
   path.write_bytes(b'');c=http.client.HTTPConnection('127.0.0.1',srv.server_port,timeout=2)
   try:
    c.request('GET','/',headers={'Range':rng} if rng else {});r=c.getresponse();assert r.status==status and r.read()==b''
    if status==416:assert r.getheader('Content-Range')=='bytes */0'
    print('PASS',label)
   except Exception as e:failed.append(label);print('FAIL',label,str(e))
   finally:c.close()
  srv.shutdown();srv.server_close()
  handle=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=='handle')
  for exc in [BrokenPipeError,ConnectionResetError]:
   class Parent:
    def handle(self):raise exc()
   child=ast.ClassDef(name='Child',bases=[ast.Name(id='Parent',ctx=ast.Load())],keywords=[],body=[handle],decorator_list=[])
   m=ast.fix_missing_locations(ast.Module(body=[child],type_ignores=[]));namespace={'Parent':Parent};exec(compile(m,source,'exec'),namespace)
   try:namespace['Child']().handle();print('PASS',exc.__name__)
   except Exception as e:failed.append(exc.__name__);print('FAIL',exc.__name__)

  print(f'RESULT {len(cases)+4-len(failed)}/{len(cases)+4}; handler crashes: {len(errors)}')
  return bool(failed)
if __name__=='__main__':sys.exit(check(sys.argv[1] if len(sys.argv)>1 else str(Path(__file__).resolve().parents[1]/'remake/server.py')))
