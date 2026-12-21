"""QEMU guest agent client for disposable build guests."""
import base64, json, socket, time
class Agent:
 def __init__(self,path):
  self.s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.s.settimeout(120);self.s.connect(str(path));self.f=self.s.makefile('rwb',buffering=0)
 def call(self,execute,arguments=None):
  request={'execute':execute}
  if arguments is not None:request['arguments']=arguments
  self.f.write(json.dumps(request).encode()+b'\n')
  while True:
   response=json.loads(self.f.readline())
   if 'error' in response:raise RuntimeError(str(response['error']))
   if 'return' in response:return response['return']
 def python(self,code,timeout=600):
  pid=self.call('guest-exec',{'path':'/usr/bin/python3','arg':['-c',code],'capture-output':True})['pid'];end=time.monotonic()+timeout
  while time.monotonic()<end:
   status=self.call('guest-exec-status',{'pid':pid})
   if status['exited']:
    stdout=base64.b64decode(status.get('out-data','')).decode(errors='replace');stderr=base64.b64decode(status.get('err-data','')).decode(errors='replace')
    if status.get('exitcode',1)!=0:raise RuntimeError(stdout+'\n'+stderr)
    return stdout
   time.sleep(.25)
  raise RuntimeError('Guest command timed out')
