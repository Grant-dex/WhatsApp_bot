"""Frozen multilingual encoder for offline experiments. No external prediction service."""
from functools import lru_cache
from hashlib import sha256

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import fbeta_score
from sklearn.model_selection import StratifiedKFold, cross_val_predict

HASHES = {
    'tokenizer.json': 'b60b6b43406a48bf3638526314f3d232d97058bc93472ff2de930d43686fa441',
    'model_quantized.onnx': '66fc00f5f29afcaff34092e1bdd20008ca3918265a82fb9695a551e510cc4ebc',
}


@lru_cache(maxsize=1)
def _encoder(directory):
    import onnxruntime as ort
    from tokenizers import Tokenizer
    ort.disable_telemetry_events()
    for name, digest in HASHES.items():
        if sha256((directory/name).read_bytes()).hexdigest() != digest:
            raise ValueError('Invalid file: ' + name)
    tokenizer = Tokenizer.from_file(str(directory/'tokenizer.json')).compile()
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    session = ort.InferenceSession(str(directory/'model_quantized.onnx'), opts,
                                   providers=['CPUExecutionProvider'])
    return tokenizer, session


def encode(messages, directory):
    tokenizer, session = _encoder(directory)
    vectors = []
    # Encode separately so dynamic quantization never mixes test and train samples.
    for msg in messages:
        enc = tokenizer.encode(msg)
        feeds = {name: np.array([values], dtype=np.int64) for name, values in
                 [('input_ids', enc.ids), ('attention_mask', enc.attention_mask),
                  ('token_type_ids', enc.type_ids)]}
        hidden = session.run(['last_hidden_state'], feeds)[0][0]
        vec = hidden[feeds['attention_mask'][0].astype(bool)].mean(axis=0)
        vectors.append(vec / max(np.linalg.norm(vec), 1e-12))
    return np.stack(vectors)


def predict(train, labels, test):
    cv = StratifiedKFold(5, shuffle=True, random_state=42)
    y = np.asarray(labels)
    binary = y == 'opt_out'
    clf = LogisticRegression(alpha=0.25, class_weight='balanced', max_iter=500, random_state=42)
    oof = cross_val_predict(clf, train, binary, cv=cv, method='predict_proba')[:, 1]
    best, threshold = max((fbeta_score(binary, oof >= t, beta=2), t)
                          for t in np.arange(10, 91)/100)
    scores = clf.fit(train, binary).predict_proba(test)[:, 1]
    probs = clf.fit(train, y).predict_proba(test)
    return [dict(top3=clf.classes_[p.argsort()[::-1][:3]].tolist(), flag=bool(s >= threshold),
                 score=float(s)) for p, s in zip(probs, scores, strict=True)], dict(
                     threshold=float(threshold), development_oof_f2=float(best))
