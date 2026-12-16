"""Runtime-only credential adapters. New code; no credential store used at import."""
import getpass,os,platform,shutil,subprocess
from vk_common import Refusal
SERVICE='voice-kit.river-api-key'
def present(environ=None,system=None,runner=None,which=None):
 env=os.environ if environ is None else environ
 if isinstance(env.get('RIVER_API_KEY'),str) and env.get('RIVER_API_KEY').strip():return True
 system=system or platform.system();runner=runner or subprocess.run;which=which or shutil.which;account=getpass.getuser()
 try:
  if system=='Darwin' and which('security'):
   # Omitting -w queries existence metadata, never password content.
   return runner(['security','find-generic-password','-s',SERVICE,'-a',account],capture_output=True,timeout=10).returncode==0
  if system=='Linux' and which('busctl'):
   # SearchItems returns object paths only, never secret values.
   r=runner(['busctl','--user','call','org.freedesktop.secrets','/org/freedesktop/secrets','org.freedesktop.Secret.Service','SearchItems','a{ss}','2','service',SERVICE,'account',account],capture_output=True,timeout=10)
   return r.returncode==0 and b'/org/freedesktop/secrets/collection/' in r.stdout
  if system=='Windows' and which('cmdkey'):
   r=runner(['cmdkey','/list:'+SERVICE+':'+account],capture_output=True,timeout=10);return r.returncode==0 and (SERVICE+':'+account).encode() in r.stdout
 except (OSError,subprocess.SubprocessError):pass
 return False

def _lookup(name,environ=None):
 # Invoked only by budget-gated execution or an explicit local readability check.
 env=os.environ if environ is None else environ
 value=env.get(name)
 if isinstance(value,str) and value.strip():return value.strip()
 if name!='RIVER_API_KEY':raise Refusal('Runtime provider credential is missing.')
 system=platform.system();account=getpass.getuser()
 try:
  if system=='Darwin' and shutil.which('security'):
   r=subprocess.run(['security','find-generic-password','-s',SERVICE,'-a',account,'-w'],capture_output=True,timeout=10)
   if r.returncode==0 and r.stdout.strip():return r.stdout.decode().strip()
  elif system=='Linux' and shutil.which('secret-tool'):
   r=subprocess.run(['secret-tool','lookup','service',SERVICE,'account',account],capture_output=True,timeout=10)
   if r.returncode==0 and r.stdout.strip():return r.stdout.decode().strip()
  elif system=='Windows':
   import ctypes
   from ctypes import wintypes
   class Credential(ctypes.Structure):
    _fields_=[('Flags',wintypes.DWORD),('Type',wintypes.DWORD),('TargetName',wintypes.LPWSTR),('Comment',wintypes.LPWSTR),('LastWritten',wintypes.FILETIME),('CredentialBlobSize',wintypes.DWORD),('CredentialBlob',ctypes.POINTER(ctypes.c_ubyte)),('Persist',wintypes.DWORD),('AttributeCount',wintypes.DWORD),('Attributes',ctypes.c_void_p),('TargetAlias',wintypes.LPWSTR),('UserName',wintypes.LPWSTR)]
   pointer=ctypes.POINTER(Credential)();lib=ctypes.windll.advapi32
   lib.CredReadW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.POINTER(ctypes.POINTER(Credential))];lib.CredReadW.restype=wintypes.BOOL;lib.CredFree.argtypes=[ctypes.c_void_p]
   if lib.CredReadW(SERVICE+':'+account,1,0,ctypes.byref(pointer)):
    try:
     raw=ctypes.string_at(pointer.contents.CredentialBlob,pointer.contents.CredentialBlobSize);return raw.decode('utf-16-le')
    finally:lib.CredFree(pointer)
 except (OSError,UnicodeError,subprocess.SubprocessError):pass
 raise Refusal('Runtime credential unavailable; use environment or an available OS credential-store adapter.')

def runtime_key(name,permit,environ=None):
 if not isinstance(permit,dict) or permit.get('status')!='reserved' or 'id' not in permit:raise Refusal('Credential access requires a prior execution budget reservation.')
 return _lookup(name,environ)

def readable(environ=None,loader=None):
 # Explicit check_key runtime purpose: read locally, discard, emit a boolean only.
 # This is not a provider authorization and never makes a network call.
 try:
  value=loader() if loader is not None else _lookup('RIVER_API_KEY',environ)
  return isinstance(value,str) and bool(value.strip())
 except Exception:return False
