"""Run the revised .7 x86 pump and stock meter writer with modeled memory and clock."""
import ctypes as ct, subprocess, tempfile, wave, struct
from pathlib import Path
import unicorn as u
from unicorn import x86_const as x
import sys
from pathlib import Path
DIRECT = Path(__file__).resolve().parents[1] / 'firmware_builder/direct'
sys.path.insert(0, str(DIRECT))
if not __debug__:
    raise RuntimeError('Enable assertions')
import px_container
from core import FINAL_SHA256, sha
if len(sys.argv) != 2:
    raise SystemExit("Usage: check_sender.py PATH_TO_GENERATED_UPDATE")
raw = Path(sys.argv[1]).read_bytes()
if sha(raw) != FINAL_SHA256:
    raise RuntimeError("Unexpected update identity")
q = px_container.parse(raw)[0].payload
loop, obj, dma, vtable = 0x400000, 0x410000, 0x420000, 0x430000
wr, ring = dma + 0xc014, dma + 0x8000
cpu = u.Uc(u.UC_ARCH_X86, u.UC_MODE_64)
cpu.mem_map(0, 0x600000)
cpu.mem_write(0, q)
# gettime_ms returns 1000. Additional modeled calls are identified below.
cpu.mem_write(0x4a4d0, bytes.fromhex("b8e8030000c3"))

def put(addr, value, size=8):
    cpu.mem_write(addr, value.to_bytes(size, "little"))

def get(addr):
    return int.from_bytes(cpu.mem_read(addr, 4), "little")

def reset(free=4095):
    cpu.mem_write(0x2b21c0, bytes(0x2d7000-0x2b21c0))
    cpu.mem_write(dma, bytes(0x10000))
    put(loop + 0x1ff0, obj)
    put(obj, vtable)
    put(vtable + 0x10, 0x44f10)
    put(obj + 8, dma)
    put(wr, 4095-free, 4)
    # Result pipe 0, buffer 0, non-clear waveform, dirty publication.
    put(0x2d603c, 5, 4)

cpu.mem_write(0x79a0, b'\xc3')
put(0x29ffa8, 0x440000)  # stack guard pointer for SendMessageToPIC
main, resume = 0x7ffc, 0x8004
def enter(index):
    bp = 0x500000 + index*0x10000
    for reg, value in [(x.UC_X86_REG_RBP,bp),(x.UC_X86_REG_RSP,bp-0x1000),
                       (x.UC_X86_REG_R12,loop),(x.UC_X86_REG_R15,loop),
                       (x.UC_X86_REG_RBX,loop)]:
        cpu.reg_write(reg,value)
    put(bp-0x200, 0x50123456, 4)

def run(start, end):
    cpu.ctl_flush_tb()
    cpu.emu_start(start,end,count=50000)
    assert cpu.reg_read(x.UC_X86_REG_RIP) == end

for free in [255,256,257,271,272,4095]:
    reset(free)
    enter(0)
    run(main,resume)
    sent = get(wr)-(4095-free)
    assert sent == min(16,max(0,free-256))
    print('initial free',free,'sent',sent)
for _ in range(3):
    run(main,resume)
assert get(wr)==64 and get(ring)>>16==0x5180 and get(ring+252)>>16==0x5181
print('PASS 64 words across four main visits')
# Mutex unlock at 0x79a0 is modeled as returning immediately.
lock = 0x2d6788
for name, start, end, word in [('worker meter',0x1b07b,0x1b09a,0x50123456),
                               ('HandleMessage',0x20412,0x20424,0x40150002)]:
    reset()
    enter(1)
    run(start,0x106f71)
    assert get(lock)==1
    stock=cpu.context_save()
    enter(0)
    run(main,resume)
    assert get(wr)==0
    cpu.context_restore(stock)
    run(0x106f71,end)
    enter(0)
    run(main,resume)
    assert get(wr)==17 and get(ring)==word and get(ring+4)>>16==0x5180
    expected=[get(ring+4*i) for i in range(1,17)]
    print(name,'PASS stock first')
    reset()
    enter(0)
    run(main,0x1072a9)
    wave_ctx=cpu.context_save()
    enter(1)
    if name == 'worker meter':
        run(start,end)
        assert cpu.reg_read(x.UC_X86_REG_EAX)==4 and get(lock)==1 and get(wr)==0
        cpu.context_restore(wave_ctx)
        run(0x1072a9,resume)
        enter(1)
        run(start,end)
        assert cpu.reg_read(x.UC_X86_REG_EAX)==0
    else:
        run(start,0x106f40)
        waiting=cpu.context_save()
        cpu.context_restore(wave_ctx)
        run(0x1072a9,resume)
        cpu.context_restore(waiting)
        run(0x106f40,end)
    assert get(wr)==17 and get(ring+64)==word and [get(ring+4*i) for i in range(16)]==expected
    print(name,'PASS waveform first, fresh meter or waiting control')
    reset(0)
    enter(1)
    run(start,end)
    assert get(wr)==4095 and get(lock)==0
    put(dma+0xc010,1,4)
    run(start,end)
    assert get(wr)==0 and get(ring+4095*4)==word and get(lock)==0
    print(name,'PASS full and wrap')
