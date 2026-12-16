"""Generalized collection validation and conservative mailbox parsing; new code."""
from collections import Counter
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses
import mailbox,re
from vk_common import Refusal,read_jsonl,safe_id,text_hash,write_jsonl,reject_credentials
TYPES={'email','social_media_post','academic_prose','personal_statement','narrative','other'}
SPLITS={'train','dev','untouched','held'}
def validate(rows,pairs=False):
 if not rows:raise Refusal('Corpus is empty.')
 ids=set();families={};texts={}
 for n,row in enumerate(rows,1):
  def bad(reason):raise Refusal('Record '+str(n)+': '+reason)
  if not isinstance(row,dict) or row.get('schema_version')!=1:bad('schema_version must be1.')
  reject_credentials(row)
  for key in ['id','source_id']:
   try:safe_id(row.get(key))
   except Refusal:bad('invalid '+key)
  if row['id'] in ids:bad('duplicate id')
  ids.add(row['id']);split=row.get('split')
  if split not in SPLITS:bad('invalid split')
  if row.get('text_type') not in TYPES:bad('invalid text_type')
  if row.get('language')!='en':bad('only reviewed English is supported')
  if row.get('authorship') not in {'self_attested','custody_inferred','ambiguous'}:bad('authorship must be explicit')
  if type(row.get('held')) is not bool:bad('held must be a boolean')
  if row['held']:
   if split!='held' or not isinstance(row.get('hold_reason'),str) or not row['hold_reason'].strip():bad('held rows require held split and hold_reason')
  elif split=='held' or row['authorship']=='ambiguous':bad('ambiguous authorship must be held')
  if row['source_id'] in families and families[row['source_id']]!=split:bad('whole source family crosses phases, including held records')
  families[row['source_id']]=split
  if not row['held']:
   if not isinstance(row.get('text'),str) or not row['text'].strip():bad('nonempty exact text required')
   norm=' '.join(row['text'].casefold().split())
   if norm in texts:bad('duplicate normalized target text; review the source family')
   texts[norm]=row['id']
   if row['source_id'] in families and families[row['source_id']]!=split:bad('whole source family crosses phases')
   families[row['source_id']]=split
  if pairs and not row['held'] and split in {'train','dev'}:
   if row.get('original')!=row['text'] or row.get('original_sha256')!=text_hash(row['text']):bad('original target or its hash changed')
   if not isinstance(row.get('rewrite'),str) or not row['rewrite'].strip() or row.get('rewrite_sha256')!=text_hash(row['rewrite']):bad('rewrite or its hash invalid')
   if row.get('provenance',{}).get('first_draw') is not True:bad('first-draw provenance required')
 return {'valid':True,'records':len(rows),'split_counts':dict(Counter(r['split'] for r in rows)),'type_counts':dict(Counter(r['text_type'] for r in rows)),'held_count':sum(r['held'] for r in rows)}
def corpus(path,pairs=False):
 rows=read_jsonl(path);validate(rows,pairs);return rows
def parse_mbox(path,owner,attest=False,min_words=20):
 if '@' not in owner:raise Refusal('A local owner address is required for sent-mail classification.')
 owner=owner.casefold();rows=[];seen=set();box=mailbox.mbox(str(path),factory=None,create=False)
 try:
  for index,msg in enumerate(box,1):
   msg=BytesParser(policy=policy.default).parsebytes(msg.as_bytes());senders=[a.casefold() for _,a in getaddresses(msg.get_all('From',[])) if a];labels=','.join(msg.get_all('X-Gmail-Labels',[]));sent=bool(re.search(r'(?:^|[,/])\s*sent(?: mail)?\s*(?:,|$)',labels,re.I));reasons=[]
   if senders!=[owner] or not sent:reasons.append('ambiguous_sent_classification')
   parts=[]
   for part in msg.walk():
    if part.get_content_type()=='text/plain' and part.get_content_disposition()!='attachment':
     try:parts.append(part.get_content())
     except (LookupError,UnicodeError):reasons.append('body_decode_review')
   text=parts[0] if len(parts)==1 and isinstance(parts[0],str) else ''
   if len(parts)!=1:reasons.append('multipart_or_missing_plaintext_review')
   if re.search(r'(?m)^\s*>|^On .{0,200}wrote:|^-{2,}\s*(?:Original|Forwarded) Message|^From:.*@',text,re.I):reasons.append('quoted_reply_chain_review')
   if len(text.split())<min_words:reasons.append('below_word_threshold')
   if not attest:reasons.append('authorship_not_attested')
   h=text_hash(text)
   if h in seen:reasons.append('duplicate_body_review')
   seen.add(h);held=bool(reasons);mid=msg.get('Message-ID','');family=(msg.get('References','').split() or [msg.get('In-Reply-To') or mid or str(index)])[0];sid='mail-'+text_hash(mid if mid else str(index)+h)[:20]
   rows.append({'schema_version':1,'id':sid,'source_id':'family-'+text_hash(family)[:20],'split':'held' if held else 'train','text':text,'language':'en','text_type':'email','authorship':'self_attested' if attest and senders==[owner] else 'ambiguous','held':held,'hold_reason':';'.join(reasons) if held else '', 'metadata':{'source':'local_mbox','sent_classification':'confirmed' if senders==[owner] and sent else 'ambiguous','extracted_body_sha256':h,'quote_handling':'held whole; never silently remove a reply chain'}})
 finally:box.close()
 held_families={r['source_id'] for r in rows if r['held']}
 for row in rows:
  if row['source_id'] in held_families and not row['held']:
   row.update(held=True,split='held',hold_reason='related_family_requires_review')
 return rows
