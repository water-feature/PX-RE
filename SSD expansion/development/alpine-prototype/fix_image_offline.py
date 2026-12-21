def copy_sparse(src,dst,length=None):
    remaining=length
    while remaining is None or remaining:
        block=src.read(1024*1024 if remaining is None else min(1024*1024,remaining))
        if not block:break
        if block.count(0)==len(block):dst.seek(len(block),1)
        else:dst.write(block)
        if remaining is not None:remaining-=len(block)
    if remaining not in (None,0):raise EOFError('Truncated source')
    dst.truncate(dst.tell())
