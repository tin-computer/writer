"""Target-only SFT adapted from a private workflow; optional SDK not bundled."""
from decimal import Decimal
from pathlib import Path
import random,re
from collections import Counter
from vk_common import Refusal,digest,write_json,write_jsonl,text_hash
# Native end-of-turn token, non-thinking generation prefixes, and whether every added token is reserved
# (DeepSeek's role tokens are added but not marked special).
QWEN=('<|im_end|>',('<think>\n\n</think>\n\n','<|im_start|>assistant\n'),False)
NATIVE={'Qwen/Qwen3.6-35B-A3B-FP8':QWEN,'Qwen/Qwen3.8-27B-FP8':QWEN,'Qwen/Qwen3.5-9B':QWEN,'deepseek-ai/DeepSeek-V4.1-Flash-1017':('<｜end▁of▁sentence｜>',('<｜Assistant｜></think>',),True)}
SUPPORTED=set(NATIVE)
def native(tok):return NATIVE.get(getattr(tok,'name_or_path',None),QWEN)
def reserved(tok):return [*tok.all_special_tokens,*([t.content for t in tok.added_tokens_decoder.values()] if native(tok)[2] else []),'<think>','</think>']
def tokenizer(model):
 if model not in SUPPORTED:raise Refusal('Unsupported native tokenizer/model; execution refused.')
 try:
  from transformers import AutoTokenizer
  return AutoTokenizer.from_pretrained(model,local_files_only=True,trust_remote_code=False,token=False)
 except Exception as e:raise Refusal('Exact cached native tokenizer unavailable. No install or download was attempted.') from e

# Register conditioning names each row's kind of writing in the system prompt, from row['register']
# (manifests) or metadata.register (pairs); metadata.repeat samples a training pair more than once per epoch.
CONDITIONING={'none','register'}
def register(row):
 value=row.get('register',(row.get('metadata') or {}).get('register'))
 if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z][A-Za-z ]{0,59}',value):raise Refusal('Register conditioning needs a short register of letters and spaces on every row.')
 return value
def system_for(system,row,conditioning):
 if conditioning not in CONDITIONING:raise Refusal('Unsupported conditioning.')
 return system if conditioning=='none' else system+' The text is '+register(row)+'.'
def repeats(row):
 n=(row.get('metadata') or {}).get('repeat',1)
 if type(n) is not int or not 1<=n<=5:raise Refusal('metadata.repeat must be an integer from 1 to 5.')
 return n

def prompt_ids(tok,system,text,cap,context):
 template=tok.get_chat_template()
 if 'enable_thinking' not in template:raise Refusal('Native thinking control unsupported.')
 messages=[{'role':'system','content':system},{'role':'user','content':text}]
 off=tok.apply_chat_template(messages,tokenize=False,add_generation_prompt=True,enable_thinking=False);on=tok.apply_chat_template(messages,tokenize=False,add_generation_prompt=True,enable_thinking=True)
 if off==on or not off.endswith(native(tok)[1]):raise Refusal('Unsupported non-thinking native prefix.')
 for value in [system,text]:
  if any(t in value for t in reserved(tok)):raise Refusal('Reserved tokenizer control text refused.')
 ids=tok.encode(off,add_special_tokens=False)
 if len(ids)+cap>context:raise Refusal('Prompt plus generation cap exceeds context; no truncation.')
 return ids

def target_datum(tok,system,row,context,cap):
 # Sampling cap never clips a teacher-forced target.
 prompt=prompt_ids(tok,system,row['rewrite'],cap if row['split']=='dev' else 1,context)
 end=native(tok)[0];target=tok.encode(row['original'],add_special_tokens=False);eos=tok.encode(end,add_special_tokens=False)
 if len(eos)!=1 or eos[0]!=tok.eos_token_id or tok.decode(eos)!=end:raise Refusal('Unsupported native EOS.')
 if any(t in row['original'] for t in reserved(tok)):raise Refusal('Reserved target control text refused.')
 if tok.decode(target,skip_special_tokens=False)!=row['original']:raise Refusal('Native target roundtrip differs; refused.')
 full=prompt+target+eos
 if len(full)>context:raise Refusal('Whole source-target pair exceeds context; no splitting or truncation.')
 return {'row':row,'prompt_ids':prompt,'completion_tokens':len(target)+1,'full_tokens':len(full),'datum':{'input_ids':full[:-1],'target_tokens':full[1:],'weights':[0.0]*(len(prompt)-1)+[1.0]*(len(target)+1)}}

