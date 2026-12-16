"""Native turn formats: DeepSeek V4.1 Flash ends turns with its own token and reserves its role tokens."""
import sys,types,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit'))
import vk_river
from vk_common import Refusal

DEEPSEEK='deepseek-ai/DeepSeek-V4.1-Flash-1017';BOS,EOS='<｜begin▁of▁sentence｜>','<｜end▁of▁sentence｜>'
class FakeDeepSeek:
 name_or_path=DEEPSEEK;eos_token_id=1;all_special_tokens=[BOS,EOS]
 added_tokens_decoder={2:types.SimpleNamespace(content='<｜User｜>'),3:types.SimpleNamespace(content='<｜Assistant｜>')}
 def __init__(self,tail='<｜Assistant｜></think>'):self.tail=tail
 def get_chat_template(self):return 'enable_thinking test template'
 def apply_chat_template(self,messages,**kw):
  system,user=(m['content'] for m in messages)
  return BOS+'<｜System｜>'+system+'<｜User｜>'+user+('<｜Assistant｜><think>' if kw['enable_thinking'] else self.tail)
 def encode(self,text,**kw):return [self.eos_token_id] if text==EOS else [ord(c) for c in text]
 def decode(self,ids,**kw):return EOS if ids==[self.eos_token_id] else ''.join(chr(i) for i in ids)

class Tests(unittest.TestCase):
 def test_deepseek_target_ends_with_its_own_eos(self):
  row={'id':'t','split':'train','rewrite':'a source','original':'ok the exact target'}
  d=vk_river.target_datum(FakeDeepSeek(),'instruction',row,8192,1)
  full=d['datum']['input_ids']+[d['datum']['target_tokens'][-1]]
  self.assertEqual(full[-1],1);self.assertEqual(d['completion_tokens'],len(row['original'])+1)
  self.assertEqual(sum(d['datum']['weights']),d['completion_tokens'])
 def test_deepseek_role_tokens_are_reserved(self):
  for text in ['see <｜User｜> here','<｜Assistant｜>']:
   with self.assertRaises(Refusal):vk_river.prompt_ids(FakeDeepSeek(),'instruction',text,1,8192)
   with self.assertRaises(Refusal):vk_river.target_datum(FakeDeepSeek(),'instruction',{'id':'t','split':'train','rewrite':'a source','original':text},8192,1)
 def test_deepseek_refuses_a_qwen_prefix(self):
  with self.assertRaises(Refusal):vk_river.prompt_ids(FakeDeepSeek(tail='<|im_start|>assistant\n'),'instruction','text',1,8192)
 def test_real_deepseek_tokenizer_when_cached(self):
  try:tok=vk_river.tokenizer(DEEPSEEK)
  except Refusal:raise unittest.SkipTest('DeepSeek tokenizer is not cached.')
  row={'id':'t','split':'dev','rewrite':'Please summarize the plan.','original':'ok i mean \u2014 “this” 🚀\n\n- one\n- two'}
  d=vk_river.target_datum(tok,'instruction',row,8192,3072)
  self.assertEqual(tok.decode(d['prompt_ids'][-2:]),'<｜Assistant｜></think>')
  self.assertEqual(d['datum']['target_tokens'][-1],tok.eos_token_id)

if __name__=='__main__':unittest.main()
