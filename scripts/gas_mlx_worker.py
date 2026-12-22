"""Offline single-token multiple choice on synthetic prompts only. Separate MLX env."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import time

os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')


def main(model_dir, jobs, dest, labels):
    from mlx_lm import load
    import mlx.core as mx
    with (model_dir/'model.safetensors').open('rb') as f:
        import hashlib
        digest = hashlib.file_digest(f,'sha256').hexdigest()
    if digest != '392e8d466d56100ada00eb82031fb854297fc9e389b7d303eba3af114e87bce2':
        raise ValueError('Wrong Qwen weights')
    model, tokenizer = load(str(model_dir.resolve(strict=True)))
    data = json.loads(jobs.read_text())
    letters = ('ABCDEFGHIJ' if labels=='letters' else
               'power frequency Voltage fuel weight mode select order both human'.split())
    names = list(data['actions'])
    tokens = [tokenizer.encode(c,add_special_tokens=False) for c in letters]
    if any(len(t)!=1 for t in tokens) or len(names)!=len(letters):
        raise ValueError('Unexpected choices')
    ids = mx.array([t[0] for t in tokens])
    options = '\n'.join(f'{c}. {n} - {data["actions"][n]}' for c,n in zip(letters,names))
    results = {}
    for key,row in data['cases'].items():
        results[key] = {}
        for v,prompt in data['prompts'].items():
            system = prompt+'\n'+options
            if labels=='letters':
                system += '\nRespond with exactly one letter A through J.'
            else:
                system += '\nRespond with one label from: '+', '.join(letters)+'.'
            messages = [dict(role='system',content=system),dict(role='user',content=row)]
            text = tokenizer.apply_chat_template(messages,tokenize=False,add_generation_prompt=True,
                                                 enable_thinking=False)
            inputs = tokenizer.encode(text,add_special_tokens=False)
            if labels=='words':
                inputs += tokenizer.encode('Label:',add_special_tokens=False)
            start = time.perf_counter()
            logits = model(mx.array([inputs]))[0,-1,:]
            index = mx.argmax(logits[ids]).item()
            results[key][v] = dict(pick=names[index],input=len(inputs),output=1,
                                   ms=round((time.perf_counter()-start)*1000,1))
    report = dict(labels=labels,sha256=digest,jobs=sha256(jobs.read_bytes()).hexdigest(),results=results)
    dest.write_text(json.dumps(report,indent=2))
    print(len(results),'cases x',len(data['prompts']),'versions')


if __name__=='__main__':
    p = argparse.ArgumentParser()
    for flag in ['model','jobs','out']:
        p.add_argument('--'+flag,type=Path,required=True)
    p.add_argument('--labels',choices=['words','letters'],default='words')
    args=p.parse_args()
    main(args.model,args.jobs,args.out,args.labels)
