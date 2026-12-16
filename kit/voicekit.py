#!/usr/bin/env python3
"""Reusable voice workflow, generalized from a private study; no SDK code copied."""
from collections import Counter
from decimal import Decimal
from pathlib import Path
import argparse,difflib,importlib.util,json,os,re,statistics,sys,unicodedata
from vk_common import ROOT,Refusal,Budget,CallCap,check_provider,config_at,digest,money,new_folder,now,read_json,read_jsonl,require_execution,text_hash,write_json,write_jsonl,reject_credentials
import vk_data

def output_row(row,input_text,output,model,checkpoint,status,synthetic=False):
 return {'schema_version':1,**{k:row.get(k,[] if k=='subject_labels' else 'other' if k=='text_type' else None) for k in ['id','source_id','split','text_type','subject_labels']},'teacher':row.get('teacher',row.get('provenance',{}).get('model','unspecified')),'input':input_text,**({'original':row['original']} if 'original' in row else {}),'output':output,'model':model,'checkpoint':checkpoint,'status':'synthetic' if synthetic else 'generated' if isinstance(output,str) else 'failed_unknown','provenance':{'first_draw':True,'synthetic':synthetic,'input_sha256':text_hash(input_text),'output_sha256':text_hash(output) if isinstance(output,str) else None,'prompt_sha256':row.get('prompt_sha256',row.get('provenance',{}).get('prompt_sha256')),'phase':status}}

def word_movement(a,b):
 def words(text):
  normalized=unicodedata.normalize("NFKC",text).lower().replace("\u2019", "'").replace("\u2018", "'")
  return re.findall(r"[^\W_]+(?:'[^\W_]+)*",normalized,re.UNICODE)
 x,y=words(a),words(b);previous=list(range(len(y)+1))
 for i,w in enumerate(x,1):
  current=[i]
  for j,v in enumerate(y,1):current.append(min(current[-1]+1,previous[j]+1,previous[j-1]+(w!=v)))
  previous=current
 return {'word_edit_movement':previous[-1]/max(len(x),len(y),1),'exact_input_copy':a.encode()==b.encode(),'same_normalized_words':x==y}

def compare(folders,output):
 runs=[];maps=[]
 for index,path in enumerate(folders,1):
  folder=Path(path);rows=read_jsonl(folder/'outputs.jsonl');mapping={r['id']:r for r in rows}
  if len(mapping)!=len(rows):raise Refusal('Duplicate output IDs; select one checkpoint/phase per run.')
  label='run_'+str(index);runs.append({'label':label,'run_id':folder.name,'model':rows[0].get('model'),'checkpoint':rows[0].get('checkpoint')});maps.append(mapping)
 if not maps or any(set(m)!=set(maps[0]) for m in maps):raise Refusal('Comparison requires identical IDs; no silent intersection or drop.')
 items=[]
 for identifier,ref in maps[0].items():
  item={k:ref.get(k) for k in ['id','source_id','split','text_type','subject_labels','teacher','input']}
  if 'original' in ref:item['original']=ref['original']
  item.update(outputs={},provenance={},metrics={})
  for run,mapping in zip(runs,maps):
   row=mapping[identifier]
   if any(row.get(k)!=ref.get(k) for k in ['input','original','source_id','split']):raise Refusal('Input/reference/phase mismatch in paired comparison.')
   label=run['label'];item['outputs'][label]=row.get('output');item['provenance'][label]=row.get('provenance',{});item['metrics'][label]=word_movement(ref['input'],row['output']) if isinstance(row.get('output'),str) else None
  items.append(item)
 summary={}
 for run in runs:
  label=run['label'];values=[i['metrics'][label] for i in items if i['metrics'][label] is not None];summary[label]={'items':len(items),'available_outputs':len(values),'exact_input_copies':sum(v['exact_input_copy'] for v in values),'mean_word_edit_movement':statistics.mean(v['word_edit_movement'] for v in values) if values else None}
 result={'schema_version':1,'runs':runs,'items':items,'summary':summary,'metric_interpretation':'Input movement/copying only. No human voice score or synthetic human-original distance.'};write_json(output,result);return result

