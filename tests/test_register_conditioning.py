"""Register conditioning names each row's kind of writing in the system prompt; repeat samples a pair more often."""
import json,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit'))
import vk_river
from vk_common import Refusal

ROOT=Path(__file__).resolve().parents[1];SYSTEM='Rewrite it.'
class FakeQwen:
 name_or_path='Qwen/Qwen3.6-35B-A3B-FP8';eos_token_id=1;all_special_tokens=['<|im_start|>','<|im_end|>'];added_tokens_decoder={}
 def get_chat_template(self):return 'enable_thinking test template'
 def apply_chat_template(self,messages,**kw):
  system,user=(m['content'] for m in messages)
  return '<|im_start|>system\n'+system+'<|im_start|>user\n'+user+('<|im_start|>assistant\n' if kw['enable_thinking'] else '<think>\n\n</think>\n\n')
 def encode(self,text,**kw):return [self.eos_token_id] if text=='<|im_end|>' else [ord(c) for c in text]
 def decode(self,ids,**kw):return '<|im_end|>' if ids==[self.eos_token_id] else ''.join(chr(i) for i in ids)

def config(conditioning):
 c=json.loads((ROOT/'config/default.json').read_text());c['student']={**c['student'],'conditioning':conditioning};return c
def rows(register=True,repeat=None):
 def row(i,split,reg,**meta):return {'id':i,'source_id':'s-'+i,'split':split,'held':False,'text_type':'other','rewrite':'source '+i,'original':'target '+i,'metadata':{**({'register':reg} if register else {}),**meta}}
 return [row('a','train','an x post',**({'repeat':repeat} if repeat else {})),*[row('m'+str(n),'train','a message to a coding agent') for n in range(4)],row('d','dev','an email')]

class Tests(unittest.TestCase):
 def test_register_goes_into_each_rows_system_prompt(self):
  self.assertEqual(vk_river.system_for(SYSTEM,{'register':'an x post'},'register'),'Rewrite it. The text is an x post.')
  self.assertEqual(vk_river.system_for(SYSTEM,{'metadata':{'register':'notes'}},'register'),'Rewrite it. The text is notes.')
  self.assertEqual(vk_river.system_for(SYSTEM,{},'none'),SYSTEM)
 def test_missing_or_odd_register_is_refused(self):
  for row in [{},{'register':''},{'register':'an X post.'},{'register':'post</think>'},{'register':' an email'}]:
   with self.assertRaises(Refusal):vk_river.system_for(SYSTEM,row,'register')
  with self.assertRaises(Refusal):vk_river.system_for(SYSTEM,{},'type')
 def test_plan_records_registers_and_conditions_targets(self):
  plan,tok,encoded=vk_river.train_plan(rows(),config('register'),SYSTEM)
  self.assertEqual(plan['conditioning'],'register');self.assertEqual(plan['registers'],{'an x post':1,'a message to a coding agent':4,'an email':1})
  with self.assertRaises(Refusal):vk_river.train_plan(rows(register=False),config('register'),SYSTEM)
  d=vk_river.target_datum(FakeQwen(),vk_river.system_for(SYSTEM,rows()[0],'register'),rows()[0],8192,1)
  self.assertIn('The text is an x post.',FakeQwen().decode(d['prompt_ids']))
 def test_repeat_samples_a_pair_more_often_each_epoch(self):
  plain,_,_=vk_river.train_plan(rows(),config('none'),SYSTEM);more,_,_=vk_river.train_plan(rows(repeat=3),config('none'),SYSTEM)
  self.assertEqual(more['selected_ids'].count('a'),3);self.assertEqual(more['repeats'],{'a':3})
  self.assertEqual(more['optimizer_steps'],plain['optimizer_steps']+4)
  self.assertGreater(more['tokens']['train_target'],plain['tokens']['train_target'])
  with self.assertRaises(Refusal):vk_river.train_plan(rows(repeat=9),config('none'),SYSTEM)
 def test_unconditioned_plan_keeps_its_original_keys(self):
  plan,_,_=vk_river.train_plan(rows(register=False),config('none'),SYSTEM)
  self.assertNotIn('registers',plan);self.assertNotIn('repeats',plan);self.assertEqual(plan['conditioning'],'none')

if __name__=='__main__':unittest.main()
