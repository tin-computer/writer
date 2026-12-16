"""First-draw provider adapters, generalized workflow; SDKs not redistributed."""
from pathlib import Path
import json,os,shutil,subprocess,urllib.request
from vk_common import Refusal
from vk_keys import runtime_key
PROVIDERS={'claude_cli','anthropic_api','codex_cli','openai_api','river'}
CLI_PROVIDERS={'claude_cli','codex_cli'}
def cli_command(teacher,folder):
 model=teacher['model'];effort=teacher.get('reasoning_effort')
 if teacher['provider']=='claude_cli':
  return ['claude','-p','--model',model,*(['--effort',effort] if effort else []),'--output-format','json','--no-session-persistence','--strict-mcp-config','--mcp-config','{"mcpServers":{}}','--setting-sources','','--tools','','--max-turns','1']
 if teacher['provider']=='codex_cli':
  return ['codex','exec','--ignore-user-config','--model',model,'--sandbox','read-only','-c','features.shell_tool=false','-c','features.apply_patch_freeform=false','-c','features.apps=false','-c','mcp_servers={}','-c','web_search="disabled"','--skip-git-repo-check','--ephemeral','--json',*(['-c','model_reasoning_effort='+json.dumps(effort)] if effort else []),'--output-last-message',str(Path(folder).resolve()/'last-message.txt'),'-']
 raise Refusal('A CLI provider is required.')

def subscription_environment():
 # Existing CLI login remains available; do not pass API keys or API routing.
 excluded={'ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','ANTHROPIC_BASE_URL','OPENAI_API_KEY','OPENAI_BASE_URL','CODEX_API_KEY','RIVER_API_KEY','CLAUDE_CODE_USE_BEDROCK','CLAUDE_CODE_USE_VERTEX','CLAUDE_CODE_USE_FOUNDRY'}
 return {k:v for k,v in os.environ.items() if k not in excluded}
def available(name):
 if name=='claude_cli':return shutil.which('claude') is not None
 if name=='codex_cli':return shutil.which('codex') is not None
 return name in PROVIDERS

def api_json(url,headers,payload):
 request=urllib.request.Request(url,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json',**headers},method='POST')
 # Exactly one request; no application-level retry or alternative draw.
 class NoRedirect(urllib.request.HTTPRedirectHandler):
  def redirect_request(self,*args,**kwargs):raise Refusal('Provider redirects are refused; no credential forwarding.')
 with urllib.request.build_opener(NoRedirect()).open(request,timeout=600) as response:return json.loads(response.read())

def draw(teacher,instruction,original,permit,folder):
 name=teacher['provider'];model=teacher['model'];cap=teacher['max_output_tokens'];effort=teacher.get('reasoning_effort');prompt=instruction+'\n\n<source_text>\n'+original+'\n</source_text>'
 if name not in PROVIDERS:raise Refusal('Unsupported teacher provider.')
 if not isinstance(permit,dict) or permit.get('status')!='reserved':raise Refusal('Provider call needs a prior call-cap or USD reservation.')
 if name in CLI_PROVIDERS:
  if permit.get('kind')!='cli_call':raise Refusal('CLI execution needs a reserved invocation under its run call cap.')
  if not available(name):raise Refusal('Selected CLI is unavailable; no automatic install.')
  command=cli_command(teacher,folder)
  result=subprocess.run(command,input=prompt,text=True,encoding='utf-8',capture_output=True,cwd=folder,env=subscription_environment(),timeout=600)
  if result.returncode:raise Refusal('CLI draw failed or is unknown; no automatic retry. Raw CLI logs are not persisted.')
  if name=='claude_cli':
   data=json.loads(result.stdout)
   if data.get('is_error'):raise Refusal('CLI reported an error; no retry.')
   text=data.get('result')
  else:text=(Path(folder)/'last-message.txt').read_text(encoding='utf-8')
  return checked_text(text),{'application_invocations':1,'authorization':'subscription_cli_call_cap','api_keys_supplied':False,'internal_provider_retries_observable':False,'requested_reasoning_effort':effort,'actual_reasoning_effort':None,'requested_max_output_tokens':cap,'cli_output_token_cap_verified':False,'billing':'Existing CLI subscription/login; no per-item USD gate. Provider billing and internal requests remain unverified.'}
 if permit.get('kind')=='cli_call':raise Refusal('Direct API execution requires a USD reservation, not a CLI call permit.')
 if name=='anthropic_api':
  # Same source boundary as the CLI prompt, so a message written to an assistant is quoted data, not a request.
  key=runtime_key('ANTHROPIC_API_KEY',permit);data=api_json('https://api.anthropic.com/v1/messages',{'x-api-key':key,'anthropic-version':'2023-06-01'},{'model':model,'max_tokens':cap,'system':instruction,'messages':[{'role':'user','content':'<source_text>\n'+original+'\n</source_text>'}],**({'thinking':{'type':'adaptive'},'output_config':{'effort':effort}} if effort else {})})
  # A draw cut off at max_tokens, refused or paused is not a complete paraphrase; hold it as failed.
  if data.get('stop_reason')!='end_turn':raise Refusal('Teacher stopped with '+str(data.get('stop_reason'))+'; first draw held, no retry.')
  text=''.join(x.get('text','') for x in data.get('content',[]) if x.get('type')=='text')
 elif name=='openai_api':
  key=runtime_key('OPENAI_API_KEY',permit);data=api_json('https://api.openai.com/v1/responses',{'Authorization':'Bearer '+key},{'model':model,'instructions':instruction,'input':'<source_text>\n'+original+'\n</source_text>','max_output_tokens':cap,'store':False,**({'reasoning':{'effort':effort}} if effort else {})})
  # An incomplete response (output cap, content filter) is not a finished text; hold it as failed.
  if data.get('status')!='completed':raise Refusal('Provider stopped with '+str(data.get('status'))+'; draw held, no retry.')
  text=''.join(c.get('text','') for item in data.get('output',[]) for c in item.get('content',[]) if c.get('type')=='output_text')
 else:
  from vk_river import sample_text
  if effort not in (None,'none'):raise Refusal('River teacher adapter has no verified effort control; configure reasoning_effort null explicitly.')
  key=runtime_key('RIVER_API_KEY',permit);text,data=sample_text(model,None,instruction,original,cap,key,42)
 if key and key in text:raise Refusal('Credential-like provider output refused; no text persisted.')
 return checked_text(text),{'application_requests':1,'usage':{k:v for k,v in (data.get('usage') or {}).items() if isinstance(v,(int,float))},'actual_model':data.get('model'),'no_application_retries':True,'requested_reasoning_effort':effort,'actual_reasoning_effort':None}

def checked_text(text):
 if not isinstance(text,str) or not text.strip():raise Refusal('Empty or invalid first output retained as a failed draw; no retry.')
 return text
