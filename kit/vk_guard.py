"""Fall back to the draft when a greedy rewrite runs away; no provider call."""
import re
from collections import Counter

def runaway(draft,rewrite):
 # Greedy decoding sometimes loops until the output cap. A rewrite runs away when it is over twice the draft's
 # length (with 60 words of slack for short drafts), a line of 20 or more characters appears three times, or an
 # 8-word run repeats four times (a loop inside one long line).
 d,r=draft.split(),rewrite.split()
 if len(r)>max(2*len(d),len(d)+60):return str(len(r))+' words against '+str(len(d))+' in the draft'
 n=max(Counter(l.strip() for l in rewrite.splitlines() if len(l.strip())>=20).values(),default=0)
 if n>=3:return 'a line repeats '+str(n)+' times'
 words=[w.lower() for w in re.findall(r'\S+',rewrite)];n=max(Counter(tuple(words[i:i+8]) for i in range(len(words)-7)).values(),default=0)
 if n>=4:return 'an 8-word run repeats '+str(n)+' times'
 return None

def guard(draft,rewrite):
 """Return (text to use, reason or None)."""
 reason=runaway(draft,rewrite);return (draft,reason) if reason else (rewrite.strip(),None)
