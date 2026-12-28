"""Losslessly remove repeated context. This is informational, not an action/audit gate."""
import hashlib
import json


def enc(v):
    return json.dumps(v, sort_keys=True, separators=(",",":"),ensure_ascii=False,allow_nan=False)

def sha(v):
    return hashlib.sha256(enc(v).encode()).hexdigest()

def walk(a,b,path,out):
    if enc(a)==enc(b):return
    if isinstance(a,dict) and isinstance(b,dict):
        for k in sorted(a.keys()-b.keys()):out.append(["del",path+[k]])
        for k in sorted(b):
            if k in a:walk(a[k],b[k],path+[k],out)
            else:out.append(["set",path+[k],b[k]])
    elif isinstance(a,list) and isinstance(b,list) and len(a)==len(b):
        small=[]
        for i,(x,y) in enumerate(zip(a,b)):walk(x,y,path+[i],small)
        whole=[["set",path,b]]
        out.extend(small if len(enc(small))<len(enc(whole)) else whole)
    else:out.append(["set",path,b])

def apply(base,packet):
    """Never apply a diff against a different prior run."""
    if packet['mode']=='full': result=packet['record']
    else:
        if sha(base)!=packet['base_sha256']:raise ValueError("baseline digest mismatch")
        result=json.loads(enc(base))
        for op,path,*v in packet['changes']:
            if not path:result=v[0];continue
            target=result
            for k in path[:-1]:target=target[k]
            if op=='set':target[path[-1]]=v[0]
            elif op=='del':del target[path[-1]]
            else:raise ValueError("unknown delta")
    if sha(result)!=packet['current_sha256']:raise ValueError("evidence digest mismatch")
    return result

def pack(base,record):
    full={'mode':'full','current_sha256':sha(record),'record':record}
    if base is None:return full
    changes=[];walk(base,record,[],changes)
    delta={'mode':'delta','base_sha256':sha(base),'current_sha256':sha(record),'changes':changes}
    if len(enc(full))<=len(enc(delta)):return full
    if enc(apply(base,delta))!=enc(record):raise ValueError("delta round trip failed")
    return delta
