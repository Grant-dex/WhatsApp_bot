"""Offline-only intent classifier. Never sends or changes customer state."""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, make_pipeline

# Scope stops to communication. Bare "remove" and equipment stops are ambiguous.
STOP = [
    r"^\s*(?:stop|unsubscribe|opt out|baja|parar|取消订阅|退订|abmelden)[.!。\s]*$",
    r"\b(?:stop|no more)\s+(?:sending|texting|calling|contacting|following up|messaging|the weekly reminders|promos|messages|offers|emails|reminders)\b",
    r"\b(?:don['’]t|do not|never) (?:message|ping|contact|text|call|send (?:me|us) (?:any )?more)\b",
    r"\b(?:unsubscribe me|delete my number|remove (?:me|us) from (?:your |the )?(?:broadcast |mailing |contact )?list|take (?:me|us) off .*list)\b",
    r"(?:请|我要)退订|(?:别|不用|不要|停止|不再)(?:再)?(?:给我)?(?:联系|推送|推新品|发了|发消息|发广告|发信息|发报价)",
    r"\b(?:no me (?:env[ií]en|manden|contacten|escriban)|no quiero recibir|borra.*mi n[uú]mero|darme de baja|elimina.*de .*lista)\b",
    r"\b(?:tirar meu n[uú]mero|n[aã]o quero mais receber|pare de (?:enviar|mandar)|remova.*lista)\b",
    r"\b(?:retirer de .*liste|ne (?:me |nous )?(?:contactez|envoyez|écrivez) plus|désabonn\w*|plus de messages)\b",
    r"\b(?:keine (?:werbung|nachrichten|angebote) mehr|nicht mehr (?:schreiben|kontaktieren)|aus dem verteiler)\b",
    r"احذف رقمي|لا ترسلوا|لا تراسل|إلغاء الاشتراك|أوقف الرسائل",
]


def classifier():
    features = FeatureUnion([
        ('word', TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
        ('char', TfidfVectorizer(analyzer='char', ngram_range=(2, 5), sublinear_tf=True)),
    ])
    return make_pipeline(features, LogisticRegression(alpha=0.25, class_weight='balanced',
                                                      max_iter=500, random_state=42))