def train_plan(rows,config,system,exact=False):
 c=config['student'];train=[r for r in rows if r['split']=='train' and not r['held']];dev=[r for r in rows if r['split']=='dev' and not r['held']]
 if not train or not dev:raise Refusal('Nonempty training and exposed development pairs required.')
 conditioning=c.get('conditioning')
 if conditioning not in CONDITIONING:raise Refusal('Supported conditioning: none or register.')
 if (c['rank'],c['learning_rate'],c['seed'],c['batch_size'],c['epochs'],c['context'],c['max_output_tokens'])!=(16,0.0001,42,5,4,8192,3072):raise Refusal('Carried P settings changed; configure a distinct implementation for a new recipe.')
 systems={r['id']:system_for(system,r,conditioning) for r in train+dev};repeated=[r for r in train for _ in range(repeats(r))]
 tok=tokenizer(c['model']) if exact else None
 encoded=[target_datum(tok,systems[r['id']],r,c['context'],c['max_output_tokens']) for r in train+dev] if exact else []
 if exact:
  byid={x['row']['id']:x for x in encoded};counts={'train_input':c['epochs']*sum(len(byid[r['id']]['datum']['input_ids']) for r in repeated),'train_target':c['epochs']*sum(len(byid[r['id']]['datum']['target_tokens']) for r in repeated),'eval_input':2*sum(len(byid[r['id']]['prompt_ids']) for r in dev),'eval_output':2*len(dev)*c['max_output_tokens']}
 else:
  counts={'train_input':c['epochs']*sum(len((systems[r['id']]+r['rewrite']+r['original']).encode())+256 for r in repeated),'train_target':c['epochs']*sum(len((systems[r['id']]+r['rewrite']+r['original']).encode())+256 for r in repeated),'eval_input':2*sum(len((systems[r['id']]+r['rewrite']).encode())+256 for r in dev),'eval_output':2*len(dev)*c['max_output_tokens']}
 order=list(repeated);random.Random(c['seed']).shuffle(order);batches=[order[i:i+c['batch_size']] for i in range(0,len(order),c['batch_size'])];prices=config['river_prices'][c['model']]
 cost=sum((Decimal(counts[k])*Decimal(str(prices['training'] if k.startswith('train') else prices['input'] if k=='eval_input' else prices['output']))/1000000 for k in counts),Decimal(0))+Decimal(str(c['overhead_usd']))
 # Unconditioned plans without repeats keep the original keys, so earlier plans re-plan byte for byte.
 extra={**({'registers':dict(Counter(register(r) for r in train+dev))} if conditioning!='none' else {}),**({'repeats':{r['id']:repeats(r) for r in train if repeats(r)>1}} if len(repeated)>len(train) else {})}
 plan={'schema_version':1,'kind':'target_only_SFT','model':c['model'],'settings':c,'dataset_sha256':digest(rows),'system_sha256':text_hash(system),'conditioning':conditioning,**extra,'selected_ids':[r['id'] for r in order],'dev_ids':[r['id'] for r in dev],'batches':[[r['id'] for r in b] for b in batches],'optimizer_steps':len(batches)*c['epochs'],'checkpoint_epochs':list(range(1,c['epochs']+1)),'tokens':counts,'tokenization':'exact_native_cached' if exact else 'estimate_not_exact','cost_upper_bound_usd':str(cost) if exact else None,'estimated_cost_usd':str(cost),'estimate_warning':None if exact else 'UTF8-size heuristic; not an exact token count or enforceable cost upper. Execution requires exact native tokenizer preflight.','max_full_sequence_tokens':max(x['full_tokens'] for x in encoded) if exact else None,'no_target_truncation':True,'batch_objective':'target-only per-example mean; weight1/(completion_with_EOS * actual_batch_size)','final_partial_batch_caveat':'All records kept; a smaller final batch changes per-update weighting.' if len(repeated)%c['batch_size'] else None}
 return plan,tok,encoded

def sample_text(model,checkpoint,system,text,cap,key,seed):
 tok=tokenizer(model);ids=prompt_ids(tok,system,text,cap,8192)
 try:import river_client as river
 except ImportError as e:raise Refusal('Optional River SDK is unavailable; no automatic install.') from e
 client=river.Client(api_key=key,timeout=600,enable_retries=False)
 try:
  samples=client.sample(base_model=model,checkpoint=checkpoint,prompt_token_ids=ids,tokenizer=tok,max_tokens=cap,num_samples=1,temperature=0.0,seed=seed,stop=[native(tok)[0]],timeout=600)
  if len(samples)!=1:raise Refusal('River returned unexpected sample count.')
  result=samples[0]
  if key in result.text:raise Refusal('Credential collision in output refused.')
  return result.text,{'usage':{'input_tokens':len(ids),'output_tokens':len(result.tokens)},'stop_reason':getattr(result,'stop_reason','unknown')}
 finally:client.close()

