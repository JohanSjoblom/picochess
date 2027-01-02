"""Approved temporary core fixes, reapplied only to exact recognized source."""
import hashlib
import json
from pathlib import Path

REGISTRY=Path(__file__).with_name('upstream-fixes.json')
# Do not silently drop previously approved fixes; removing one requires an
# explicit reviewed change to this gate as well as regression evidence.
REQUIRED_FIXES={'picochess-700','picochess-701','picochess-706-node-menu','picochess-706-node-limit','picochess-707'}

def registry(path=REGISTRY):
    value=json.loads(Path(path).read_text(encoding='utf-8'))
    if value.get('version')!=1 or not isinstance(value.get('fixes'),list):
        raise ValueError('Unsupported upstream fix register')
    seen=set()
    for fix in value['fixes']:
        name=fix.get('file','');p=Path(name)
        if fix.get('id') in seen or not fix.get('id') or not name or p.is_absolute() or '..' in p.parts:
            raise ValueError('Invalid upstream fix identity/path')
        seen.add(fix['id'])
        if not fix.get('issue') or not fix.get('operations') or not fix.get('tests'):
            raise ValueError('Upstream fix lacks issue, operations or tests: '+fix['id'])
        for op in fix['operations']:
            if not isinstance(op.get('before'),str) or not op['before'] or not isinstance(op.get('after'),str) or not op['after'] or op['before']==op['after']:
                raise ValueError('Invalid upstream fix operation: '+fix['id'])
            alternatives=op.get('equivalent_after',[])
            if not isinstance(alternatives,list) or any(not isinstance(alt,str) or not alt or alt in (op['before'],op['after']) for alt in alternatives) or len(set(alternatives))!=len(alternatives):
                raise ValueError('Invalid upstream fix equivalent: '+fix['id'])
    missing=REQUIRED_FIXES-seen
    if missing:
        raise ValueError('Missing required upstream fixes: '+', '.join(sorted(missing)))
    return value

def apply_fixes(name,data,path=REGISTRY):
    """Return modified bytes plus provenance; caller owns atomic payload writing.

    No fuzzy patching. An already-applied operation can contain the old text,
    so test the full replacement before the original anchor. Unknown source is
    an error, never a reason to silently omit the local correction.
    """
    report=[]
    for fix in registry(path)['fixes']:
        if fix['file']!=name:continue
        before_hash=hashlib.sha256(data).hexdigest();candidate=data;applied=0;present=0
        for index,op in enumerate(fix['operations'],1):
            old,new=op['before'].encode('utf-8'),op['after'].encode('utf-8')
            forms=[new]+[alt.encode('utf-8') for alt in op.get('equivalent_after',[])]
            matches=sum(candidate.count(form) for form in forms)
            if matches==1:
                # The replacement can contain its own original anchor. Remove
                # only that recognized span, then reject any independent stale
                # before/after anchor, including mixed partially applied source.
                matched=next(form for form in forms if candidate.count(form)==1)
                start=candidate.index(matched)
                remaining=candidate[:start]+candidate[start+len(matched):]
                if old in remaining or any(form in remaining for form in forms):
                    raise ValueError(f"Upstream fix {fix['id']} needs review in {name}, operation {index}; mixed original/replacement anchors")
                present+=1
            elif matches==0 and candidate.count(old)==1:
                candidate=candidate.replace(old,new,1);applied+=1
            else:
                raise ValueError(f"Upstream fix {fix['id']} needs review in {name}, operation {index}; local correction was NOT discarded")
        data=candidate
        report.append({'id':fix['id'],'issue':fix['issue'],'file':name,
                       'status':'applied' if applied and not present else 'completed_remaining_operations' if applied else 'already_in_selected_source',
                       'operations_applied':applied,'operations_present':present,
                       'input_sha256':before_hash,'output_sha256':hashlib.sha256(data).hexdigest()})
    return data,report
