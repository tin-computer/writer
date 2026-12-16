"""Offline boundary tests. All credentials and providers are mocked/invented."""
from contextlib import redirect_stdout
from pathlib import Path
import argparse,copy,io,json,os,shutil,sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'kit'))
import voicekit as vk
import vk_data,vk_keys,vk_river,check_key
from vk_common import Budget,Refusal,read_json,read_jsonl,write_json,write_jsonl
class FakeTokenizer:
 eos_token_id=999999;all_special_tokens=['<|im_end|>']
 def get_chat_template(self):return 'enable_thinking test template'
 def apply_chat_template(self,messages,**kw):return ''.join(m['content'] for m in messages)+('think' if kw['enable_thinking'] else '')+'<|im_start|>assistant\n'
 def encode(self,text,**kw):return [self.eos_token_id] if text=='<|im_end|>' else [ord(c) for c in text]
 def decode(self,ids,**kw):return '<|im_end|>' if ids==[self.eos_token_id] else ''.join(chr(i) for i in ids)
class Tests(unittest.TestCase):
 def setUp(self):
  base=os.environ.get('VOICEKIT_TEST_TMPDIR') or os.environ.get('TMPDIR')
  if not base:raise unittest.SkipTest('Set TMPDIR to a private QA directory before running tests.')
  base=Path(base).resolve()
  if any(base==Path(x).resolve() or Path(x).resolve() in base.parents for x in ['/tmp','/private/tmp','/private/var/tmp']):raise unittest.SkipTest('System temp cleanup is prohibited; select a private QA directory.')
  base.mkdir(parents=True,exist_ok=True);self.work=Path(tempfile.mkdtemp(prefix='voicekit-',dir=base));self.rows=read_jsonl(ROOT/'demo/corpus.jsonl');self.config=read_json(ROOT/'config/default.json');(self.work/'p.txt').write_text('Return one invented paraphrase.');(self.work/'s.txt').write_text('Rewrite while preserving meaning.');self.config['prompts']={'paraphrase':'p.txt','system':'s.txt'};self.config['first_draw_registry']='registry';self.config['teacher']['per_item_budget_usd']='0.02';write_json(self.work/'config.json',self.config);self.cp=str(self.work/'config.json');write_jsonl(self.work/'corpus.jsonl',self.rows)
 def tearDown(self):
  if hasattr(self,'work'):shutil.rmtree(self.work)
 def args(self,**kw):return argparse.Namespace(config=self.cp,corpus=self.work/'corpus.jsonl',output_folder=self.work/'run',budget=self.work/'budget.json',execute=False,exact=False,**kw)
 def test_corpus_valid(self):self.assertEqual(vk_data.validate(self.rows)['records'],7)
 def test_source_family_cannot_cross_phases(self):
  rows=copy.deepcopy(self.rows);rows[-1]['source_id']=rows[0]['source_id']
  with self.assertRaises(Refusal):vk_data.validate(rows)
 def test_source_family_cannot_cross_into_held(self):
  rows=copy.deepcopy(self.rows);rows[1].update(source_id=rows[0]['source_id'],split='held',held=True,hold_reason='review')
  with self.assertRaises(Refusal):vk_data.validate(rows)
 def test_ambiguous_authorship_requires_hold(self):
  rows=copy.deepcopy(self.rows);rows[0]['authorship']='ambiguous'
  with self.assertRaises(Refusal):vk_data.validate(rows)
 def test_duplicate_target_rejected(self):
  rows=copy.deepcopy(self.rows);rows[1]['text']=rows[0]['text']
  with self.assertRaises(Refusal):vk_data.validate(rows)
 def test_mbox_ambiguous_held(self):
  rows=vk_data.parse_mbox(ROOT/'demo/sent-example.mbox','writer@example.invalid',True);self.assertFalse(rows[0]['held']);self.assertTrue(rows[1]['held']);self.assertIn('ambiguous_sent',rows[1]['hold_reason'])
 def test_default_mbox_needs_attestation(self):self.assertTrue(all(r['held'] for r in vk_data.parse_mbox(ROOT/'demo/sent-example.mbox','writer@example.invalid')))
 def test_credential_like_corpus_refused_before_upload(self):
  rows=copy.deepcopy(self.rows);rows[0]['text']='A synthetic token '+'s'+'k'+'-'+'Z'*24;write_jsonl(self.work/'corpus.jsonl',rows)
  with patch('vk_providers.draw',side_effect=AssertionError('provider')):
   with self.assertRaises(Refusal):vk.paraphrase(self.args())
 def test_credential_like_escaped_text_refused(self):
  rows=copy.deepcopy(self.rows);rows[0]['text']='A synthetic token '+chr(92)+'u0073'+'k'+'-'+'Z'*24
  with self.assertRaises(Refusal):vk_data.validate(rows)
 def test_collaborator_names_are_not_redacted(self):
  rows=copy.deepcopy(self.rows);rows[0]['text']='This invented author named Rowan prefers the blue paint. The material belongs to the collaborator.';self.assertTrue(vk_data.validate(rows)['valid'])
 def test_budget_exhaustion(self):
  b=Budget.create(self.work/'budget.json','0.10');b.reserve('0.06','first')
  with self.assertRaises(Refusal):b.reserve('0.05','second')
  self.assertEqual(len(read_json(b.path)['reservations']),1)
 def test_budget_nonfinite_refused(self):
  for amount in ['NaN','Infinity','-1']:
   with self.assertRaises(Refusal):Budget.create(self.work/'invalid.json',amount)
 def test_credentials_require_reservation(self):
  with self.assertRaises(Refusal):vk_keys.runtime_key('RIVER_API_KEY',None,environ={})
 def test_presence_nonempty_fake_environment(self):
  self.assertTrue(vk_keys.present(environ={'RIVER_API_KEY':'invented-not-a-real-key'}))
  self.assertFalse(vk_keys.present(environ={'RIVER_API_KEY':''},system='Unsupported'))
 def test_readability_with_injected_store_only(self):
  self.assertTrue(vk_keys.readable({},loader=lambda:'invented-not-a-real-key'))
  self.assertFalse(vk_keys.readable({},loader=lambda:''))
  def denied():raise Refusal('mock store locked')
  self.assertFalse(vk_keys.readable({},loader=denied))
 def test_check_key_empty_env_is_missing(self):
  out=io.StringIO()
  with patch.object(check_key.os,'environ',{'RIVER_API_KEY':''}),redirect_stdout(out):self.assertEqual(check_key.main(['--env-only']),1)
  self.assertEqual(out.getvalue(),'missing\n')
 def test_macos_presence_never_password_flag(self):
  class Result:returncode=0;stdout=b''
  calls=[]
  def run(argv,**kw):calls.append(argv);return Result()
  self.assertTrue(vk_keys.present({},'Darwin',run,lambda _:True));self.assertNotIn('-w',calls[0]);self.assertNotIn('-g',calls[0])
 def test_linux_presence_is_metadata_search(self):
  class Result:returncode=0;stdout=b'ao 1 /org/freedesktop/secrets/collection/demo/item'
  calls=[]
  def run(argv,**kw):calls.append(argv);return Result()
  self.assertTrue(vk_keys.present({},'Linux',run,lambda _:True));self.assertIn('SearchItems',calls[0]);self.assertNotIn('lookup',calls[0])
 def test_check_key_output_only_found_missing(self):
  out=io.StringIO()
  with patch.object(check_key,'readable',return_value=True),redirect_stdout(out):self.assertEqual(check_key.main([]),0)
  self.assertEqual(out.getvalue(),'found\n')
 def test_cli_isolation_and_medium_are_explicit(self):
  import vk_providers
  teacher={'provider':'claude_cli','model':'model','max_output_tokens':3072,'per_item_budget_usd':'0.02','reasoning_effort':'medium'}
  class Result:returncode=0;stdout='{"result":"Invented result."}'
  calls=[]
  def fake_run(argv,**kw):
   calls.append(argv)
   if '--output-last-message' in argv:Path(argv[argv.index('--output-last-message')+1]).write_text('Invented result.')
   return Result()
  with patch('vk_providers.available',return_value=True),patch('vk_providers.subprocess.run',side_effect=fake_run):
   vk_providers.draw(teacher,'instruction','invented source',{'status':'reserved','id':1,'kind':'cli_call'},self.work)
   teacher['provider']='codex_cli';vk_providers.draw(teacher,'instruction','invented source',{'status':'reserved','id':2,'kind':'cli_call'},self.work)
  self.assertIn('--strict-mcp-config',calls[0]);self.assertEqual(calls[0][calls[0].index('--mcp-config')+1],'{"mcpServers":{}}');self.assertEqual(calls[0][calls[0].index('--setting-sources')+1],'');self.assertEqual(calls[0][calls[0].index('--tools')+1],'');self.assertIn('--effort',calls[0]);self.assertNotIn('--max-budget-usd',calls[0]);self.assertIn('--ignore-user-config',calls[1]);self.assertIn('features.shell_tool=false',calls[1]);self.assertIn('mcp_servers={}',calls[1]);self.assertIn('model_reasoning_effort="medium"',calls[1])
 def test_plan_never_calls_provider_or_key(self):
  with patch('vk_providers.draw',side_effect=AssertionError('provider')),patch('vk_keys.runtime_key',side_effect=AssertionError('key')):
   plan=vk.paraphrase(self.args());self.assertFalse(plan['execute']);self.assertEqual(plan['tokenization'],'estimate_not_exact')
  self.assertFalse((self.work/'registry').exists())
 def test_api_execute_requires_budget(self):
  self.config['teacher']['provider']='anthropic_api';write_json(self.work/'config.json',self.config)
  a=self.args();a.execute=True;a.budget=None
  with patch('vk_providers.draw',side_effect=AssertionError('provider')):
   with self.assertRaises(Refusal):vk.paraphrase(a)
 def test_first_draw_cached_and_budget_exhaustion_before_provider(self):
  self.config['teacher']['provider']='anthropic_api';write_json(self.work/'config.json',self.config)
  Budget.create(self.work/'budget.json','0.03');a=self.args();a.execute=True
  with patch('vk_providers.draw',return_value=('One invented first result.',{'actual_reasoning_effort':None})) as draw:
   with self.assertRaises(Refusal):vk.paraphrase(a)
   self.assertEqual(draw.call_count,1)
  self.assertEqual(len(read_jsonl(self.work/'run/pairs.jsonl')),1)
  Budget.create(self.work/'second-budget.json','1');a.output_folder=self.work/'resume';a.budget=self.work/'second-budget.json'
  with patch('vk_providers.draw',side_effect=lambda t,p,text,res,folder:('Invented '+text,{})) as draw:
   result=vk.paraphrase(a);self.assertEqual(result['items'],7);self.assertEqual(draw.call_count,6)
 def test_failed_first_draw_never_retried(self):
  Budget.create(self.work/'budget.json','1');a=self.args();a.execute=True
  with patch('vk_providers.draw',side_effect=RuntimeError('invented failure')) as draw:
   with self.assertRaises(Refusal):vk.paraphrase(a)
   a.output_folder=self.work/'other'
   with self.assertRaises(Refusal):vk.paraphrase(a)
   self.assertEqual(draw.call_count,1)
 def test_exact_mask_and_training_target_cap(self):
  row={'id':'t','split':'train','rewrite':'a source','original':'The exact target.'};tok=FakeTokenizer();a=vk_river.target_datum(tok,'instruction',row,8192,1);b=vk_river.target_datum(tok,'instruction',row,8192,3072);self.assertEqual(a['datum'],b['datum']);p=len(a['prompt_ids']);self.assertEqual(a['datum']['weights'][:p-1],[0.0]*(p-1));self.assertEqual(a['datum']['weights'][p-1:],[1.0]*a['completion_tokens']);self.assertEqual(a['datum']['target_tokens'][p-1:],tok.encode(row['original'])+[tok.eos_token_id])
 def test_exact_context_refuses_without_truncation(self):
  row={'id':'t','split':'train','rewrite':'a','original':'x'*8192}
  with self.assertRaises(Refusal):vk_river.target_datum(FakeTokenizer(),'instruction',row,8192,3072)
 def test_training_budget_exhaustion_precedes_key_or_sdk(self):
  pairs=[]
  for r in self.rows:pairs.append({**r,'original':r['text'],'rewrite':'Invented input '+r['text'],'original_sha256':vk.text_hash(r['text']),'rewrite_sha256':vk.text_hash('Invented input '+r['text']),'provenance':{'first_draw':True}})
  write_jsonl(self.work/'pairs.jsonl',pairs);Budget.create(self.work/'budget.json','0');a=self.args();a.pairs=self.work/'pairs.jsonl';a.execute=True
  with patch('vk_river.tokenizer',return_value=FakeTokenizer()),patch('vk_keys.runtime_key',side_effect=AssertionError('key')),patch('vk_river.execute_train',side_effect=AssertionError('SDK')):
   with self.assertRaises(Refusal):vk.train(a)
 def test_eval_budget_exhaustion_precedes_key_or_sample(self):
  write_jsonl(self.work/'manifest.jsonl',[{'id':'dev','input':'Invented evaluation source.','split':'dev'}]);Budget.create(self.work/'budget.json','0');a=self.args();a.manifest=self.work/'manifest.jsonl';a.checkpoint='river://invented/checkpoint';a.execute=True
  with patch('vk_river.tokenizer',return_value=FakeTokenizer()),patch('vk_keys.runtime_key',side_effect=AssertionError('key')),patch('vk_river.sample_text',side_effect=AssertionError('sample')):
   with self.assertRaises(Refusal):vk.evaluate(a)
 def test_unsupported_tokenizer_refuses(self):
  with self.assertRaises(Refusal):vk_river.tokenizer('unsupported-model')
 def test_complete_demo_no_provider_or_credential_access(self):
  with patch('vk_keys.runtime_key',side_effect=AssertionError('key')),patch('vk_providers.draw',side_effect=AssertionError('provider')),patch('vk_river.tokenizer',side_effect=AssertionError('tokenizer')):
   result=vk.demo(self.args());self.assertEqual(result['provider_calls'],0)
  self.assertTrue((self.work/'run/compare.json').exists());self.assertTrue((self.work/'run/rewrite-plan.json').exists());self.assertEqual(read_json(self.work/'run/training-plan.json')['tokenization'],'estimate_not_exact')
 def test_word_movement_nfkc_composed_accent_and_curly_contraction(self):
  a="\uff23\uff21\uff26\uff25\u0301 I\u2019m ready";b="caf\u00e9 i'm ready";result=vk.word_movement(a,b)
  self.assertEqual(result['word_edit_movement'],0);self.assertTrue(result['same_normalized_words']);self.assertFalse(result['exact_input_copy'])
 def test_word_movement_preserves_accented_word_tokens(self):
  result=vk.word_movement('A caf\u00e9 r\u00e9sum\u00e9','A cafe resume')
  self.assertAlmostEqual(result['word_edit_movement'],2/3);self.assertFalse(result['same_normalized_words'])
 def test_word_movement_maps_both_curly_apostrophes(self):
  result=vk.word_movement("We\u2019ll use rock\u2018n\u2019roll","we'll use rock'n'roll")
  self.assertEqual(result['word_edit_movement'],0);self.assertTrue(result['same_normalized_words'])
 def test_word_movement_uses_lower_not_casefold(self):
  result=vk.word_movement('Stra\u00dfe','STRASSE')
  self.assertEqual(result['word_edit_movement'],1);self.assertFalse(result['same_normalized_words'])
 def test_word_movement_exact_edit_normalization_and_empty(self):
  self.assertAlmostEqual(vk.word_movement('one two','one bright two')['word_edit_movement'],1/3)
  self.assertEqual(vk.word_movement('...','!')['word_edit_movement'],0)
 def test_compare_no_silent_intersection(self):
  a=self.work/'a';b=self.work/'b';a.mkdir();b.mkdir();write_jsonl(a/'outputs.jsonl',[{'id':'x','input':'one','output':'two'}]);write_jsonl(b/'outputs.jsonl',[{'id':'y','input':'one','output':'two'}])
  with self.assertRaises(Refusal):vk.compare([a,b],self.work/'compare.json')

 def test_cli_subscription_executes_without_usd_or_api_key(self):
  for provider in ['claude_cli','codex_cli']:
   self.config['teacher'].update(provider=provider,per_item_budget_usd=None,max_calls_per_run=100)
   write_json(self.work/'config.json',self.config);a=self.args();a.execute=True;a.budget=None;a.output_folder=self.work/provider
   with patch('vk_providers.draw',return_value=('Invented subscription result.',{})) as draw,patch('vk_keys.runtime_key',side_effect=AssertionError('API credential access')):
    result=vk.paraphrase(a)
   self.assertEqual(draw.call_count,7);self.assertEqual(result['cli_calls_reserved'],7)
   self.assertFalse((self.work/'budget.json').exists());calls=read_json(a.output_folder/'calls.json')
   self.assertEqual(calls['limit'],100);self.assertTrue(all(c['status']=='completed' for c in calls['calls']))
 def test_cli_cap_stops_before_extra_invocation_and_cache_is_free(self):
  self.config['teacher'].update(per_item_budget_usd=None,max_calls_per_run=2);write_json(self.work/'config.json',self.config)
  a=self.args();a.execute=True;a.budget=None
  with patch('vk_providers.draw',return_value=('Invented capped result.',{})) as draw:
   with self.assertRaisesRegex(Refusal,'call cap'):vk.paraphrase(a)
   self.assertEqual(draw.call_count,2)
  self.assertEqual(len(read_jsonl(a.output_folder/'pairs.jsonl')),2)
  self.assertEqual(len(read_json(a.output_folder/'calls.json')['calls']),2)
  a.output_folder=self.work/'continue'
  with patch('vk_providers.draw',return_value=('Invented next result.',{})) as draw:
   with self.assertRaisesRegex(Refusal,'call cap'):vk.paraphrase(a)
   self.assertEqual(draw.call_count,2)
  self.assertEqual(len(read_jsonl(a.output_folder/'pairs.jsonl')),4)
 def test_cli_failure_consumes_call_and_never_retries(self):
  self.config['teacher'].update(per_item_budget_usd=None,max_calls_per_run=100);write_json(self.work/'config.json',self.config)
  a=self.args();a.execute=True;a.budget=None
  with patch('vk_providers.draw',side_effect=RuntimeError('invented failure')) as draw:
   with self.assertRaises(Refusal):vk.paraphrase(a)
   calls=read_json(a.output_folder/'calls.json');self.assertEqual(len(calls['calls']),1);self.assertEqual(calls['calls'][0]['status'],'failed_or_unknown')
   a.output_folder=self.work/'retry-forbidden'
   with self.assertRaises(Refusal):vk.paraphrase(a)
   self.assertEqual(draw.call_count,1)
 def test_cli_zero_and_invalid_caps_do_not_call_provider(self):
  for i,limit in enumerate([0,-1,True,'100']):
   self.config['teacher'].update(per_item_budget_usd=None,max_calls_per_run=limit);write_json(self.work/'config.json',self.config)
   a=self.args();a.execute=True;a.budget=None;a.output_folder=self.work/('cap-'+str(i))
   with patch('vk_providers.draw',side_effect=AssertionError('provider')):
    with self.assertRaises(Refusal):vk.paraphrase(a)
 def test_cli_plan_exposes_call_cap_and_exact_command(self):
  self.config['teacher'].update(per_item_budget_usd=None,max_calls_per_run=100);write_json(self.work/'config.json',self.config)
  plan=vk.paraphrase(self.args());self.assertEqual(plan['execution_control'],'subscription_cli_call_cap');self.assertEqual(plan['max_calls_per_run'],100)
  self.assertFalse(plan['api_key_required']);self.assertIsNone(plan['reserved_authorization_usd']);self.assertEqual(plan['cli_argv_example'][:2],['claude','-p'])
 def test_direct_api_refuses_cli_call_permit(self):
  import vk_providers
  teacher={'provider':'openai_api','model':'test','max_output_tokens':100,'reasoning_effort':'medium'}
  with patch('vk_providers.runtime_key',side_effect=AssertionError('key')):
   with self.assertRaises(Refusal):vk_providers.draw(teacher,'instruction','source',{'status':'reserved','id':1,'kind':'cli_call'},self.work)
 def test_subscription_child_environment_omits_api_overrides(self):
  import vk_providers
  with patch.dict(vk_providers.os.environ,{'ANTHROPIC_API_KEY':'invented','OPENAI_API_KEY':'invented','CODEX_API_KEY':'invented','RIVER_API_KEY':'invented','CLAUDE_CODE_USE_BEDROCK':'1','KEEP_TEST_SETTING':'yes'},clear=True):
   child=vk_providers.subscription_environment();self.assertEqual(child,{'KEEP_TEST_SETTING':'yes'})


 def test_full_cli_adapter_pipeline_has_no_key_or_usd_gate(self):
  import vk_providers
  for provider in ['claude_cli','codex_cli']:
   self.config['teacher'].update(provider=provider,per_item_budget_usd=None,max_calls_per_run=100)
   write_json(self.work/'config.json',self.config);a=self.args();a.execute=True;a.budget=None;a.output_folder=self.work/('full-'+provider)
   def run(argv,**kw):
    self.assertIn('<source_text>',kw['input']);self.assertNotIn('--max-budget-usd',argv)
    text='Invented fixture response for '+Path(kw['cwd']).name
    if '--output-last-message' in argv:Path(argv[argv.index('--output-last-message')+1]).write_text(text)
    return type('Result',(),{'returncode':0,'stdout':json.dumps({'result':text})})()
   with patch('vk_providers.available',return_value=True),patch('vk_providers.subprocess.run',side_effect=run) as process,patch('vk_keys.runtime_key',side_effect=AssertionError('key')),patch('voicekit.require_execution',side_effect=AssertionError('USD gate')):
    result=vk.paraphrase(a)
   self.assertEqual(result['items'],7);self.assertEqual(process.call_count,7)
   self.assertTrue(all(r['provenance']['provider_call']['authorization']=='subscription_cli_call_cap' for r in read_jsonl(a.output_folder/'pairs.jsonl')))
 def test_optional_api_still_needs_per_item_usd_authorization(self):
  self.config['teacher'].update(provider='anthropic_api',per_item_budget_usd=None,max_calls_per_run=100)
  write_json(self.work/'config.json',self.config);Budget.create(self.work/'budget.json','1');a=self.args();a.execute=True
  with patch('vk_providers.draw',side_effect=AssertionError('provider')):
   with self.assertRaisesRegex(Refusal,'per_item_budget_usd'):vk.paraphrase(a)

if __name__=='__main__':unittest.main()