def guard_run(a):
 from vk_guard import guard
 rows=read_jsonl(Path(a.run)/'outputs.jsonl');out=[]
 for row in rows:
  if not isinstance(row.get('output'),str):out.append(row);continue
  # The guarded text replaces the output, so compare and the viewer show what a reader would get.
  text,reason=guard(row['input'],row['output']);out.append({**row,'output':text,'provenance':{**(row.get('provenance') or {}),'output_sha256':text_hash(text),'guard':{'fell_back':bool(reason),'reason':reason,'model_output_sha256':text_hash(row['output'])}}})
 folder=new_folder(a.output_folder);write_jsonl(folder/'outputs.jsonl',out);summary={'status':'guarded','items':len(out),'fell_back':sum(1 for r in out if ((r.get('provenance') or {}).get('guard') or {}).get('fell_back'))};write_json(folder/'summary.json',summary);return summary

def kind(row):return row.get('register') or (row.get('metadata') or {}).get('register') or row.get('text_type','other').replace('_',' ')

# The skill ships one model profile (Opus 5). A Claude editor reads it as its own; any other model uses it as a
# further list of patterns to check its edit against, as in the benchmark that picked GPT-6.1 Sol.
PROFILE={True:'The model profile included from references/models/ is your own.',
 False:'The model profile included from references/models/ describes another model; use it as a further list of patterns to check your own edit against.'}

def polish(a):
 # A second pass after the model: the declauding skill (oaustegard/claude-skills, MIT, not bundled) edits each output,
 # with a sample of the author's writing and the first draft for facts. --from-input edits the first draft alone, as a control.
 c=config_at(a.config)
 if 'polish' not in c:raise Refusal('Config has no polish block.')
 p=check_provider(dict(c['polish']),('claude_cli','codex_cli','anthropic_api','openai_api'));cli=p['provider'] in {'claude_cli','codex_cli'}
 if a.from_input and a.sample:raise Refusal('--from-input edits the first draft with no sample; the voice prompt edits a model rewrite.')
 if bool(a.sample)!=bool(a.sample_ids):raise Refusal('--sample and --sample-ids go together.')
 if a.execute and not cli and (p.get('per_item_budget_usd') is None or not a.budget):raise Refusal('Direct API polish needs polish.per_item_budget_usd and a local --budget file.')
 rows=read_jsonl(Path(a.run)/'outputs.jsonl')
 if not rows or len({r.get('id') for r in rows})!=len(rows):raise Refusal('Polish needs nonempty, unique output IDs.')
 if any(r.get('split') in {'untouched','held'} for r in rows):raise Refusal('Polish excludes untouched and held data.')
 if not a.from_input and any(not isinstance(r.get('output'),str) or not r['output'].strip() for r in rows):raise Refusal('Every row needs an output; failed rows stay in their run.')
 for r in rows:vk_data.safe_id(r['id']);reject_credentials(r)
 prompt=(Path(c['_config_path']).parent/c['prompts']['polish_voice' if a.sample else 'polish']).resolve().read_text(encoding='utf-8');skill=Path(a.skill).resolve();files={}
 for name in p['skill_files']:
  f=(skill/name).resolve()
  if not f.is_relative_to(skill) or not f.is_file():raise Refusal('Skill file missing: '+name)
  files[name]=f.read_text(encoding='utf-8')
 pieces=[]
 if a.sample:
  byid={r.get('id'):r for r in read_jsonl(a.sample)}
  for i in a.sample_ids:
   r=byid.get(i)
   if r is None:raise Refusal('Sample ID not found: '+i)
   # Training pieces only: a dev or untouched piece would leak into what the comparison judges.
   if r.get('split')!='train' or r.get('held'):raise Refusal('Sample pieces must come from the training split: '+i)
   pieces.append((kind(r),r.get('original',r.get('text'))))
 instruction='\n\n'.join([prompt.strip()+' '+PROFILE[bool(p.get('own_profile'))],*('<file path="'+n+'">\n'+t+'\n</file>' for n,t in files.items()),*(['<author_sample>\n'+'\n\n'.join('<piece kind="'+k+'">\n'+t.strip()+'\n</piece>' for k,t in pieces)+'\n</author_sample>'] if pieces else [])]);reject_credentials(instruction)
 def source(r):return r['input'] if a.from_input else r['output']
 def content(r):return ('<first_draft>\n'+r['input']+'\n</first_draft>\n\n' if pieces else '')+'<draft kind="'+kind(r)+'">\n'+source(r)+'\n</draft>'
 plan={'schema_version':1,'kind':'polish','items':len(rows),'ids':[r['id'] for r in rows],'source':'input' if a.from_input else 'output','run_sha256':digest(rows),'provider':p['provider'],'model':p['model'],'reasoning_effort':p.get('reasoning_effort'),'max_output_tokens_each':p['max_output_tokens'],'prompt_sha256':text_hash(prompt),'instruction_sha256':text_hash(instruction),'skill_files_sha256':{n:text_hash(t) for n,t in files.items()},'sample_ids':list(a.sample_ids or []),'sample_words':sum(len(t.split()) for _,t in pieces),'first_draft_given':bool(pieces),'execution_control':'subscription_cli_call_cap' if cli else 'usd_budget','execute':False}
 if cli:plan.update(max_calls_per_run=p['max_calls_per_run'],new_calls_upper_bound=len(rows))
 else:plan['reserved_authorization_usd']=str(money(p['per_item_budget_usd'])*len(rows)) if p.get('per_item_budget_usd') is not None else None
 folder=new_folder(a.output_folder);write_json(folder/'plan.json',plan)
 if not a.execute:return plan
 from vk_providers import draw
 cap=CallCap.create(folder/'calls.json',p['max_calls_per_run']) if cli else None;outputs=[]
 for r in rows:
  ledger,reservation=(cap,cap.reserve('polish:'+r['id'])) if cli else require_execution(True,a.budget,money(p['per_item_budget_usd']),'polish:'+r['id'])
  request=folder/'requests'/r['id'];request.mkdir(parents=True,mode=0o700)
  try:text,call=draw(p,instruction,content(r),reservation,request);ledger.complete(reservation['id'],'completed')
  except Exception:
   ledger.complete(reservation['id'],'failed_or_unknown');write_json(folder/'summary.json',{'status':'failed_or_unknown','completed_items':len(outputs),'failed_id':r['id'],'no_retry':True});raise Refusal('Polish draw failed or is unknown; no retry.') from None
  out=output_row({**r,'prompt_sha256':plan['prompt_sha256']},r['input'],text,p['model'],r.get('checkpoint'),'polish');out['provenance'].update(provider_call=call,polish={'source':plan['source'],'source_sha256':text_hash(source(r)),'sample_ids':plan['sample_ids'],'instruction_sha256':plan['instruction_sha256']})
  if 'register' in r:out['register']=r['register']
  outputs.append(out);write_jsonl(folder/'outputs.jsonl',outputs)
 summary={'status':'completed','items':len(outputs),'execution_control':plan['execution_control']};write_json(folder/'summary.json',summary);return summary

