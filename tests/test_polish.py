"""The runaway guard and the second pass, offline; the provider draw is mocked."""
from pathlib import Path
import argparse,json,os,shutil,sys,tempfile,unittest
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'kit'))
import voicekit as vk
from vk_common import Budget,Refusal,read_json,read_jsonl,write_json,write_jsonl
from vk_guard import guard

DRAFT='An invented launch note: the blue paint ships on Monday for every studio.'
def out(i,output,split='dev'):return {'schema_version':1,'id':i,'source_id':'s-'+i,'split':split,'text_type':'social_media_post','subject_labels':[],'teacher':'unspecified','input':DRAFT+' '+i,'output':output,'model':'demo','checkpoint':'river://demo/epoch-2','status':'generated','provenance':{'first_draw':True,'output_sha256':None}}

class Tests(unittest.TestCase):
 def setUp(self):
  base=os.environ.get('VOICEKIT_TEST_TMPDIR') or os.environ.get('TMPDIR')
  if not base:raise unittest.SkipTest('Set TMPDIR to a private QA directory before running tests.')
  base=Path(base).resolve()
  if any(base==Path(x).resolve() or Path(x).resolve() in base.parents for x in ['/tmp','/private/tmp','/private/var/tmp']):raise unittest.SkipTest('System temp cleanup is prohibited; select a private QA directory.')
  base.mkdir(parents=True,exist_ok=True);self.work=Path(tempfile.mkdtemp(prefix='voicekit-polish-',dir=base))
  self.run_dir=self.work/'eval';self.run_dir.mkdir();write_jsonl(self.run_dir/'outputs.jsonl',[out('a','the blue paint ships monday, for every studio.'),out('b','Blue paint, Monday, every studio.')])
  skill=self.work/'skill';(skill/'references/models').mkdir(parents=True)
  for name in ['SKILL.md','references/register.md','references/exceptions.md','references/models/opus-5.md']:(skill/name).write_text('Invented skill text for '+name+'.')
  # The shipped config edits with GPT-6.1 Sol over the API; most tests use a Claude CLI editor, which needs no budget file.
  config=read_json(ROOT/'config/default.json');config['polish']={**config['polish'],'provider':'claude_cli','model':'opus','per_item_budget_usd':None,'max_calls_per_run':100,'own_profile':True}
  for key in ['paraphrase','system','polish','polish_voice']:config['prompts'][key]=str(ROOT/'prompts'/Path(config['prompts'][key]).name)
  write_json(self.work/'config.json',config)
  write_jsonl(self.work/'pairs.jsonl',[{'id':'t1','split':'train','held':False,'original':'An invented post the author wrote.','metadata':{'register':'an X post'}},{'id':'t2','split':'train','held':False,'text':'An invented note.','text_type':'email'},{'id':'d1','split':'dev','held':False,'original':'A dev piece.'},{'id':'u1','split':'untouched','held':False,'original':'An untouched piece.'}])
 def tearDown(self):
  if hasattr(self,'work'):shutil.rmtree(self.work)
 def args(self,folder,**kw):return argparse.Namespace(**{'config':str(self.work/'config.json'),'run':str(self.run_dir),'skill':str(self.work/'skill'),'output_folder':str(self.work/folder),'budget':None,'execute':False,'exact':False,'sample':None,'sample_ids':None,'from_input':False,**kw})

 def test_guard_falls_back_on_runaway_rewrites(self):
  self.assertEqual(guard('one two three',' kept as is \n'),('kept as is',None))
  self.assertIn('words against',guard('short draft','word '*70)[1])
  line='this line of more than twenty characters'
  self.assertEqual(guard('a draft '*20,'\n'.join([line]*3)),('a draft '*20,'a line repeats 3 times'))
  self.assertIn('8-word run repeats 4',guard('x '*200,'one two three four five six seven eight '*4)[1])
 def test_guard_run_replaces_outputs_and_counts_fallbacks(self):
  write_jsonl(self.run_dir/'outputs.jsonl',[out('a','fine rewrite'),out('b','loop '*80),{**out('c',None),'status':'failed_unknown'}])
  summary=vk.guard_run(argparse.Namespace(run=str(self.run_dir),output_folder=str(self.work/'guarded')))
  self.assertEqual(summary['fell_back'],1);rows={r['id']:r for r in read_jsonl(self.work/'guarded/outputs.jsonl')}
  self.assertEqual(rows['b']['output'],rows['b']['input']);self.assertTrue(rows['b']['provenance']['guard']['fell_back']);self.assertIsNone(rows['c']['output'])
  self.assertEqual(vk.compare([self.run_dir,self.work/'guarded'],self.work/'compare.json')['summary']['run_2']['exact_input_copies'],1)
 def test_plan_makes_no_call_and_records_the_sample(self):
  with patch('vk_providers.draw',side_effect=AssertionError('provider')):plan=vk.polish(self.args('plan',sample=str(self.work/'pairs.jsonl'),sample_ids=['t1','t2']))
  self.assertEqual(plan['sample_ids'],['t1','t2']);self.assertEqual(plan['sample_words'],9);self.assertTrue(plan['first_draft_given']);self.assertEqual(plan['new_calls_upper_bound'],2)
  self.assertEqual(set(plan['skill_files_sha256']),{'SKILL.md','references/register.md','references/exceptions.md','references/models/opus-5.md'});self.assertFalse((self.work/'plan/calls.json').exists())
 def test_sample_must_come_from_training(self):
  for ids in [['d1'],['u1'],['missing']]:
   with self.assertRaises(Refusal):vk.polish(self.args('p-'+ids[0],sample=str(self.work/'pairs.jsonl'),sample_ids=ids))
  with self.assertRaises(Refusal):vk.polish(self.args('both',sample=str(self.work/'pairs.jsonl'),sample_ids=['t1'],from_input=True))
  with self.assertRaises(Refusal):vk.polish(self.args('alone',sample=str(self.work/'pairs.jsonl')))
 def test_untouched_runs_and_missing_skill_files_are_refused(self):
  write_jsonl(self.run_dir/'outputs.jsonl',[out('a','text',split='untouched')])
  with self.assertRaises(Refusal):vk.polish(self.args('untouched'))
  write_jsonl(self.run_dir/'outputs.jsonl',[out('a','text')]);(self.work/'skill/references/register.md').unlink()
  with self.assertRaises(Refusal):vk.polish(self.args('noskill'))
 def test_voice_pass_edits_the_output_with_the_first_draft_and_sample(self):
  seen=[]
  def draw(teacher,instruction,original,permit,folder):seen.append((instruction,original,permit['kind']));return 'polished '+original.split('\n')[-2],{'application_invocations':1}
  with patch('vk_providers.draw',side_effect=draw):summary=vk.polish(self.args('voice',execute=True,sample=str(self.work/'pairs.jsonl'),sample_ids=['t1']))
  self.assertEqual(summary['items'],2);instruction,original,kind=seen[0]
  self.assertIn('<piece kind="an X post">\nAn invented post the author wrote.\n</piece>',instruction);self.assertIn('<file path="SKILL.md">',instruction)
  self.assertTrue(original.startswith('<first_draft>\n'+DRAFT+' a\n</first_draft>'));self.assertIn('<draft kind="social media post">\nthe blue paint ships monday',original);self.assertEqual(kind,'cli_call')
  rows=read_jsonl(self.work/'voice/outputs.jsonl');self.assertEqual(rows[0]['input'],DRAFT+' a');self.assertEqual(rows[0]['provenance']['polish']['source'],'output');self.assertEqual(rows[0]['checkpoint'],'river://demo/epoch-2')
  self.assertEqual([c['status'] for c in read_json(self.work/'voice/calls.json')['calls']],['completed','completed'])
  self.assertEqual(vk.compare([self.run_dir,self.work/'voice'],self.work/'c.json')['summary']['run_2']['items'],2)
 def test_control_edits_the_first_draft_alone(self):
  seen=[]
  with patch('vk_providers.draw',side_effect=lambda t,i,o,p,f:(seen.append((i,o)) or 'edited',{})):vk.polish(self.args('control',execute=True,from_input=True))
  self.assertNotIn('<author_sample>',seen[0][0]);self.assertEqual(seen[0][1],'<draft kind="social media post">\n'+DRAFT+' a\n</draft>')
 def test_a_failed_draw_stops_without_retry(self):
  with patch('vk_providers.draw',side_effect=RuntimeError('provider down')):
   with self.assertRaises(Refusal):vk.polish(self.args('fail',execute=True,from_input=True))
  self.assertEqual(read_json(self.work/'fail/summary.json')['failed_id'],'a');self.assertEqual([c['status'] for c in read_json(self.work/'fail/calls.json')['calls']],['failed_or_unknown'])

 def test_the_shipped_sol_pass_needs_a_budget_and_reads_the_profile_as_another_models(self):
  args=self.args('sol',config=str(ROOT/'config/default.json'),execute=True,sample=str(self.work/'pairs.jsonl'),sample_ids=['t1'])
  with self.assertRaises(Refusal):vk.polish(args)
  Budget.create(self.work/'budget.json','5');seen=[]
  with patch('vk_providers.draw',side_effect=lambda t,i,o,p,f:(seen.append((t,i,p)) or 'edited',{})):vk.polish(self.args('sol-2',config=str(ROOT/'config/default.json'),execute=True,budget=str(self.work/'budget.json'),sample=str(self.work/'pairs.jsonl'),sample_ids=['t1']))
  teacher,instruction,permit=seen[0]
  self.assertEqual((teacher['provider'],teacher['model'],teacher['reasoning_effort']),('openai_api','gpt-6.1-sol','high'));self.assertIn(vk.PROFILE[False],instruction);self.assertNotIn(vk.PROFILE[True],instruction)
  self.assertEqual(permit['amount_usd'],'0.25');self.assertEqual(len(read_json(self.work/'budget.json')['reservations']),2)

if __name__=='__main__':unittest.main()
