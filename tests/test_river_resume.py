"""Fake-SDK test: a lost River session resumes from the last training-mode checkpoint."""
import json,shutil,sys,tempfile,types,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit'))
import vk_river

class RiverError(Exception):pass
class RiverConnectionError(RiverError):
 def __init__(self,message,status_code='UNAVAILABLE'):super().__init__(message);self.status_code=status_code
class RiverTimeoutError(RiverError):pass
class Checkpoint:
 def __init__(self,path,step,checkpoint_type):self.path,self.step,self.checkpoint_type=path,step,checkpoint_type

class World:
 def __init__(self,fail_steps=(),fail_samples=(),sticky=False):self.fail_steps=set(fail_steps);self.fail_samples=set(fail_samples);self.sticky=sticky;self.calls=0;self.samples=0;self.created=[];self.saves=[];self.clients=[]

class Model:
 def __init__(self,world,step,client):self.world=world;self.step=step;self.client=client
 def forward_backward(self,datums,**kw):
  self.world.calls+=1
  if self.step+1 in self.world.fail_steps:
   self.world.fail_steps.discard(self.step+1)
   if self.world.sticky:self.client.broken=True
   raise RiverConnectionError('session lost')
 def optim_step(self,**kw):self.step+=1
 def save_weights(self,name,mode,**kw):
  self.world.saves.append((name,mode,self.step));return Checkpoint('river://run/'+mode+'/'+name,self.step,mode)

def fake_river(world):
 class Session:
  def __init__(self,client):self.client=client
  def __enter__(self):
   if self.client.broken:raise RiverConnectionError('upstream connect error')
   return self
  def __exit__(self,*a):return False
  def create_model(self,checkpoint=None,**kw):world.created.append(checkpoint and checkpoint.step);return Model(world,checkpoint.step if checkpoint else 0,self.client)
 class Client:
  def __init__(self,**kw):self.broken=False;world.clients.append(self)
  def get_server_capabilities(self,model_name,**kw):return types.SimpleNamespace(supported_models=[model_name])
  def session(self,**kw):return Session(self)
  def sample(self,**kw):
   world.samples+=1
   if world.samples in world.fail_samples:raise RiverConnectionError('blip')
   return [types.SimpleNamespace(text='output',tokens=[1])]
  def close(self):pass
 return types.SimpleNamespace(Client=Client,LoraConfig=lambda **kw:kw,RiverConnectionError=RiverConnectionError,RiverTimeoutError=RiverTimeoutError)

def plan_and_encoded(batches=6):
 rows=[{'id':'t'+str(i),'source_id':'s'+str(i),'split':'train','text_type':'other','subject_labels':[],'rewrite':'r','original':'o'} for i in range(batches)]+[{'id':'d','source_id':'sd','split':'dev','text_type':'other','subject_labels':[],'rewrite':'r','original':'o'}]
 encoded=[{'row':r,'prompt_ids':[1],'completion_tokens':2,'datum':{'input_ids':[1,2],'target_tokens':[2,3],'weights':[1.0,1.0]}} for r in rows]
 settings={'rank':16,'seed':42,'learning_rate':0.0001,'epochs':4,'max_output_tokens':8}
 return {'tokenization':'exact_native_cached','model':'m','settings':settings,'batches':[['t'+str(i)] for i in range(batches)],'dev_ids':['d']},encoded

class Tests(unittest.TestCase):
 def run_with(self,world,every=5):
  plan,encoded=plan_and_encoded();base=Path(tempfile.mkdtemp());self.addCleanup(shutil.rmtree,base);folder=base/'run'
  folder.mkdir();sys.modules['river_client']=fake_river(world)
  try:result=vk_river.execute_train(plan,None,encoded,'KEY',folder,every=every,wait=lambda s:None)
  finally:del sys.modules['river_client']
  read=lambda name:json.loads((folder/name).read_text())
  return result,read,folder

 def test_lost_session_resumes_from_last_training_checkpoint(self):
  world=World(fail_steps=[14],fail_samples=[2]);result,read,folder=self.run_with(world)
  self.assertEqual(result['status'],'completed');self.assertEqual(result['completed_steps'],24)
  self.assertEqual([s['step'] for s in read('steps.json')],list(range(1,25)))
  self.assertEqual(world.created,[None,12])
  self.assertEqual([c['epoch'] for c in read('checkpoints.json')],[1,2,3,4])
  kinds=[(r['kind'],r.get('resume_from_step')) for r in read('recoveries.json')]
  self.assertEqual(kinds,[('session_resume',13),('sample_retry',None)])
  self.assertTrue(all(m=='training' for n,m,s in world.saves if '-resume-' in n))
  self.assertNotIn('KEY',(folder/'recoveries.json').read_text())

 def test_failure_before_first_checkpoint_restarts_from_step_one(self):
  world=World(fail_steps=[3]);result,read,folder=self.run_with(world)
  self.assertEqual(world.created,[None,None]);self.assertEqual([s['step'] for s in read('steps.json')],list(range(1,25)))

 def test_recovery_uses_a_new_client_when_the_old_channel_stays_broken(self):
  world=World(fail_steps=[14],sticky=True);result,read,folder=self.run_with(world)
  self.assertEqual(result['completed_steps'],24);self.assertEqual(world.created,[None,12]);self.assertEqual(len(world.clients),2)
  self.assertEqual(len(read('recoveries.json')),1)

 def test_recoveries_are_capped(self):
  world=World(fail_samples=range(1,100))
  with self.assertRaises(RiverConnectionError):self.run_with(world)

if __name__=='__main__':unittest.main()