reset()
put(wr,4090,4)
put(dma+0xc010,4090,4)
enter(0)
run(main,resume)
assert get(wr)==10 and [get(ring+4*((4090+i)%4096)) for i in range(16)]==expected
print('PASS waveform wrap')
# Dispatch a cached 0x403d query with the meter flag clear. Model the
# initialization helper and CParams::GetActualVal. Pause before queue store.
reset()
enter(1)
cpu.mem_write(0x3cf20,b'\xc3')
cpu.mem_write(0x9760,b'\x31\xc0\xc3')
put(0x2a57bc,123,4)
put(loop+0x3019,1,1)
cpu.reg_write(x.UC_X86_REG_RDI,loop)
cpu.reg_write(x.UC_X86_REG_RSI,0x403d)
run(0x1e050,0x106f71)
assert get(lock)==1 and cpu.mem_read(loop+0x2ffd,1)==b'\0'
owner=cpu.context_save()
def meter_while_busy(word):
    enter(2)
    put(0x520000-0x200,word,4)
    trace=[]
    hook=cpu.hook_add(u.UC_HOOK_CODE,lambda uc,pc,size,arg:trace.append(pc))
    cpu.ctl_flush_tb()
    cpu.emu_start(0x1b07b,0x1b09a,count=200)
    cpu.hook_del(hook)
    assert cpu.reg_read(x.UC_X86_REG_RIP)==0x1b09a and len(trace)<200
    assert cpu.reg_read(x.UC_X86_REG_EAX)==4 and 0x106f40 not in trace
    assert get(lock)==1 and get(wr)==0 and get(ring)==0
    return len(trace)

for word in [0x50123456,0x50000000,0x50ffffff]:
    print(hex(word),'contended meter instructions',meter_while_busy(word))
enter(0)
run(main,resume)
assert get(lock)==1 and get(wr)==0
cpu.context_restore(owner)
run(0x106f71,0x20712)
assert get(wr)==1 and get(ring)==0x403d007b and get(lock)==0
enter(2)
run(0x1b07b,0x1b09a)
assert cpu.reg_read(x.UC_X86_REG_EAX)==0 and get(wr)==2 and get(ring+4)==0x50123456
enter(0)
run(main,resume)
assert get(wr)==18 and [get(ring+8+i*4) for i in range(16)]==expected
print('PASS suspended 0x403d owner, meter recovery and waveform retry')

# Stop the pump after each possible partial first burst, then release
# simulated external ownership and verify every word on resumption.
for cut in range(1,16):
    reset()
    enter(0)
    run(main,0x107230)
    for _ in range(cut):
        run(0x107230,0x1072b9)
        run(0x1072b9,0x107230)
    assert get(lock)==0
    put(lock,1,4)
    run(0x107230,resume)
    assert get(wr)==cut and get(lock)==1
    put(lock,0,4)
    for _ in range(4):
        run(main,resume)
    assert get(wr)==64 and get(ring)>>16==0x5180 and get(ring+252)>>16==0x5181
    assert [get(ring+i*4)>>16 for i in range(1,63)]==list(range(0x5100,0x513e))
print('PASS all 15 mid-burst deferrals, no duplicate or missing chunks')

def check_sender(tmp):
    so = tmp / "waveform.so"
    subprocess.run(["cc", "-O2", "-shared", "-fPIC", DIRECT / "waveform_qnx.c",
                    "-lm", "-o", so], check=True)
    lib = ct.CDLL(str(so))
    callback = ct.CFUNCTYPE(None, ct.c_void_p, ct.c_uint32, ct.c_uint32)
    lib.wf_pump.argtypes = [ct.c_void_p, callback, ct.c_uint64]
    lib.wf_on_note.argtypes = [ct.c_uint32, ct.c_uint32, ct.c_void_p, ct.c_char_p]
    a, b, missing = [tmp / name for name in ("a.wav", "b.wav", "missing.wav")]
    for path, value in [(a, 0), (b, 2000)]:
        with wave.open(str(path), "wb") as w:
            w.setparams((1, 2, 44100, 0, "NONE", ""))
            w.writeframes(struct.pack("<h", value) * 1000)

    def note(handler, path):
        lib.wf_on_note(0, 0, handler, bytes(path))
        lib.wf_worker_step()

    lib.wf_reset_state()
    words=[]
    send=callback(lambda _,op,val: words.append((op,val)))
    for t in range(16):
        if t%4 in (0,2): note(1,b)
        lib.wf_pump(None,send,100+t)
    assert len(words)==64 and words[0][0]==0x5180 and words[-1][0]==0x5181 and [op for op,_ in words[1:-1]]==list(range(0x5100,0x513e))
    print("PASS repeated sample, 1 BEGIN and 1 END")
with tempfile.TemporaryDirectory() as td: check_sender(Path(td))