def teacher_plan(rows,c):
 teacher=c['teacher'];eligible=[r for r in rows if not r['held'] and r['split'] in {'train','dev'}];cli=teacher['provider'] in {'claude_cli','codex_cli'};cost=teacher.get('per_item_budget_usd');price=None if cli or cost is None else money(cost)*len(eligible)
 plan={'schema_version':1,'kind':'first_draw_paraphrase','items':len(eligible),'ids':[r['id'] for r in eligible],'provider':teacher['provider'],'model':teacher['model'],'prompt_sha256':text_hash(c['_paraphrase_prompt']),'dataset_sha256':digest(rows),'tokenization':'estimate_not_exact','estimated_input_utf8_bytes':sum(len((c['_paraphrase_prompt']+r['text']).encode()) for r in eligible),'max_output_tokens_each':teacher['max_output_tokens'],'reserved_authorization_usd':str(price) if price is not None else None,'execution_control':'subscription_cli_call_cap' if cli else 'usd_budget','api_key_required':not cli,'execute':False}
 if cli:
  from vk_providers import cli_command
  plan.update(max_calls_per_run=teacher['max_calls_per_run'],new_calls_upper_bound=len(eligible),cached_first_outputs_consume_calls=False,cli_argv_example=cli_command(teacher,'REQUEST_FOLDER'),billing_warning='Uses the existing CLI subscription/login. Cap counts new CLI invocations; failed/unknown attempts count, provider-internal retries are not observable. No per-item USD budget or API key is required. Reaching the cap retains partial outputs and stops before another invocation.')
 else:plan['billing_warning']='Optional direct API route requires a local USD budget and configured per-draw authorization; not an exact tokenizer count or verified bill.'
 return plan