def execute_train(plan,tok,encoded,key,folder,every=50,max_recoveries=20,wait=None):
 if plan['tokenization']!='exact_native_cached':raise Refusal('Training requires exact native tokenization.')
 try:import river_client as river
 except ImportError as e:raise Refusal('Optional River SDK unavailable; no automatic install.') from e
 import datetime,time
 wait=wait or time.sleep;transient=(river.RiverConnectionError,river.RiverTimeoutError)
 client=river.Client(api_key=key,timeout=600,enable_retries=False);byid={x['row']['id']:x for x in encoded};c=plan['settings'];steps=[];outputs=[];checkpoints=[];recoveries=[]
 def recover(kind,e,**extra):
  # Every recovery is recorded, bounded and key-free; past the cap the error stops the run.
  nonlocal client
  text=str(e)[:200];recoveries.append({'kind':kind,'error_type':type(e).__name__,'status_code':str(getattr(e,'status_code',None)),'message':None if key in text else text,**extra});write_json(folder/'recoveries.json',recoveries)
  if len(recoveries)>max_recoveries:raise e
  wait(min(10*2**(len(recoveries)-1),300))
  # A dropped connection can leave this client's channel broken for every later call, so recover on a new client.
  try:client.close()
  except Exception:pass
  client=river.Client(api_key=key,timeout=600,enable_retries=False)
 def sample(**kw):
  while True:
   try:return client.sample(**kw)
   except transient as e:recover('sample_retry',e,checkpoint=kw['checkpoint'])
 def evaluate(phase,checkpoint):
  for identifier in plan['dev_ids']:
   item=byid[identifier];row=item['row'];samples=sample(base_model=plan['model'],checkpoint=checkpoint,prompt_token_ids=item['prompt_ids'],tokenizer=tok,max_tokens=c['max_output_tokens'],num_samples=1,temperature=0.0,seed=c['seed'],stop=[native(tok)[0]],timeout=600)
   if len(samples)!=1 or key in samples[0].text:raise Refusal('Invalid evaluation response.')
   from voicekit import output_row
   outputs.append({**output_row(row,row['rewrite'],samples[0].text,plan['model'],checkpoint,phase,synthetic=False),'phase':phase});write_jsonl(folder/('outputs.jsonl' if phase=='trained' else 'baseline-outputs.jsonl'),[r for r in outputs if r['phase']==phase])
 def valid(ck):
  if not isinstance(ck.path,str) or not ck.path.startswith('river://') or key in ck.path:raise Refusal('Invalid checkpoint reference refused.')
  return ck
 try:
  cap=client.get_server_capabilities(model_name=plan['model'],full_weight=False)
  if plan['model'] not in cap.supported_models:raise Refusal('Server did not advertise LoRA support.')
  evaluate('baseline',None)
  batches=plan['batches'];total=len(batches)*c['epochs'];resume=None
  while True:
   start=resume['next'] if resume else 0;del steps[start:];write_json(folder/'steps.json',steps)
   try:
    # A lost session restarts from the last training-mode checkpoint (weights, optimizer and step), never from half-applied state.
    with client.session(timeout=600,project='voice-kit',run_id=folder.name) as session:
     model=session.create_model(base_model=plan['model'],tokenizer=tok,lora=river.LoraConfig(rank=c['rank'],seed=c['seed']),checkpoint=resume['checkpoint'] if resume else None,timeout=600)
     for index in range(start,total):
      epoch=index//len(batches)+1;batchids=batches[index%len(batches)];batch=[byid[i] for i in batchids];datums=[{**x['datum'],'weights':[w/(x['completion_tokens']*len(batch)) for w in x['datum']['weights']]} for x in batch]
      model.forward_backward(datums,loss_fn='cross_entropy',timeout=600);model.optim_step(lr=c['learning_rate'],grad_clip_norm=1.0,timeout=600);steps.append({'epoch':epoch,'step':index+1,'ids':batchids});write_json(folder/'steps.json',steps)
      if (index+1)%len(batches)==0:
       ck=valid(model.save_weights(folder.name+'-epoch-'+str(epoch),mode='inference',immutable=True,durable=True,timeout=600))
       checkpoints=[x for x in checkpoints if x['epoch']!=epoch]+[{'epoch':epoch,'step':index+1,'path':ck.path}];write_json(folder/'checkpoints.json',checkpoints)
      if index+1<total and ((index+1)%every==0 or (index+1)%len(batches)==0):
       tk=valid(model.save_weights(folder.name+'-resume-'+str(index+1),mode='training',immutable=True,durable=True,ttl=datetime.timedelta(days=14),timeout=600))
       resume={'next':index+1,'checkpoint':tk};write_json(folder/'resume.json',{'next_step':index+2,'path':tk.path,'checkpoint_step':tk.step})
    break
   except transient as e:recover('session_resume',e,failed_at_step=len(steps)+1,resume_from_step=(resume['next'] if resume else 0)+1)
  evaluate('trained',checkpoints[-1]['path']);return {'status':'completed','completed_steps':len(steps),'checkpoint':checkpoints[-1]['path'],'outputs':len(outputs),'recoveries':len(recoveries)}
 finally:client.close()
