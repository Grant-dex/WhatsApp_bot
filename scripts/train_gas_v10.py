"""Fit the optional local triage head using only synthetic development labels."""
import argparse
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from eval_gas500 import read_data
from gas_intent_v3 import encode


def train(model, dest):
    rows=[r for r in read_data() if r['split']=='development']
    vectors=encode([r['message'] for r in rows],model)
    head=LogisticRegression(alpha=0.25,class_weight='balanced',max_iter=500,random_state=42)
    head.fit(vectors,[r['primary_intent'] for r in rows])
    dest.parent.mkdir(exist_ok=True,parents=True)
    np.savez_compressed(dest,labels=head.classes_,weights=head.coef_,bias=head.intercept_)
    print(len(rows),head.coef_.shape)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--model',required=True,type=Path)
    parser.add_argument('--out',type=Path,default=Path(__file__).resolve().parents[1]/'src/resources/gas-v10.npz')
    args=parser.parse_args()
    train(args.model,args.out)
