"""Reproducible command for generating the single-file graphical edition."""
from __future__ import annotations

import argparse
from pathlib import Path
import struct
import subprocess
import sys
import zlib

BASE = Path(__file__).parent.resolve()


def app_icon(file):
    def drawing(n):
        def distance(x,y,a,b,c,d):
            dx,dy = c-a,d-b
            t = max(0,min(1,((x-a)*dx+(y-b)*dy)/(dx*dx+dy*dy)))
            return (x-a-t*dx)**2 + (y-b-t*dy)**2
        def pixel(x,y):
            if max(abs(x-32)-18,0)**2 + max(abs(y-32)-18,0)**2 > 13**2:
                return (0,0,0,0)
            for x1,y1,x2,y2,x3,y3,col in [(14,22,47,22,38,13,(125,173,255,255)),
                                          (50,42,17,42,26,51,(105,228,192,255))]:
                if min(distance(x,y,x1,y1,x2,y2),distance(x,y,x2,y2,x3,y3)) < 3.5**2:
                    return col
            return (23,38,61,255)
        data = bytearray()
        for row in range(n):
            data.append(0)
            for x in range(n):
                vals = [pixel((x+xx)*64/n, (row+yy)*64/n) for xx in (.25,.75) for yy in (.25,.75)]
                data.extend(sum(c)//4 for c in zip(*vals))
        def chunk(name,val):
            return struct.pack(">I",len(val))+name+val+struct.pack(">I",zlib.crc32(name+val))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR",struct.pack(">2I5B",n,n,8,6,0,0,0)) +
                chunk(b"IDAT",zlib.compress(data,9))+chunk(b"IEND",b""))
    sizes = [16,24,32,48,64,128,256]
    header = bytearray(struct.pack("<HHH",0,1,len(sizes)))
    content = bytearray()
    for n in sizes:
        image = drawing(n)
        header.extend(struct.pack("<BBBBHHII",n%256,n%256,0,0,1,32,len(image),6+16*len(sizes)+len(content)))
        content.extend(image)
    file.write_bytes(header+content)


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument("--out",type=Path,default=BASE/"dist")
    arg.add_argument("--work",type=Path,default=BASE/"build")
    opts = arg.parse_args()
    build = opts.work.resolve()
    build.mkdir(parents=True,exist_ok=True)
    icon = build/"converter.ico"
    app_icon(icon)
    subprocess.run([sys.executable,"-m","PyInstaller","--noconfirm","--onefile","--windowed",
                    "--noupx","--name","Claude-Codex","--log-level","WARN",
                    "--workpath",str(build/"pyi"),"--specpath",str(build),"--distpath",str(opts.out.resolve()),
                    "--paths",str(BASE),"--icon",str(icon),"--add-data",str(icon)+";.",
                    "--add-data",str(BASE/"yaml/LICENSE")+";yaml",
                    "--add-data",str(BASE/"bridge.py")+";.",
                    "--exclude-module","yaml._yaml","--exclude-module","_yaml",
                    str(BASE/"convertor.py")],check=True,cwd=BASE)


if __name__ == "__main__":
    main()
