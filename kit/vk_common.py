"""Generalized from a private SFT workflow; no third-party SDK source copied."""
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
import hashlib,json,os,re,time
ROOT=Path(__file__).resolve().parents[1]
class Refusal(Exception):pass
def now():return datetime.now(timezone.utc).isoformat()
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()
def text_hash(text):return hashlib.sha256(text.encode('utf-8')).hexdigest()
def read_json(path):
 def unique(pairs):
  result={}
  for key,value in pairs:
   if key in result:raise Refusal('Duplicate JSON object key.')
   result[key]=value
  return result
 try:return json.loads(Path(path).read_text(encoding='utf-8'),object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(Refusal('Nonfinite JSON.')))
 except (OSError,ValueError) as e:raise Refusal('Cannot read valid JSON.') from e
def write_json(path,value):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);part=path.with_name(path.name+'.partial')
 fd=os.open(part,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
 with os.fdopen(fd,'w',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=True,indent=2);stream.write('\n')
 os.replace(part,path)
def read_jsonl(path):
 try:
  lines=Path(path).read_text(encoding='utf-8').splitlines()
  if not lines:raise Refusal('JSONL must contain records.')
  def unique(pairs):
   result={}
   for key,value in pairs:
    if key in result:raise Refusal('Duplicate JSONL object key.')
    result[key]=value
   return result
  return [json.loads(line,object_pairs_hook=unique,parse_constant=lambda _:(_ for _ in ()).throw(Refusal('Nonfinite JSONL.'))) for line in lines if line.strip()]
 except (OSError,ValueError) as e:raise Refusal('Cannot read JSONL records.') from e
def write_jsonl(path,rows):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);part=path.with_name(path.name+'.partial')
 fd=os.open(part,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
 with os.fdopen(fd,'w',encoding='utf-8') as stream:
  for row in rows:stream.write(json.dumps(row,sort_keys=True,ensure_ascii=True)+'\n')
 os.replace(part,path)
def money(value):
 try:number=Decimal(str(value))
 except (InvalidOperation,TypeError,ValueError) as e:raise Refusal('A finite nonnegative USD amount is required.') from e
 if isinstance(value,bool) or not number.is_finite() or number<0:raise Refusal('A finite nonnegative USD amount is required.')
 return number
CREDENTIAL_PATTERN=re.compile(r'(?i)\b(?:sk-[a-z0-9_-]{16,}|rv_[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{20,}|AKIA[A-Z0-9]{16})\b|-----BEGIN [A-Z ]*PRIVATE KEY-----')
def reject_credentials(value):
 text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,default=str)
 expanded=re.sub(r'\\u([0-9a-fA-F]{4})',lambda m:chr(int(m.group(1),16)),text)
 if CREDENTIAL_PATTERN.search(text) or CREDENTIAL_PATTERN.search(expanded):raise Refusal('Credential-like content refused before provider upload; review locally without echoing it.')
def safe_id(value):
 if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',value):raise Refusal('IDs must use safe letters, digits, underscore, dot or hyphen.')
 return value
def new_folder(path):
 path=Path(path)
 if path.exists():raise Refusal('Output folder already exists; results are immutable.')
 path.mkdir(parents=True,mode=0o700);return path
def check_provider(teacher,allowed=('claude_cli','codex_cli','anthropic_api','openai_api','river')):
 if teacher.get('provider') not in allowed:raise Refusal('Unsupported configured provider.')
 if not isinstance(teacher.get('model'),str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9/_.:-]{0,199}',teacher['model']):raise Refusal('Invalid provider model identifier.')
 if teacher.get('reasoning_effort') not in {None,'none','minimal','low','medium','high','xhigh'}:raise Refusal('Unsupported requested reasoning effort.')
 if type(teacher.get('max_output_tokens')) is not int or not 1<=teacher['max_output_tokens']<=32768:raise Refusal('Invalid teacher output cap.')
 if teacher['provider'] in {'claude_cli','codex_cli'}:
  teacher.setdefault('max_calls_per_run',100)
  if type(teacher['max_calls_per_run']) is not int or teacher['max_calls_per_run']<0:raise Refusal('CLI max_calls_per_run must be a nonnegative integer.')
 return teacher
