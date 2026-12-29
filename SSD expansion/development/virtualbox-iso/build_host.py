"""Build x86_64 Linux payload in one disposable QEMU session, without SPICE."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import hashlib,json,os,re,secrets,selectors,subprocess,threading,time,urllib.parse,urllib.request,uuid
BASE=Path(__file__).resolve().parent;TOOL=BASE.parents[1];TOKEN=secrets.token_urlsafe(24)
SOURCES={n:TOOL/n for n in ['backup.py','backup_destinations.py','backup_nbd.py','restore.py','restore_preflight.py','restore_prepare.py','qnx_restore.sh','maintenance image build tool/build_maintenance.py','maintenance image build tool/bootloader.S','maintenance image build tool/bootloader.bin']}
SOURCES['qnx6-active-superblock.patch']=TOOL/'development/qnx6-active-superblock.patch'
SOURCES.update({'vboxsf-noreplace.patch':BASE/'vboxsf-noreplace.patch','appliance.py':TOOL/'development/alpine-prototype/appliance.py','build_guest.py':BASE/'build_guest.py','init-live.sh':BASE/'init-live.sh'})
OUTPUTS={'rootfs.squashfs','initramfs-live.gz','vmlinuz-lts','build-report.json','qnx6-source-provenance.json'}
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_GET(self):
  path=urllib.parse.unquote(self.path)
  prefix='/'+TOKEN+'/'
  if not path.startswith(prefix):self.send_error(404);return
  name=path[len(prefix):]
  if name=='health':
   data=b'PX build bridge ready\n';self.send_response(200);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);return
  if name in SOURCES:local=SOURCES[name]
  else:
   if re.fullmatch(r'apk/(main|community)/x86_64/[A-Za-z0-9_.+~-]+',name):remote='https://dl-cdn.alpinelinux.org/alpine/v3.24/'+name[4:]
   elif re.fullmatch(r'(?:qnx6|vboxsf)-manifest/[0-9.]+',name):remote='https://api.github.com/repos/gregkh/linux/contents/fs/'+name.split('-')[0]+'?ref=v'+name.split('/')[1]
   elif re.fullmatch(r'(?:qnx6|vboxsf)/[0-9.]+/[A-Za-z0-9_.]+',name):
    module,version,filename=name.split('/');remote='https://raw.githubusercontent.com/gregkh/linux/v'+version+'/fs/'+module+'/'+filename
   else:self.send_error(404);print('Unexpected fetch',name,flush=True);return
   local=BASE/'download-cache'/name
   if not local.is_file():
    local.parent.mkdir(parents=True,exist_ok=True)
    try:
     req=urllib.request.Request(remote,headers={'User-Agent':'px-restore-iso-builder'})
     data=urllib.request.urlopen(req,timeout=60).read()
     temp=local.with_name(local.name+'.'+uuid.uuid4().hex);temp.write_bytes(data);temp.replace(local)
     print('Cached',name,len(data),flush=True)
    except Exception as e:self.send_error(502,str(e));print('Download failed',name,str(e),flush=True);return
  if not local.is_file():self.send_error(404);return
  self.send_response(200);self.send_header('Content-Length',str(local.stat().st_size));self.end_headers()
  with local.open('rb') as f:
   for b in iter(lambda:f.read(1024*1024),b''):self.wfile.write(b)
 def do_PUT(self):
  prefix='/'+TOKEN+'/';name=self.path.removeprefix(prefix)
  if self.path!=prefix+name or name not in OUTPUTS:self.send_error(404);return
  size=int(self.headers.get('Content-Length','0'))
  if not 0<size<350_000_000:self.send_error(413);return
  path=BASE/name
  if path.exists():self.send_error(409);return
  remain=size;digest=hashlib.sha256()
  with path.open('xb') as f:
   while remain:
    b=self.rfile.read(min(remain,1024*1024))
    if not b:raise EOFError('Incomplete upload')
    f.write(b);digest.update(b);remain-=len(b)
  self.send_response(201);self.end_headers();self.wfile.write(digest.hexdigest().encode())
  print('Received',name,size,flush=True)
class Console:
 def __init__(self,p,log):
  self.p=p;self.log=log;self.buffer=b'';self.selector=selectors.DefaultSelector();self.selector.register(p.stdout,selectors.EVENT_READ)
 def send(self,s):self.p.stdin.write(s.encode()+b'\n');self.p.stdin.flush()
 def expect(self,pattern,timeout=180):
  regex=re.compile(pattern,re.M);deadline=time.monotonic()+timeout
  while True:
   m=regex.search(self.buffer)
   if m:self.buffer=self.buffer[m.end():];return m
   if self.p.poll() is not None:raise RuntimeError('Builder guest exited')
   if time.monotonic()>deadline:raise RuntimeError('Timeout '+repr(pattern))
   for key,_ in self.selector.select(.25):
    data=os.read(key.fd,65536)
    if not data:raise RuntimeError('Builder console closed')
    self.log.write(data);self.log.flush();self.buffer=(self.buffer+data.replace(b'\r',b''))[-4000000:]
 def command(self,cmd,timeout=180):
  tag='PX_HOST_'+uuid.uuid4().hex;self.send(cmd+'; echo '+tag+':$?')
  m=self.expect(tag.encode()+rb':([0-9]+)\n',timeout)
  output=m.string[:m.start()].decode(errors='replace')
  if m[1]!=b'0':raise RuntimeError('Command failed: '+cmd+'\n'+output[-2000:])
  return output

def main():
 server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
 url=f'http://10.0.2.2:{server.server_port}/{TOKEN}/';(BASE/'build-endpoint.json').write_text(json.dumps({'url':url})+'\n')
 disk=BASE/'direct-build-work-x86-rng.raw'
 if disk.exists():raise RuntimeError('Work disk already exists; preserve previous evidence')
 with disk.open('xb') as f:f.truncate(8*1024**3)
 cmd=['/opt/homebrew/bin/qemu-system-x86_64','-machine','pc','-accel','tcg,thread=multi','-cpu','max','-smp','2','-m','2048','-display','none','-vga','none','-monitor','none','-serial','stdio','-kernel',str(BASE/'upstream-boot/vmlinuz-virt'),'-initrd',str(BASE/'upstream-boot/initramfs-virt'),'-append','console=ttyS0,115200 modules=loop,squashfs,sd-mod,usb-storage quiet','-drive',f'file={BASE}/alpine-virt-3.24.4-x86_64.iso,if=ide,index=2,media=cdrom,format=raw,readonly=on','-drive',f'file={disk},if=none,id=work,format=raw','-device','virtio-blk-pci,drive=work,serial=PXISOBUILDONLY','-object','rng-random,id=rng0,filename=/dev/urandom','-device','virtio-rng-pci,rng=rng0','-nic','user,model=virtio-net-pci','-qmp','unix:'+str(BASE/'builder.qmp')+',server=on,wait=off']
 (BASE/'direct-builder-command.json').write_text(json.dumps(cmd,indent=2)+'\n')
 p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT);(BASE/'direct-builder-pid').write_text(str(p.pid))
 with (BASE/'direct-builder-console.log').open('wb') as log:
  c=Console(p,log)
  try:
   c.expect(rb'login: ',300);c.send('root');c.expect(rb'# ')
   c.command("stty -echo; export PS1='PX# '")
   print(c.command('uname -a; modprobe virtio_rng; cat /proc/sys/kernel/random/entropy_avail'),flush=True)
   c.command('ip link set eth0 up; udhcpc -i eth0 -n -q -t 10',120)
   print(c.command('wget -T 10 -q -O - '+url+'health',30),flush=True)
   c.command('echo '+url+'apk/main > /etc/apk/repositories; echo '+url+'apk/community >> /etc/apk/repositories')
   print(c.command('apk add --no-cache python3 e2fsprogs squashfs-tools cpio util-linux',300),flush=True)
   print('x86 builder prerequisites installed.',flush=True)
   c.command('wget -q -O /tmp/build_guest.py '+url+'build_guest.py',30)
   print(c.command('python3 /tmp/build_guest.py '+url,2400),flush=True)
   (BASE/'direct-builder-status.json').write_text(json.dumps({'status':'PASS','build':'Native x86_64 Linux guest with plain QEMU stdio'},indent=2)+'\n')
   c.send('poweroff');p.wait(timeout=60)
  except Exception as e:
   print('Stopped for diagnosis:',str(e),flush=True);(BASE/'direct-builder-status.json').write_text(json.dumps({'status':'FAIL','error':str(e)},indent=2)+'\n')
   c.send('\x03')
   while not (BASE/'close-direct-builder').exists() and p.poll() is None:
    request=BASE/'builder-command.json'
    if request.exists():
     item=json.loads(request.read_text());request.rename(BASE/('builder-command-'+uuid.uuid4().hex+'.json'))
     try:result={'status':'PASS','output':c.command(item['command'],item.get('timeout',300))}
     except Exception as error:result={'status':'FAIL','error':str(error)}
     (BASE/'builder-command-result.json').write_text(json.dumps(result,indent=2)+'\n')
    time.sleep(.2)
  finally:
   if p.poll() is None:
    p.terminate()
    try:p.wait(timeout=10)
    except subprocess.TimeoutExpired:p.kill();p.wait()
   server.shutdown();server.server_close()
if __name__=='__main__':main()
