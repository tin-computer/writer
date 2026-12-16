#!/usr/bin/env python3
"""Local release audit. Private baselines are read in memory and never copied."""
import argparse,hashlib,json,re,sys,html,base64
from pathlib import Path
from datetime import datetime

SECRET=re.compile(r'\b(?:rv_[A-Za-z0-9_-]{16,}|sk-[A-Za-z0-9_-]{20,}|AKIA[A-Z0-9]{16})|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')
PRIVATE_PATH=re.compile(r'/Users/[A-Za-z0-9_.-]+/|[A-Z]:\\Users\\[^\\\s]+\\',re.I)
WORDS=re.compile(r"[^\W_]+(?:'[^\W_]+)*",re.UNICODE)
SKIP={'.git','__pycache__','.venv','data','runs','.pytest_cache'}

def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def tokens(s):return WORDS.findall(s.casefold().replace('\u2019',"'"))
def originals(path):
    raw=Path(path).read_text()
    try:d=json.loads(raw)
    except json.JSONDecodeError:d=[json.loads(x) for x in raw.splitlines() if x.strip()]
    def visit(x):
        if isinstance(x,dict):
            if isinstance(x.get('original'),str):yield x['original']
            elif isinstance(x.get('text'),str) and ('authorship' in x or 'source_id' in x):yield x['text']
            for k,v in x.items():
                if k not in {'original','text','rewrite','output','notes','human_choice'}:yield from visit(v)
        elif isinstance(x,list):
            for y in x:yield from visit(y)
    yield from visit(d)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1]);p.add_argument('--private-corpus',type=Path,action='append',default=[]);p.add_argument('--private-terms',type=Path);p.add_argument('--ngram',type=int,default=8);p.add_argument('--max-bytes',type=int,default=5_000_000);p.add_argument('--output',type=Path);a=p.parse_args()
    root=a.root.resolve();out=a.output or root/'SCAN-REPORT.md';baseline=set();private_addresses=set();n=0
    for path in a.private_corpus:
        if path.resolve().is_relative_to(root):raise SystemExit('Private baseline must be outside release folder')
        for text in originals(path):
            n+=1;t=tokens(text);baseline.update(tuple(t[i:i+a.ngram]) for i in range(len(t)-a.ngram+1));private_addresses.update(re.findall(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}',text.casefold()))
    terms=[]
    if a.private_terms:
        if a.private_terms.resolve().is_relative_to(root):raise SystemExit('Private terms must remain outside release')
        terms=[s.strip().casefold() for s in a.private_terms.read_text().splitlines() if s.strip()]
    findings=[];files=[];total=0
    for path in sorted(root.rglob('*')):
        rel=path.relative_to(root)
        if any(x in SKIP for x in rel.parts) or path==out:continue
        if path.is_symlink():findings.append({'file':str(rel),'kind':'symlink_requires_review'});continue
        if not path.is_file():continue
        raw=path.read_bytes();total+=len(raw);files.append({'path':str(rel),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()})
        if len(raw)>a.max_bytes:findings.append({'file':str(rel),'kind':'oversize'})
        try:text=raw.decode('utf-8')
        except UnicodeDecodeError:findings.append({'file':str(rel),'kind':'binary_requires_review'});continue
        decoded=html.unescape(text)
        decoded=re.sub(r'\\u([0-9a-fA-F]{4})',lambda m:chr(int(m.group(1),16)),decoded)
        payloads=re.findall(r'<script\b[^>]*type=["\']application/octet-stream["\'][^>]*>([A-Za-z0-9+/=\s]*)</script>',text,re.I)
        payloads+=re.findall(r'data:[^;,\s]+;base64,([A-Za-z0-9+/=]+)',text)
        for payload in payloads:
            if len(payload)>8_000_000:continue
            try:
                unpacked=base64.b64decode(re.sub(r'\s+','',payload),validate=True).decode('utf-8')
            except (ValueError,UnicodeError):continue
            decoded+='\n'+html.unescape(re.sub(r'\\u([0-9a-fA-F]{4})',lambda m:chr(int(m.group(1),16)),unpacked))
        lower=decoded.casefold()
        for kind,pattern in [('credential_pattern',SECRET),('personal_absolute_path',PRIVATE_PATH),('forbidden_punctuation',re.compile('\u2014'))]:
            for m in pattern.finditer(text if kind=='forbidden_punctuation' else decoded):findings.append({'file':str(rel),'kind':kind,'line':text.count('\n',0,m.start())+1,'match_sha256':digest(m.group())})
        for term in private_addresses|set(terms):
            if re.search(r'(?<!\w)'+re.escape(term)+r'(?!\w)',lower):findings.append({'file':str(rel),'kind':'private_identity','term_sha256':digest(term)})
        t=tokens(decoded);seen={tuple(t[i:i+a.ngram]) for i in range(len(t)-a.ngram+1)};hits=seen&baseline
        if hits:findings.append({'file':str(rel),'kind':'private_corpus_ngram_overlap','count':len(hits),'ngram_hashes':[digest(' '.join(h)) for h in sorted(hits)[:20]]})
    license_present=any((root/n).is_file() for n in ['LICENSE','LICENSE.md','COPYING'])
    if not license_present:findings.append({'file':'.','kind':'license_missing'})
    if total>25_000_000:findings.append({'file':'.','kind':'package_over_25MB'})
    status='PASS' if not findings else 'REVIEW REQUIRED';report={'status':status,'scanned_at':datetime.now().astimezone().isoformat(),'files_scanned':len(files),'total_bytes':total,'max_file_bytes':a.max_bytes,'license_present':license_present,'private_baseline_pieces':n,'private_baseline_ngram_count':len(baseline),'private_term_count':len(terms),'private_addresses_count':len(private_addresses),'ngram_length':a.ngram,'findings':findings,'files':files,'limits':['Local static scan, not proof against every secret or personal reference.','N-gram scan covers only explicitly supplied private baselines.','Excluded runtime data/runs/cache directories are not release assets and must never be shipped.','A license file is presence-checked; dependencies and legal permissions need the included notices.']}
    md=['# Release scan', '',status,'',f"Scanned {len(files)} files, {total} bytes. Private baselines: {n} pieces at {a.ngram}-word overlap; identities checked without recording their text. No network calls or credential reads.",'','```json',json.dumps(report,indent=2,ensure_ascii=True),'```','']
    out.write_text('\n'.join(md));print(json.dumps({k:report[k] for k in ['status','files_scanned','total_bytes','private_baseline_pieces','findings']}));return 0 if not findings else 1
if __name__=='__main__':sys.exit(main())