def config_at(path):
 path=Path(path).resolve();config=read_json(path)
 if config.get('schema_version')!=1:raise Refusal('Unsupported config schema_version.')
 for key in ['paraphrase','system']:
  p=(path.parent/config['prompts'][key]).resolve()
  if not p.is_file():raise Refusal('Configured prompt file is unavailable.')
  config['_'+key+'_prompt']=p.read_text(encoding='utf-8');reject_credentials(config['_'+key+'_prompt'])
 check_provider(config.get('teacher',{}))
 config['_config_path']=str(path);config['_config_sha256']=digest({k:v for k,v in config.items() if not k.startswith('_')})
 return config
@contextmanager
def exclusive(path):
 lock=Path(str(path)+'.lock');lock.parent.mkdir(parents=True,exist_ok=True)
 try:fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 except FileExistsError as e:raise Refusal('Budget is busy or a stale lock needs manual review.') from e
 try:yield
 finally:os.close(fd);lock.unlink()
class Budget:
 def __init__(self,path):self.path=Path(path)
 @classmethod
 def create(cls,path,limit):
  p=Path(path)
  if p.exists():raise Refusal('Budget exists; refusing to overwrite history.')
  p.parent.mkdir(parents=True,exist_ok=True)
  with exclusive(p):
   if p.exists():raise Refusal('Budget already exists.')
   write_json(p,{'schema_version':1,'currency':'USD','limit_usd':str(money(limit)),'reservations':[]})
  return cls(p)
 def reserve(self,amount,label):
  amount=money(amount)
  with exclusive(self.path):
   d=read_json(self.path)
   if d.get('schema_version')!=1 or d.get('currency')!='USD':raise Refusal('Invalid local budget.')
   used=sum((money(r['amount_usd']) for r in d['reservations']),Decimal(0))
   if used+amount>money(d['limit_usd']):raise Refusal('Local budget exhausted; no provider was contacted.')
   number=len(d['reservations'])+1;record={'id':number,'at':now(),'label':label,'amount_usd':str(amount),'status':'reserved'};d['reservations'].append(record);write_json(self.path,d)
  return record
 def complete(self,number,status):
  with exclusive(self.path):
   d=read_json(self.path);record=next(x for x in d['reservations'] if x['id']==number);record['status']=status;record['finished_at']=now();write_json(self.path,d)
  # Reservations remain charged in full, including failed or unknown operations.
def require_execution(execute,budget,amount,label):
 if execute is not True:raise Refusal('Execution requires explicit --execute.')
 if not budget:raise Refusal('Execution requires a local --budget file.')
 ledger=Budget(budget);reservation=ledger.reserve(amount,label);return ledger,reservation

class CallCap:
 """Count reserved CLI invocations, including failed or unknown attempts."""
 def __init__(self,path):self.path=Path(path)
 @classmethod
 def create(cls,path,limit):
  if type(limit) is not int or limit<0:raise Refusal('CLI max_calls_per_run must be a nonnegative integer.')
  p=Path(path)
  with exclusive(p):
   if p.exists():raise Refusal('CLI call ledger already exists; refusing overwrite.')
   write_json(p,{'schema_version':1,'unit':'cli_invocations','limit':limit,'calls':[]})
  return cls(p)
 def reserve(self,label):
  with exclusive(self.path):
   data=read_json(self.path)
   if data.get('schema_version')!=1 or data.get('unit')!='cli_invocations':raise Refusal('Invalid CLI call ledger.')
   if len(data['calls'])>=data['limit']:raise Refusal('CLI call cap reached; no new CLI was launched. Completed first outputs remain saved.')
   record={'id':len(data['calls'])+1,'kind':'cli_call','at':now(),'label':label,'status':'reserved'}
   data['calls'].append(record);write_json(self.path,data)
  return record
 def complete(self,number,status):
  with exclusive(self.path):
   data=read_json(self.path);record=next(x for x in data['calls'] if x['id']==number)
   record.update(status=status,finished_at=now());write_json(self.path,data)
