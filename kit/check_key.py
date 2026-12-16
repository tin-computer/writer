#!/usr/bin/env python3
"""Explicit runtime local readability probe. Never emits a credential or length."""
import argparse,os
from vk_keys import present,readable
def main(argv=None):
 p=argparse.ArgumentParser();p.add_argument('--env-only',action='store_true');p.add_argument('--metadata-only',action='store_true',help='Existence metadata only, not a readability assertion');a=p.parse_args(argv)
 found=bool(os.environ.get('RIVER_API_KEY','').strip()) if a.env_only else present() if a.metadata_only else readable()
 print('found' if found else 'missing');return 0 if found else 1
if __name__=='__main__':raise SystemExit(main())
