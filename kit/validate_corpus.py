#!/usr/bin/env python3
"""Standalone schema validator for the generalized JSONL corpus."""
import argparse,json
from vk_common import Refusal,read_jsonl
from vk_data import validate
def main():
 p=argparse.ArgumentParser();p.add_argument('corpus');p.add_argument('--pairs',action='store_true');a=p.parse_args()
 try:print(json.dumps(validate(read_jsonl(a.corpus),a.pairs)));return 0
 except Refusal as e:print(json.dumps({'valid':False,'fix':str(e)}));return 2
if __name__=='__main__':raise SystemExit(main())
