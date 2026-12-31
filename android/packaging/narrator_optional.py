"""Validate explicitly optional, rights-filtered narrator banks against an exact local hash inventory."""
import hashlib,json,re
from pathlib import PurePosixPath

BANKS={'clips','nicole-clips'}
class OptionalNarratorError(ValueError): pass

class OptionalNarratorAudit:
    def __init__(self,expected=None):
        if expected is not None and (not isinstance(expected,dict) or any(not isinstance(k,str) or not isinstance(v,str) or not re.fullmatch(r'[0-9a-f]{64}',v or '') for k,v in expected.items())):
            raise OptionalNarratorError('Invalid optional narrator hash inventory')
        self.expected=expected or {};self.files={};self.banks={};self.seen=set()
    def add(self,member,archive):
        n=member.name;parts=n.split('/')
        if n in self.seen:raise OptionalNarratorError('Duplicate narrator archive member: '+n)
        self.seen.add(n)
        if member.isdir():
            if n not in {'narrator-assets',*(f'narrator-assets/{x}' for x in BANKS)}:raise OptionalNarratorError('Unexpected narrator directory: '+n)
            return
        if len(parts)!=3 or parts[0]!='narrator-assets' or parts[1] not in BANKS or not member.isfile() or not 1<=member.size<=1_000_000:
            raise OptionalNarratorError('Invalid optional narrator asset: '+n)
        if not re.fullmatch(r'[A-Za-z0-9_.-]+',parts[2]) or parts[2] in ('.','..'):raise OptionalNarratorError('Unsafe narrator filename: '+n)
        data=archive.extractfile(member).read();digest=hashlib.sha256(data).hexdigest()
        if self.expected.get(n)!=digest:raise OptionalNarratorError('Optional narrator hash mismatch or undeclared asset: '+n)
        self.files[n]=digest
        if parts[-1]=='manifest.json':
            try:bank=json.loads(data)
            except (ValueError,TypeError) as exc:raise OptionalNarratorError('Invalid narrator index: '+n) from exc
            if not isinstance(bank,dict) or not bank:raise OptionalNarratorError('Empty or invalid narrator index: '+n)
            self.banks[parts[1]]=bank
        elif not (parts[-1].endswith('.ogg') and data.startswith(b'OggS')):
            raise OptionalNarratorError('Optional narrator clip is not Ogg: '+n)
    def finish(self):
        required=set()
        for name,bank in self.banks.items():
            for topic,rows in bank.items():
                if not isinstance(topic,str) or not isinstance(rows,list) or not rows:raise OptionalNarratorError('Invalid narrator topic rows')
                for row in rows:
                    file=row.get('file') if isinstance(row,dict) else None
                    if not isinstance(file,str) or not re.fullmatch(r'[A-Za-z0-9_.-]+\.ogg',file) or PurePosixPath(file).name!=file:raise OptionalNarratorError('Invalid narrator clip index entry')
                    path=f'narrator-assets/{name}/{file}'
                    if path in required:raise OptionalNarratorError('Duplicate narrator clip declaration: '+path)
                    required.add(path)
        actual={n for n in self.files if not n.endswith('/manifest.json')}
        if required!=actual:raise OptionalNarratorError('Missing or undeclared optional narrator clips')
        if set(self.files)!=set(self.expected):raise OptionalNarratorError('Optional narrator hash inventory does not match archive')
        if 'clips' in self.banks and 'nicole-clips' in self.banks and not set(self.banks['clips'])<=set(self.banks['nicole-clips']):
            raise OptionalNarratorError('Included narrator motif lists do not agree')
        return len(required)
