"""One generic Windows credential per local service and port."""
import ctypes as c
import os

class Credential(c.Structure):
    _fields_ = [('flags',c.c_uint32), ('kind',c.c_uint32),
                ('target',c.c_wchar_p), ('comment',c.c_wchar_p),
                ('time',c.c_uint32*2), ('size',c.c_uint32), ('blob',c.c_void_p),
                ('persist',c.c_uint32), ('count',c.c_uint32), ('attributes',c.c_void_p),
                ('alias',c.c_wchar_p), ('user',c.c_wchar_p)]

GENERIC, LOCAL_MACHINE, NOT_FOUND = 1, 2, 1168

def target(port,service='Jellyfin'):
    return f'ThunderBird.MediaManager/{service}/127.0.0.1:{int(port)}'

def call(name,types,*args):
    if os.name!='nt':
        raise OSError('Windows only')
    fn=getattr(c.WinDLL('advapi32.dll',use_last_error=True),name)
    fn.argtypes=types
    fn.restype=c.c_int
    if fn(*args):
        return True
    error=c.get_last_error()
    if error==NOT_FOUND and name!='CredWriteW':
        return False
    raise c.WinError(error)

def read(port,service='Jellyfin'):
    ptr=c.POINTER(Credential)()
    if not call('CredReadW',[c.c_wchar_p,c.c_uint32,c.c_uint32,c.POINTER(type(ptr))],
                target(port,service),GENERIC,0,c.byref(ptr)):
        return ''
    try:
        cred=ptr.contents
        if not cred.blob or not 0<cred.size<=2560:
            raise OSError('Invalid credential')
        return c.string_at(cred.blob,cred.size).decode('utf-16-le')
    finally:
        free=c.WinDLL('advapi32.dll').CredFree
        free.argtypes=[c.c_void_p]
        free.restype=None
        free(ptr)

def save(port,key,service='Jellyfin'):
    raw=key.encode('utf-16-le')
    buf=c.create_string_buffer(raw)
    cred=Credential(kind=GENERIC,target=target(port,service),size=len(raw),
                    blob=c.addressof(buf),persist=LOCAL_MACHINE,user=service)
    try:
        call('CredWriteW',[c.POINTER(Credential),c.c_uint32],c.byref(cred),0)
    finally:
        c.memset(buf,0,len(buf))

def forget(port,service='Jellyfin'):
    call('CredDeleteW',[c.c_wchar_p,c.c_uint32,c.c_uint32],target(port,service),GENERIC,0)