def paraphrase(a):
 c=config_at(a.config);rows=vk_data.corpus(a.corpus);plan=teacher_plan(rows,c)
 cli=c['teacher']['provider'] in {'claude_cli','codex_cli'}
 if a.execute and not cli and c['teacher'].get('per_item_budget_usd') is None:raise Refusal('Direct API teacher execution requires configured per_item_budget_usd authorization.')
 if a.execute and not cli and not a.budget:raise Refusal('Direct API execution requires a local USD budget file.')
 folder=new_folder(a.output_folder);write_json(folder/'plan.json',plan)
 if not a.execute:return plan
 from vk_providers import draw
 teacher=c['teacher'];registry=(Path(c['_config_path']).parent/c['first_draw_registry']).resolve();registry.mkdir(parents=True,exist_ok=True);pairs=[];outputs=[]
 cli_ledger=CallCap.create(folder/'calls.json',teacher['max_calls_per_run']) if cli else None
 for row in rows:
  if row['held'] or row['split'] not in {'train','dev'}:continue
  arm=digest({'id':row['id'],'source':text_hash(row['text']),'prompt':plan['prompt_sha256'],'provider':teacher['provider'],'model':teacher['model']});claim=registry/(arm+'.json');request_digest=digest({'arm':arm,'effort':teacher.get('reasoning_effort'),'cap':teacher['max_output_tokens']})
  if claim.exists():
   cached=read_json(claim)
   if cached.get('request_digest')!=request_digest:raise Refusal('First-draw request settings changed for the same prompt arm; no automatic new draw.')
   if cached['status']!='completed':raise Refusal('First draw exists in failed/unknown state; automatic retry refused.')
   text=cached['output'];call=cached['provider_call']
   if cached.get('arm')!=arm or cached.get('output_sha256')!=text_hash(text):raise Refusal('Cached first-draw hash mismatch.')
  else:
   if cli:ledger=cli_ledger;reservation=ledger.reserve('paraphrase:'+arm)
   else:
    amount=money(teacher['per_item_budget_usd'])
    if teacher['provider']=='river':
     from vk_river import tokenizer,prompt_ids
     tok=tokenizer(teacher['model']);ids=prompt_ids(tok,c['_paraphrase_prompt'],row['text'],teacher['max_output_tokens'],8192);rate=c['river_prices'][teacher['model']];amount=(Decimal(len(ids))*Decimal(str(rate['input']))+Decimal(teacher['max_output_tokens'])*Decimal(str(rate['output'])))/1000000
    ledger,reservation=require_execution(True,a.budget,amount,'paraphrase:'+arm)
   try:fd=os.open(claim,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
   except FileExistsError:raise Refusal('Concurrent first draw claimed; reservation retained, no new provider call.')
   with os.fdopen(fd,'w') as stream:json.dump({'status':'submitted_or_unknown','arm':arm,'request_digest':request_digest,'at':now()},stream)
   request=folder/'requests'/arm;request.mkdir(parents=True,mode=0o700)
   try:
    text,call=draw(teacher,c['_paraphrase_prompt'],row['text'],reservation,request);write_json(claim,{'status':'completed','arm':arm,'request_digest':request_digest,'output':text,'output_sha256':text_hash(text),'provider_call':call});ledger.complete(reservation['id'],'completed')
   except Exception as e:
    write_json(claim,{'status':'failed_or_unknown','arm':arm,'request_digest':request_digest,'error_type':type(e).__name__,'no_retry':True});ledger.complete(reservation['id'],'failed_or_unknown');raise Refusal('First draw failed or is unknown; reservation retained and no retry.') from None
  provenance={'first_draw':True,'provider':teacher['provider'],'model':teacher['model'],'prompt_sha256':plan['prompt_sha256'],'response_sha256':text_hash(text),'provider_call':call,'requested_reasoning_effort':teacher.get('reasoning_effort'),'actual_reasoning_effort':call.get('actual_reasoning_effort')};pair={**row,'original':row['text'],'rewrite':text,'original_sha256':text_hash(row['text']),'rewrite_sha256':text_hash(text),'variant_id':row['id']+'__'+arm[:12]+'__'+text_hash(text)[:12],'provenance':provenance};pairs.append(pair);outputs.append({**output_row({**row,'original':row['text'],'prompt_sha256':plan['prompt_sha256']},row['text'],text,teacher['model'],None,'paraphrase'),'provenance':{**output_row(row,row['text'],text,teacher['model'],None,'paraphrase')['provenance'],**provenance}});write_jsonl(folder/'pairs.jsonl',pairs);write_jsonl(folder/'outputs.jsonl',outputs)
 summary={'status':'completed','items':len(pairs),'first_draw':True,'execution_control':plan['execution_control']}
 if cli:summary['cli_calls_reserved']=len(read_json(cli_ledger.path)['calls'])
 write_json(folder/'summary.json',summary);return summary

def train(a):
 c=config_at(a.config);rows=vk_data.corpus(a.pairs,True)
 from vk_river import train_plan,execute_train
 plan,tok,encoded=train_plan(rows,c,c['_system_prompt'],exact=a.exact or a.execute);folder=new_folder(a.output_folder);write_json(folder/'plan.json',plan)
 if not a.execute:return plan
 ledger,reservation=require_execution(True,a.budget,plan['cost_upper_bound_usd'],'train:'+digest(plan));write_json(folder/'execution.json',{'status':'submitted_or_unknown','reservation':reservation})
 try:
  from vk_keys import runtime_key
  result=execute_train(plan,tok,encoded,runtime_key('RIVER_API_KEY',reservation),folder);ledger.complete(reservation['id'],'completed');write_json(folder/'summary.json',result);return result
 except Exception as e:
  ledger.complete(reservation['id'],'failed_or_unknown');write_json(folder/'summary.json',{'status':'failed_or_unknown','error_type':type(e).__name__,'no_retry':True});raise Refusal('Training stopped; no retry. Inspect retained reservation and partial checkpoints.') from None

def evaluate(a,rewrite=False):
 c=config_at(a.config);student=c['student'];rows=[{'id':'draft','source_id':'draft','split':'dev','text_type':'other','subject_labels':[],'input':Path(a.input).read_text(encoding='utf-8'),**({'register':a.register} if a.register else {})}] if rewrite else read_jsonl(a.manifest)
 if not rows or len({r.get('id') for r in rows})!=len(rows):raise Refusal('Evaluation IDs must be nonempty and unique.')
 if any(r.get('split') in {'untouched','held'} for r in rows):raise Refusal('This exposed evaluation command excludes untouched and held data.')
 for row in rows:
  vk_data.safe_id(row.get('id'));reject_credentials(row)
  if not isinstance(row.get('input'),str) or not row['input'].strip():raise Refusal('Evaluation requires nonempty input text.')
 from vk_river import tokenizer,prompt_ids,system_for
 conditioning=student.get('conditioning','none');systems={r['id']:system_for(c['_system_prompt'],r,conditioning) for r in rows}
 exact=a.exact or a.execute;tok=tokenizer(student['model']) if exact else None;counts={'input':sum(len(prompt_ids(tok,systems[r['id']],r['input'],student['max_output_tokens'],student['context'])) if exact else len((systems[r['id']]+r['input']).encode())+256 for r in rows),'output':len(rows)*student['max_output_tokens']};rate=c['river_prices'][student['model']];cost=(Decimal(counts['input'])*Decimal(str(rate['input']))+Decimal(counts['output'])*Decimal(str(rate['output'])))/1000000
 plan={'schema_version':1,'kind':'rewrite' if rewrite else 'exposed_eval','model':student['model'],'checkpoint':a.checkpoint,'items':len(rows),'input_sha256':digest(rows),'system_sha256':text_hash(c['_system_prompt']),**({'conditioning':conditioning} if conditioning!='none' else {}),'temperature':0,'seed':42,'max_output_tokens':student['max_output_tokens'],'tokens':counts,'tokenization':'exact_native_cached' if exact else 'estimate_not_exact','cost_upper_bound_usd':str(cost) if exact else None,'estimated_cost_usd':str(cost),'execute':False};folder=new_folder(a.output_folder);write_json(folder/'plan.json',plan)
 if not a.execute:return plan
 if not isinstance(a.checkpoint,str) or (not re.fullmatch(r'river://[A-Za-z0-9_./-]+',a.checkpoint) or any(p in {'','.','..'} for p in a.checkpoint[8:].split('/'))):raise Refusal('A saved River checkpoint is required.')
 ledger,reservation=require_execution(True,a.budget,cost,'eval:'+digest(plan));write_json(folder/'execution.json',{'status':'submitted_or_unknown','reservation':reservation});outputs=[]
 try:
  from vk_keys import runtime_key
  from vk_river import sample_text
  key=runtime_key('RIVER_API_KEY',reservation)
  for row in rows:
   text,usage=sample_text(student['model'],a.checkpoint,systems[row['id']],row['input'],student['max_output_tokens'],key,42);out=output_row({**row,'prompt_sha256':plan['system_sha256']},row['input'],text,student['model'],a.checkpoint,'eval');out['usage']=usage
   if conditioning!='none':out['register']=row['register']
   outputs.append(out);write_jsonl(folder/'outputs.jsonl',outputs)
  ledger.complete(reservation['id'],'completed');write_json(folder/'summary.json',{'status':'completed','items':len(outputs)});return {'status':'completed','items':len(outputs)}
 except Exception as e:
  ledger.complete(reservation['id'],'failed_or_unknown');write_json(folder/'summary.json',{'status':'failed_or_unknown','completed_items':len(outputs),'error_type':type(e).__name__,'no_retry':True});raise Refusal('Evaluation failed or is unknown; no retry.') from None

def demo(a):
 c=config_at(a.config);folder=new_folder(a.output_folder);rows=vk_data.corpus(ROOT/'demo/corpus.jsonl');plan=teacher_plan(rows,c);write_json(folder/'paraphrase-plan.json',plan);pairs=[]
 for row in rows:
  if row['held']:continue
  text='A synthetic paraphrase for this demo: '+row['text'];pairs.append({**row,'original':row['text'],'rewrite':text,'original_sha256':text_hash(row['text']),'rewrite_sha256':text_hash(text),'variant_id':row['id']+'__demo','provenance':{'first_draw':True,'provider':'demo','model':'demo-local','prompt_sha256':plan['prompt_sha256'],'synthetic':True}})
 write_jsonl(folder/'pairs.jsonl',pairs)
 from vk_river import train_plan
 training,_,_=train_plan(pairs,c,c['_system_prompt'],False);write_json(folder/'training-plan.json',training)
 inputs=[r for r in pairs if r['split']=='dev'];manifest=[{'id':r['id'],'source_id':r['source_id'],'split':'dev','text_type':r['text_type'],'subject_labels':r.get('subject_labels',[]),'input':r['rewrite'],'original':r['original']} for r in inputs];write_jsonl(folder/'eval-manifest.jsonl',manifest)
 for label in ['source-copy','synthetic-edit']:
  run=folder/label;run.mkdir();outputs=[output_row(r,r['rewrite'],r['rewrite'] if label=='source-copy' else r['original'],'demo-local','demo-only-not-a-model','demo',True) for r in inputs];write_jsonl(run/'outputs.jsonl',outputs);write_json(run/'summary.json',{'status':'synthetic_fixture','items':len(outputs),'provider_calls':0})
 write_jsonl(folder/'collected-mail.jsonl',vk_data.parse_mbox(ROOT/'demo/sent-example.mbox','writer@example.invalid',False,20))
 write_json(folder/'eval-plan.json',{'kind':'exposed_eval','items':len(inputs),'tokenization':'estimate_not_exact','execute':False,'provider_calls':0})
 write_json(folder/'rewrite-plan.json',{'kind':'rewrite','input_sha256':text_hash((ROOT/'demo/draft.txt').read_text()),'tokenization':'estimate_not_exact','execute':False,'provider_calls':0})
 (folder/'rewrite-fixture.txt').write_text('Invented local rewrite fixture only: The model bridge is ready. Please inspect the paint before moving it.\n')
 compare([folder/'source-copy',folder/'synthetic-edit'],folder/'compare.json');write_json(folder/'summary.json',{'status':'completed_key_free_dry_run','provider_calls':0,'training_executed':False,'budget_reservations':0,'note':'Invented fixtures illustrate schemas; no model was trained or sampled.'});return {'status':'completed_key_free_dry_run','provider_calls':0,'training_executed':False,'budget_reservations':0}

def parser():
 p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='command',required=True)
 def config(q):q.add_argument('--config',default=str(ROOT/'config/default.json'))
 def paid(q):config(q);q.add_argument('--output-folder',required=True);q.add_argument('--budget');q.add_argument('--execute',action='store_true');q.add_argument('--exact',action='store_true')
 q=sub.add_parser('setup');config(q)
 q=sub.add_parser('validate');q.add_argument('--corpus',required=True);q.add_argument('--pairs',action='store_true')
 q=sub.add_parser('parse-mbox');q.add_argument('--input',required=True);q.add_argument('--output',required=True);q.add_argument('--owner',required=True);q.add_argument('--attest-authorship',action='store_true');q.add_argument('--min-words',type=int,default=20)
 q=sub.add_parser('init-budget');q.add_argument('--budget',required=True);q.add_argument('--limit-usd',required=True)
 q=sub.add_parser('paraphrase');paid(q);q.add_argument('--corpus',required=True)
 q=sub.add_parser('train');paid(q);q.add_argument('--pairs',required=True)
 q=sub.add_parser('eval');paid(q);q.add_argument('--manifest',required=True);q.add_argument('--checkpoint',required=True)
 q=sub.add_parser('rewrite');paid(q);q.add_argument('--input',required=True);q.add_argument('--checkpoint',required=True);q.add_argument('--register',help='kind of writing, for a register-conditioned model')
 q=sub.add_parser('guard');q.add_argument('--run',required=True);q.add_argument('--output-folder',required=True)
 q=sub.add_parser('polish');paid(q);q.add_argument('--run',required=True);q.add_argument('--skill',required=True);q.add_argument('--sample');q.add_argument('--sample-ids',nargs='+');q.add_argument('--from-input',action='store_true')
 q=sub.add_parser('compare');q.add_argument('--runs',nargs='+',required=True);q.add_argument('--output',required=True)
 q=sub.add_parser('demo');config(q);q.add_argument('--output-folder',required=True)
 return p

