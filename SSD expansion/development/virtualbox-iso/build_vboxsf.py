"""Build the exact-kernel x86 VBox shared-folder module with exclusive rename.

Developer-only disposable guest, signed cached Alpine packages. No owner disks.
"""
from pathlib import Path
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
import base64,functools,hashlib,json,shutil,subprocess,sys,threading,time,urllib.request
BASE=Path(__file__).resolve().parent;ROOT=BASE.parents[1]
sys.path.insert(0,str(BASE))
from guest_agent import Agent

def main():
 work=BASE/'vboxsf-noreplace-build';work.mkdir()
 kernel=json.loads((BASE/'build-report.json').read_text())['kernel'];version=kernel.split('-')[0]
 source=work/'source';source.mkdir();provenance={}
 entries=json.load(urllib.request.urlopen('https://api.github.com/repos/gregkh/linux/contents/fs/vboxsf?ref=v'+version))
 for entry in entries:
  if entry['type']!='file':continue
  data=urllib.request.urlopen(entry['download_url']).read();(source/entry['name']).write_bytes(data)
  provenance[entry['name']]={'url':entry['download_url'],'sha256':hashlib.sha256(data).hexdigest()}
 p=source/'dir.c';old=p.read_text();new=old.replace('if (flags)\n\t\treturn -EINVAL;', 'if (flags & ~RENAME_NOREPLACE)\n\t\treturn -EINVAL;\n\tif (flags & RENAME_NOREPLACE)\n\t\tshfl_flags &= ~SHFL_RENAME_REPLACE_IF_EXISTS;')
 assert new!=old and new.count('flags & ~RENAME_NOREPLACE')==1
 p.write_text(new)
 import difflib
 (BASE/'vboxsf-noreplace.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='a/fs/vboxsf/dir.c',tofile='b/fs/vboxsf/dir.c')))
 p=source/'Makefile';p.write_text(p.read_text().replace('obj-$(CONFIG_VBOXSF_FS)','obj-m'))
 (work/'apk').symlink_to(BASE/'download-cache/apk',target_is_directory=True)
 handler=functools.partial(SimpleHTTPRequestHandler,directory=str(work))
 server=ThreadingHTTPServer(('127.0.0.1',0),handler);threading.Thread(target=server.serve_forever,daemon=True).start()
 sock=work/'agent.sock'
 cmd=['qemu-system-x86_64','-machine','pc','-accel','tcg,thread=multi','-cpu','max','-smp','2','-m','3072','-display','none','-vga','std','-serial','stdio','-monitor','none','-drive',f'file={BASE}/prophet-x-restore-x86_64.iso,if=ide,index=2,media=cdrom,format=raw,readonly=on','-boot','d','-nic','user,model=virtio-net-pci','-fsdev',f'local,id=build,path={source},security_model=none,readonly=on','-device','virtio-9p-pci,fsdev=build,mount_tag=BuildSource','-device','virtio-serial-pci','-chardev',f'socket,id=qga,path={sock},server=on,wait=off','-device','virtserialport,chardev=qga,name=org.qemu.guest_agent.0','-object','rng-random,id=rng0,filename=/dev/urandom','-device','virtio-rng-pci,rng=rng0']
 (work/'command.json').write_text(json.dumps(cmd,indent=2)+'\n')
 with (work/'console.log').open('wb') as log:
  process=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=log,stderr=subprocess.STDOUT)
  try:
   deadline=time.monotonic()+180
   while 'Starting QEMU Guest Agent' not in (work/'console.log').read_text(errors='replace'):
    if process.poll() is not None or time.monotonic()>deadline:raise RuntimeError('Builder guest boot failed')
    time.sleep(.2)
   agent=Agent(sock);agent.call('guest-sync',{'id':42766})
   code="""import subprocess,json
from pathlib import Path
print(subprocess.check_output(['uname','-r'],text=True))
print('CMDLINE',Path('/proc/cmdline').read_text())
print('DISPLAY',[(str(p),p.read_text()) for p in Path('/sys/class/graphics').glob('fb*/*') if p.name in ('name','virtual_size','modes')])
subprocess.run(['ip','link','set','eth0','up'],check=True)
subprocess.run(['udhcpc','-i','eth0','-n','-q','-t','10'],check=True)
Path('/etc/apk/repositories').write_text(REPOS)
subprocess.run(['apk','add','--no-cache','--virtual','.px-vboxsf-build','build-base','linux-virt-dev'],check=True)
subprocess.run(['cp','-r','/mnt/backup-share-0','/tmp/vboxsf-source'],check=True)
subprocess.run(['make','-C','/lib/modules/'+KERNEL+'/build','M=/tmp/vboxsf-source','-j2','modules'],check=True)
print(subprocess.check_output(['modinfo','/tmp/vboxsf-source/vboxsf.ko'],text=True))
""".replace('REPOS',repr(f'http://10.0.2.2:{server.server_port}/apk/main\nhttp://10.0.2.2:{server.server_port}/apk/community\n')).replace('KERNEL',repr(kernel))
   output=agent.python(code,600);(work/'build.log').write_text(output);print(output,flush=True)
   data=base64.b64decode(agent.python("import base64;from pathlib import Path;print(base64.b64encode(Path('/tmp/vboxsf-source/vboxsf.ko').read_bytes()).decode())"))
   (BASE/'vboxsf-noreplace.ko').write_bytes(data)
   report={'status':'BUILT','kernel':kernel,'architecture':'x86_64','module_sha256':hashlib.sha256(data).hexdigest(),'patch':'vboxsf-noreplace.patch','source_provenance':provenance,'windows_host_runtime':'NOT VERIFIED','change':'Accept RENAME_NOREPLACE and clear host REPLACE_IF_EXISTS flag','signed_apk_build_dependencies':'Alpine cached signed repository, development guest only'}
   (BASE/'vboxsf-noreplace-build.json').write_text(json.dumps(report,indent=2)+'\n')
   agent.call('guest-exec',{'path':'/sbin/poweroff','arg':[]});process.wait(timeout=30)
  finally:
   if process.poll() is None:
    process.terminate()
    try:process.wait(timeout=10)
    except subprocess.TimeoutExpired:process.kill();process.wait()
   server.shutdown();server.server_close()
if __name__=='__main__':main()
