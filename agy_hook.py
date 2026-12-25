"""Antigravity App global hooks. No event logging and no network access."""
import json
import os
from pathlib import Path
import sqlite3
import sys
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import client_sync as sync

def handle(event,dbfile,home):
    kind=event.get('hookEventName')
    if kind not in ('PreInvocation','Stop') or os.environ.get('PEERLINK_CHILD'):return {}
    uid=event.get('conversationId','')
    if not sync.UUID.fullmatch(uid) or (event.get('rootConversationId') or uid)!=uid:return {}
    base=home/'.gemini'/'antigravity'/'brain'
    log=base/uid/'.system_generated'/'logs'/'transcript.jsonl'
    # App versions may report a full or chunked transcript. Never open an
    # event-supplied path. Resolve only the canonical App log for this UUID.
    if not dbfile.is_file():return {}
    if not (base/uid).is_dir():return {}
    db=sqlite3.connect(dbfile.as_uri()+'?mode=rw',uri=True,timeout=1.5)
    try:
        # Don't open a transcript, log or persist anything for unpaired conversations.
        if not db.execute("SELECT 1 FROM client_links WHERE side='agy' AND native=?",(uid,)).fetchone():
            if kind!='PreInvocation' or not (event.get('lastUserInput') or '').strip().startswith(('PeerLink ','<USER_REQUEST>')):return {}
        if not log.resolve().is_relative_to(base.resolve()/uid) or log.resolve()!=base.resolve()/uid/'.system_generated'/'logs'/'transcript.jsonl':return {}
        return sync.agy_event(db,event,log)
    finally:db.close()

def main():
    result={}
    try:
        if not os.environ.get('PEERLINK_CHILD'):
            event=json.loads(sys.stdin.buffer.read(2097153))
            result=handle(event,HERE/'data'/'peerlink.sqlite',Path.home())
    except Exception:
        pass
    sys.stdout.buffer.write(json.dumps(result).encode('ascii')+b'\n')

if __name__=='__main__':main()