def main(argv=None):
 try:
  a=parser().parse_args(argv)
  if a.command=='setup':
   c=config_at(a.config);result={'status':'ready_for_stdlib_dry_run','python':sys.version.split()[0],'teacher_provider':c['teacher']['provider'],'live_provider_routes_verified':False,'credentials_checked':False,'downloads':False,'optional_execution_dependencies':{'transformers':importlib.util.find_spec('transformers') is not None,'river_client':importlib.util.find_spec('river_client') is not None}}
  elif a.command=='validate':result=vk_data.validate(read_jsonl(a.corpus),a.pairs)
  elif a.command=='parse-mbox':
   if Path(a.output).exists():raise Refusal('Mailbox output exists; refusing overwrite.')
   rows=vk_data.parse_mbox(a.input,a.owner,a.attest_authorship,a.min_words);write_jsonl(a.output,rows);result={'records':len(rows),'held':sum(r['held'] for r in rows)}
  elif a.command=='init-budget':Budget.create(a.budget,a.limit_usd);result={'status':'local_budget_created','paid_calls':0}
  elif a.command=='paraphrase':result=paraphrase(a)
  elif a.command=='train':result=train(a)
  elif a.command=='eval':result=evaluate(a)
  elif a.command=='rewrite':result=evaluate(a,True)
  elif a.command=='guard':result=guard_run(a)
  elif a.command=='polish':result=polish(a)
  elif a.command=='compare':result=compare(a.runs,a.output);result={'status':'compared','items':len(result['items'])}
  else:result=demo(a)
  print(json.dumps(result,ensure_ascii=True));return 0
 except Refusal as e:print(json.dumps({'status':'refused','reason':str(e)},ensure_ascii=True));return 2
 except Exception as e:print(json.dumps({'status':'refused','reason':'Operation failed; no retry.','error_type':type(e).__name__},ensure_ascii=True));return 2
if __name__=='__main__':raise SystemExit(main())
