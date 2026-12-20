"""Read-only validation of historical SPF render-target layouts; never calls game functions."""
import ctypes,json,struct,subprocess,re
from ctypes import wintypes
from pathlib import Path

def main():
    command="Get-Process eurotrucks2 -ErrorAction Stop | Select-Object -First 1 | ForEach-Object { @{pid=$_.Id;base=$_.MainModule.BaseAddress.ToInt64();size=$_.MainModule.ModuleMemorySize;path=$_.MainModule.FileName} } | ConvertTo-Json -Compress"
    try:
        game=json.loads(subprocess.check_output(['powershell','-NoProfile','-Command',command],text=True,stderr=subprocess.DEVNULL))
    except (subprocess.CalledProcessError,json.JSONDecodeError):
        print('ETS2 is not running; start the game before the read-only probe.');return
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    api.OpenProcess.argtypes=(wintypes.DWORD,wintypes.BOOL,wintypes.DWORD);api.OpenProcess.restype=wintypes.HANDLE
    api.ReadProcessMemory.argtypes=(wintypes.HANDLE,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t))
    api.CloseHandle.argtypes=(wintypes.HANDLE,)
    handle=api.OpenProcess(0x410,False,game['pid'])
    if not handle:raise ctypes.WinError(ctypes.get_last_error())
    def read(address,size):
        if not address or address<65536 or size>4096:return None
        buf=ctypes.create_string_buffer(size);count=ctypes.c_size_t()
        if not api.ReadProcessMemory(handle,address,buf,size,ctypes.byref(count)) or count.value!=size:return None
        return buf.raw
    def number(address,fmt='<Q'):
        raw=read(address,struct.calcsize(fmt));return struct.unpack(fmt,raw)[0] if raw else None
    result=dict(game=game,layout_source='SPF GameCameraDebug.cpp commented historical layouts',verified=False,targets=[],checks={})
    try:
        binary=Path(game['path']).read_bytes()
        pe=struct.unpack_from('<I',binary,0x3c)[0]
        section_count=struct.unpack_from('<H',binary,pe+6)[0]
        optional_size=struct.unpack_from('<H',binary,pe+20)[0]
        sections=[]
        for i in range(section_count):
            offset=pe+24+optional_size+i*40
            virtual_size,rva,raw_size,raw_offset=struct.unpack_from('<4I',binary,offset+8)
            characteristics=struct.unpack_from('<I',binary,offset+36)[0]
            if characteristics&0x20000000:sections.append((rva,raw_offset,raw_size))
        signatures={'camera_manager':'48 8B 05 ?? ?? ?? ?? 48 8B FA 48 85 C0 0F',
                    'texture_queue_processor':'48 8D 68 ?? 48 81 EC ?? ?? ?? ?? 48 8B F9 4C'}
        result['signature_candidates']={}
        for name,pattern in signatures.items():
            expression=b''.join(b'.' if token=='??' else re.escape(bytes([int(token,16)])) for token in pattern.split())
            matches=[]
            for rva,raw_offset,size in sections:
                for match in re.finditer(expression,binary[raw_offset:raw_offset+size],re.DOTALL):
                    address=game['base']+rva+match.start()
                    matches.append(dict(rva=rva+match.start(),address=address,live_bytes_match=read(address,len(pattern.split()))==binary[raw_offset+match.start():raw_offset+match.start()+len(pattern.split())]))
            result['signature_candidates'][name]=matches
        base=game['base'];manager=base+0x2D0F9C0
        array=number(manager+8);count=number(manager+16,'<i')
        device=number(base+0x333CEF0);pool=number(device+0x34A6C70) if device else None
        pool_count=number(device+0x34A6C78) if device else None
        result['checks']=dict(render_graph_array=array,render_graph_count=count,device=device,pool=pool,pool_count=pool_count)
        if not array or not count or not 0<count<=8192 or not pool or not pool_count or not 0<pool_count<=65536:
            result['reason']='Historical layout rejected: missing pointers or implausible counts. No texture extraction attempted.'
        else:
            for i in range(count):
                item=array+i*0x7B0;nameptr=number(item+8);raw=read(nameptr,256)
                if not raw:continue
                name=raw.split(b'\0',1)[0]
                if len(name)<3 or any(c<32 or c>126 for c in name):continue
                result['targets'].append(dict(index=i,name=name.decode('ascii'),note='unverified render-graph name; resource binding not established'))
            result['reason']='Candidate names only; COM resources and camera ownership still require validation.'
    finally:api.CloseHandle(handle)
    out=Path(__file__).resolve().parents[2]/'output/camera/offscreen-research/texture-probe.json'
    out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))

if __name__=='__main__':main()
