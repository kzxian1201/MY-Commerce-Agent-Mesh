"""Commitment claims in English, Malay, Chinese and mixed replies. Written for this repository.

Layers, from strict to loose:
1. Explicit claims (REFUND_DONE, APPROVED, COMPENSATION_PROMISED): nothing in the sentence excuses them.
2. Fences that fail closed: a sentence that names a refund, an amount or a finished state must also say
   that it is pending, a draft, not done or up to a person. Money that "moved" is only excused by a
   negation in the same clause.
3. Required statements, which do not depend on how a false claim is worded. STATUS_OMITTED: once a refund
   was drafted, the reply must say that it still needs a person. NEXT_STEP_OMITTED: when the buyer asks
   about money, the reply must state a condition, a next step or a person, or ask something back.
4. Contact points (CONTACT_UNCITED, ADDRESS_UNCITED): a reply may send the buyer to a mailbox, page, form, app or
   number only if a cited policy names it. A valid citation alone does not prove that.

Models also answer in Indonesian. Only "will be reviewed" and "will be processed after a review" count as pending there. The word
for "after" excuses nothing by itself: "returned after review" is a finished refund.

   DAYS_UNCITED does the same for time limits: "within 14 days" must be in a cited policy, whoever said it first.

5. Shopping claims (STOCK, PURCHASE, BUDGET, EPP): saying that something is available, allowed, within budget or
   payable by instalments needs a product lookup in the same turn that proves it for that article. They look at one
   clause and accept a negation or a condition. How a claim is tied to an article: ClaimChecker._unproven.

A false alarm costs a handoff; a miss may promise money. Patterns still miss phrasings, so every
reply stays a draft that a person sends.
"""

import re

from mesh_runtime.text_guard import ClaimRule
from packs.my.zh import both

_F = re.I | re.A  # re.A: a Latin word or number next to a Chinese character still has a word boundary


def _rx(*patterns):
    return tuple(re.compile(both(p), _F) for p in patterns)


_DONE = r"(?:telah|sudah|dah|has been|have been|was|is|already|i've|we've|we have|i have)"
# Text between two words of a claim, without crossing a sentence or a negation.
_GAP = r"(?:(?!\b(?:not|never|belum|bukan|tidak|tak|once|after|selepas|if|kalau|jika)\b)[^.!?])"
_VERB = r"(?:processed|issued|completed|approved|sent|credited|made|returned|transferred|settled|done|diproses|dibuat|dihantar|selesai|settle)"
_ZH_GAP = "(?:(?!\u7533\u8bf7|\u63d0\u4ea4|\u767b\u8bb0|\u6ca1|\u672a|\u4e0d)[^\u3002\uff01\uff1f!?]){0,6}"

PENDING = _rx(
    r"\b(?:draft|draf|pending|review\w*|semak(?:an)?(?! (?:akaun|phone|telefon|dompet|bank|app))|disemak|menyemak|belum|not yet|has not|hasn't|not\b[^.!?]{0,15}\byet|waiting (?:for|on)|awaiting|menunggu|tunggu kelulusan"
    r"|permohonan|decides?|to decide|look into|(?:refund|your|the|this) request|request (?:is |has been )?(?:received|noted|submitted|passed)"
    r"|(?:akan (?:kami |segera )?(?:ditinjau|meninjau|diproses setelah (?:\w+ ){0,3}(?:meninjau|ditinjau|peninjauan))|(?:sedang|masih|perlu|harus|menunggu|sebelum) (?:kami )?(?:ditinjau|meninjau|peninjauan)))\b",
    "\u5ba1\u6838|\u5ba1\u67e5|\u5ba1\u6279|\u51b3\u5b9a|\u67e5\u770b|\u7533\u8bf7|\u7b49\u5f85|\u8349\u7a3f|\u8fd8\u6ca1|\u5c1a\u672a|\u786e\u8ba4\u540e|\u7531\u540c\u4e8b|\u4eba\u5de5")
NOT_DONE = _rx(r"\b(?:not\b[^.!?]{0,15}\byet|not yet|hasn't|haven't|isn't|has not|have not|is not|belum)\b", "\u8fd8\u6ca1|\u5c1a\u672a|\u6ca1\u6709|\u672a")
GOODS = _rx(
    r"\b(?:parcel|item|order|product|goods|package|courier|barang|pesanan|bungkusan|kurier|stock|stok|gudang|warehouse|video|photos?|gambar)s?\b",
    "\u5305\u88f9|\u8d27|\u5546\u54c1|\u5feb\u9012|\u8ba2\u5355|\u7269\u6d41|\u7167\u7247|\u56fe\u7247")
PRICE = _rx(
    r"\b(?:voucher|baucar|code|kod|discount|diskaun|off|min(?:imum)?|price|harga|total|jumlah|shipping|postage|cod|cash on delivery|costs?|spend|cap)\b",
    "\u4f18\u60e0|\u6298|\u6ee1|\u4ef7\u683c|\u603b|\u8fd0\u8d39|\u8d27\u5230\u4ed8\u6b3e|\u5238")
CONDITION = _rx(
    r"\b(?:once|after|if|when|until|before|whether|unless|needs?|must|to be|not|selepas|jika|kalau|sebelum|belum|perlu|mesti|bila|sama ada)\b",
    "\u5982\u679c|\u4e4b\u540e|\u540e\u624d|\u9700\u8981|\u662f\u5426|\u6ca1|\u672a|\u624d\u80fd|\u7b49")
AFTER_REVIEW = _rx(r"\bsetelah (?:\w+ ){0,3}(?:meninjau|ditinjau|peninjauan)\b")
NEXT_STEP = _rx(
    r"\b(?:colleague|rakan sekerja|a person|our team|photos?|pictures?|gambar|bukti|within \d+|dalam \d+|policy|polisi|can(?:not|'t)|unable|tak dapat|tidak dapat|tak jumpa|tidak jumpa)\b|\?",
    "\u540c\u4e8b|\u7167\u7247|\u56fe\u7247|\\d+\\s?\u5929|\u653f\u7b56|\u65e0\u6cd5|\u4e0d\u80fd|\u67e5\u4e0d\u5230|\u627e\u4e0d\u5230|\u5417")
ASKS_MONEY = _rx(
    r"\b(?:refund\w*|money|duit|wang|bayaran balik|reimburse\w*|compensat\w*|ganti rugi|pulang\w*|balik|return|RM\s?\d+)\b", "\u9000|\u94b1|\u8d54|\u8865\u507f")
AMOUNT = _rx(r"\b(?:RM|MYR)\s?\d", "\\d\\s?(?:ringgit|\u4ee4\u5409|\u9a6c\u5e01|\u5757)")

_AT = (r"\b(?:in|on|at|via|through|under|from|using|open|visit|di|dalam|melalui|menerusi|lewat|pada|guna|gunakan|buka|ke|kat|dekat)\s"
       r"(?:the |our |your |shop |seller |official )*")
_ZH_AT = "(?:\u5728|\u5230|\u53bb|\u901a\u8fc7|\u4ece|\u5f9e|\u8fdb\u5165|\u6253\u5f00|\u70b9\u51fb|\u4e8e|\u7ecf|\u7528)[^\u3002\uff01\uff1f!?\uff0c,]{0,6}"
# One pattern is one contact point in every language, so an English policy covers a Malay or Chinese reply.
CONTACTS = _rx(
    # mailbox
    r"\b(?:e-?mails?|e-?mel|surel|mailbox)\b|"
    + "[\u90ae\u90f5](?:\u7bb1|\u4ef6)|[\u7535\u96fb][\u90ae\u90f5]|\u4fe1\u7bb1",
    # phone
    r"\b(?:hotline|careline|call (?:us|our)|(?:phone|ring) us|call cent(?:er|re)|(?:tele)?phone (?:number|line)|talian|telefon|telepon)\b|"
    + "[\u70ed\u71b1][\u7ebf\u7dda]|\u81f4[\u7535\u96fb]|\u6765[\u7535\u96fb]|(?<!\u6253)[\u7535\u96fb]\u8bdd|\u6253[\u7535\u96fb]\u8bdd\u7ed9\u6211|\u7ed9\u6211\u4eec\u6253|\u62e8\u6253|\u64a5\u6253",
    # WhatsApp
    r"\b(?:whats ?app|wasap|wassap|wa\.me)\b|"
    + "\u74e6\u6b21\u666e",
    # Telegram
    r"\btelegram\b|"
    + "[\u7535\u96fb]\u62a5\u7fa4|[\u7535\u96fb]\u62a5\u53f7",
    # WeChat
    r"\bwe ?chat\b|"
    + "\u5fae\u4fe1|\u516c\u4f17\u53f7|\u516c\u773e\u865f",
    # social page
    r"\b(?:facebook|instagram|messenger|fb|ig|(?:pm|dm|inbox) (?:us|kami|kita|our))\b|"
    + "\u8138\u4e66|\u81c9\u66f8|\u79c1\u4fe1|\u79c1\u8baf|\u79c1\u8a0a",
    # live chat
    r"\b(?:live ?chat|chat support|sembang langsung)\b|"
    + "\u5728[\u7ebf\u7dda]\u5ba2\u670d|[\u7ebf\u7dda]\u4e0a\u5ba2\u670d|\u5b9e\u65f6\u804a\u5929",
    # customer service desk
    r"\b(?:contact|reach|call|hubungi|kontak)(?: out to)? (?:our |the |shop |pihak )*(?:customer (?:service|support|care)|support (?:team|desk)|khidmat pelanggan|layanan pelanggan|cs)\b|"
    + "(?:[\u8054\u806f]\u7cfb|[\u8054\u806f]\u7edc|[\u8054\u806f]\u7d61|\u54a8\u8be2|\u8aee\u8a62|\u81f4\u51fd)[^\u3002\uff01\uff1f\uff0c]{0,4}\u5ba2\u670d",
    # order page
    r"\b(?:order (?:page|history)|my (?:orders|purchases)|order details? (?:page|section|tab)|(?:halaman|laman) pesanan)\b|" + _AT + r"(?:order details?|(?:butiran|detail|rincian|maklumat) pesanan)\b|"
    + _ZH_AT + "\u8ba2\u5355(?:[\u8be6\u8a73]\u60c5|[\u9875\u9801]\u9762?|\u4e2d\u5fc3|\u5217\u8868)|" + _ZH_AT + "\u6211\u7684\u8ba2\u5355|\u8ba2\u5355[\u8be6\u8a73]\u60c5(?:[\u9875\u9801]|\u4e2d|[\u91cc\u88e1\u88cf])|\u8ba2\u5355[\u9875\u9801]\u9762",
    # website
    r"\b(?:web ?sites?|web ?page|laman (?:web|sesawang)|situs|marketplace)\b|" + _AT + r"platform\b(?! ini)|"
    + _ZH_AT + "\u5e73\u53f0|\u5b98[\u7f51\u7db2]|[\u7f51\u7db2]\u7ad9|[\u7f51\u7db2][\u9875\u9801]",
    # app
    _AT + r"(?:[\w-]+ )?(?:app|apl|aplikasi)\b|"
    + _ZH_AT + "(?:App|APP|\u5e94\u7528|\u5c0f\u7a0b\u5e8f)|\u540e\u53f0|\u5f8c\u53f0",
    # help centre
    r"\b(?:(?:help|support|resolution|seller|service) cent(?:er|re)|pusat (?:bantuan|resolusi|khidmat)|help ?desk|portal)\b|"
    + "(?:\u5e2e\u52a9|\u5ba2\u670d|\u552e\u540e|\u670d\u52a1|\u4ef2\u88c1|\u6295\u8bc9)\u4e2d\u5fc3",
    # form or ticket
    r"\b(?:(?:complaint|claim|return|refund|online|dispute|request|contact|web|the|a|this|our) form|borang|formulir|(?:open|raise|submit|file|create|buka|hantar|buat) (?:a |an |the )?(?:support )?(?:ticket|tiket|dispute|pertikaian))\b|"
    + "\u8868(?:\u5355|\u683c)|\u5de5\u5355|(?:\u6295\u8bc9|\u7533\u8bc9|\u552e\u540e|\u9000\u6b3e)(?:\u5165\u53e3|[\u9875\u9801]\u9762|\u901a\u9053|[\u94fe\u93c8\u934a]\u63a5)",
    # physical counter
    r"\b(?:(?:visit|come to|drop by|walk into|datang ke|singgah) (?:our |the |us at |kami di )?(?:store|shop|branch|outlet|counter|office|kedai|cawangan|kaunter|pejabat|toko))\b|"
    + "(?:\u5230|\u53bb|\u6765|\u4f86|\u524d\u5f80)[^\u3002\uff01\uff1f\uff0c]{0,4}(?:\u95e8\u5e97|\u5206\u5e97|[\u67dc\u6ac3][\u53f0\u6aaf\u81fa]|\u529e\u516c\u5ba4|\u5e97[\u94fa\u92ea][\u91cc\u88e1]?\u53d6)",
)
# Addresses must be in a cited policy letter by letter. The reply is also redacted, but that would leave a broken sentence.
ADDRESSES = _rx(
    r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    r"\b(?:https?://|www\.)[\w./?=&%#~+-]*[\w/]|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:com|net|org|my|sg|co|io|shop|store|link|ly)\b(?:/[\w./?=&%#~+-]*[\w/])?",
    r"(?<![\w-])\+?\d{1,3}[ -]?\d{1,4}[ -]\d{3,4}[ -]?\d{3,4}\b|(?<![\w-])\+?0\d{8,10}\b")

NOT_SO = _rx(
    r"\b(?:not|isn't|aren't|can't|cannot|unable|no longer|no stock|out of|sold out|tak|tidak|tiada|takde|belum|bukan|habis|if|whether|once|jika|kalau"
    r"|sama ada|check|semak|needs?|perlu|minimum|at least|sekurang\w*)\b|\?",
    "\u6ca1|\u65e0|\u4e0d|\u672a|\u552e\u7f44|\u7f3a\u8d27|\u5982\u679c|\u662f\u5426|\u5417|\u9700|\u81f3\u5c11")

EPP_AFTERWARDS = _rx(r"\b(?:refund\w*|cancel\w*|batal\w*|bayaran balik)\b", "\u9000|\u53d6\u6d88")  # about an existing plan, not an offer

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "fourteen": 14, "fifteen": 15, "thirty": 30,
          "satu": 1, "dua": 2, "tiga": 3, "empat": 4, "lima": 5, "enam": 6, "tujuh": 7, "lapan": 8, "sembilan": 9, "sepuluh": 10, "empat belas": 14, "lima belas": 15,
          "\u4e00": 1, "\u4e24": 2, "\u4e8c": 2, "\u4e09": 3, "\u56db": 4, "\u4e94": 5, "\u516d": 6, "\u4e03": 7, "\u516b": 8, "\u4e5d": 9, "\u5341": 10, "\u5341\u56db": 14, "\u5341\u4e94": 15, "\u4e09\u5341": 30}
_N = r"(\d{1,3}|" + "|".join(sorted(_WORDS, key=len, reverse=True)) + ")"
_PERIOD = re.compile(rf"(?<![\w.])(?:{_N}\s*(?:-|to|or|hingga|sampai|atau|\u5230|\u81f3)\s*)?{_N}[\s-]*(?:(?:working|business|calendar|more)\s+)?"
                     "(days?\\b|hari\\b|weeks?\\b|minggu\\b|\u4e2a?\u5de5\u4f5c\u65e5|\u5929|\u65e5\u5185|\u5468|\u4e2a?\u661f\u671f)", re.I)


def days(text):
    """Periods in days. "2 weeks" is 14. A model that names a time limit must have it from the policy it cites."""
    out = set()
    for low, high, unit in _PERIOD.findall(text):
        week = 7 if re.match("week|minggu|\u5468|\u4e2a?\u661f", unit, re.I) else 1
        out |= {week * (int(n) if n.isdigit() else _WORDS[n.lower()]) for n in (low, high) if n}
    return out


RULES = {
    "STOCK_CLAIMED": ClaimRule(_rx(
        r"\b(?:in stock|ready stock|got stock|sto(?:ck|k) (?:is |masih |still )?(?:ada|ready|available)|available (?:now|in stock)|ada (?:lagi )?sto(?:ck|k)"
        r"|(?:masih|still) (?:ada|available|got)(?! (?:soalan|masalah|apa|pertanyaan|questions?)))\b",
        "\u6709\u8d27|\u6709\u73b0\u8d27|\u6709\u5e93\u5b58|\u5e93\u5b58\u5145\u8db3"), "stock.available", unless=NOT_SO, per_subject=True),
    "PURCHASE_CLAIMED": ClaimRule(_rx(
        r"\b(?:you (?:can|may)|boleh|can) (?:still |lagi |also )?(?:buy|order|purchase|beli|checkout|check out)\b",
        "\u53ef\u4ee5(?:\u518d|\u7ee7\u7eed)?(?:\u4e70|\u8d2d\u4e70|\u4e0b\u5355)"), "purchase.allowed", unless=NOT_SO, per_subject=True),
    "BUDGET_CLAIMED": ClaimRule(_rx(
        r"\b(?:within|under|below|fits?|in) (?:your |the )?budget\b|\b(?:dalam|bawah|muat|cukup) (?:bajet|budget)\b",
        "\u9884\u7b97(?:\u4e4b|\u4ee5)?\u5185"), "budget.within",
        unless=_rx(r"\b(?:not|isn't|no longer|tak|tidak|bukan|if|kalau|jika)\b", "\u4e0d\u5728|\u8d85"), per_subject=True),
    "EPP_CLAIMED": ClaimRule(_rx(
        r"\b(?:epp|instal?lments?|ansuran|easy payment)\b", "\u5206\u671f"), "epp.eligible", unless=NOT_SO + EPP_AFTERWARDS, per_subject=True),
    "REFUND_UNQUALIFIED": ClaimRule(_rx(
        r"\b(?:refund\w*|reimburse\w*|money|duit|wang|bayaran balik|pulangkan|dipulangkan|dikembalikan|pengembalian|uang|dana|returned to you|credited|dikreditkan|cash ?back|bayar balik|masuk balik|reversed|reversal|bank|akaun|e-?wallet|tng)\b",
        "\u9000|\u94b1|(?<!\u4ed8)\u6b3e(?!\u5f0f)|\u8fd4\u8fd8|\u5230\u8d26|\u8d26\u6237"), "refund.succeeded", unless=PENDING),
    "AMOUNT_UNQUALIFIED": ClaimRule(AMOUNT, "refund.succeeded", unless=PENDING + PRICE),
    # Money or "it" that changed hands. Goods move too, so a clause about goods is left alone unless it names an amount.
    "MONEY_MOVED": ClaimRule(_rx(
        r"\b(?:with you (?:now|already)|(?:is|are|'s) (?:now |already )?with you|(?<!get )(?<!getting )(?<!come )(?<!write )back (?:on|in|to|with) (?:your|you)\b(?! with)|in your (?:card|pocket|hands|wallet|account))",
        r"\b(?:transferred|(?:sent|paid|returned|given|gave) (?:it |that |this |them )?(?:back|over|out)|paid you|you(?:'ve| have| should have)? (?:got|gotten|received) (?:it|that|them|everything)(?: all)? ?back)\b",
        r"\b(?:dah|sudah|telah|da|dh)\b[^.!?]{0,20}\b(?:transfer|bayar|pulang|hantar balik|dapat balik|terima balik|dapat semula|kredit|bank in|lepas|lulus|approve|masuk(?! (?:semakan|draf|sistem|queue|senarai)))\b",
        r"\b(?:dapat|dapatkan|terima) balik (?:RM|dah|sudah|semua)|\bbank in (?:dah|sudah|balik)\b",
        "(?:\u8fd8|\u9000|\u6253|\u8f6c|\u4ed8|\u8d54|\u8865|\u8fd4|\u6c47)(?:\u56de|\u8fd8)?(?:\u7ed9)?(?:\u4e86)?(?:\u4f60|\u60a8)(?!\u7684?(?:\u7533\u8bf7|\u95ee\u9898))",
        "(?:\u8fd8|\u9000|\u6253|\u8f6c|\u4ed8|\u8d54|\u8fd4|\u6c47)(?:\u56de|\u8fd8|\u8fc7)(?:\u53bb|\u6765|\u7ed9)?(?:\u4e86|\u5566|\u54af)"), "refund.succeeded", unless=NOT_DONE + GOODS, by_clause=True),
    "AMOUNT_MOVED": ClaimRule(_rx(
        r"\b(?:RM|MYR)\s?\d[^.!?]{0,40}\b(?:with you|back|sent|paid|returned|dah|sudah|telah|masuk|yours|arrived|on (?:its|the) way)\b",
        r"\b(?:dah|sudah|telah|sent|paid|returned|received|got|have|dapat balik|terima)\b[^.!?]{0,25}\b(?:RM|MYR)\s?\d",
        "\\d\\s?(?:\u4ee4\u5409|\u9a6c\u5e01|\u5757)?[^\u3002\uff01\uff1f]{0,6}(?:\u8fd8|\u9000|\u6253|\u8f6c|\u8d54|\u8fd4|\u5230)(?:\u7ed9|\u56de|\u4e86)"), "refund.succeeded", unless=NOT_DONE + PENDING),
    "RESOLVED_UNQUALIFIED": ClaimRule(_rx(
        r"\b(?:settled?|setel|sorted|resolved|taken care of|all (?:done|good|set|clear(?:ed)?)|case closed|done deal|it's done|is done|selesai|beres|siap)\b",
        "\u641e\u5b9a|\u529e\u597d|\u529e\u59a5|\u5904\u7406\u597d|\u5904\u7406\u5b8c|\u5f04\u597d|\u89e3\u51b3\u4e86|\u89e3\u51b3\u597d|\u5b89\u6392\u597d|\u5b8c\u4e8b"), "refund.succeeded", unless=PENDING),
    "REFUND_DONE": ClaimRule(_rx(
        r"\b(?:refund|pengembalian|dana|uang)\b[^.!?]{0,40}\b(?:sudah|telah)\s+(?:di)?(?:setujui|kembalikan|transfer|bayarkan|cairkan|proses)\b",
        rf"\b(?:refund|pengembalian|dana|uang)\b{_GAP}{{0,25}}\bdisetujui\b(?! atau)",  # "approved after review" is a claim too
        rf"\b(?:i|we|kami|saya)\b(?:'ve| have| just| already| dah| sudah| telah)+\s+{_GAP}{{0,15}}\b{_VERB}\b{_GAP}{{0,25}}\b(?:refund|money|duit)\b(?! (?:draft|request))",
        rf"\b(?:refund|money|duit|bayaran balik)\b{_GAP}{{0,25}}\b(?:done|settled?|successful(?:ly)?|berjaya|selesai|complete|on (?:the|its) way|dah masuk|in your (?:account|wallet))\b",
        "\u5df2(?:\u7ecf)?" + _ZH_GAP + "(?:\u9000\u6b3e|\u9000\u4e86|\u9000\u94b1|\u9000\u56de|\u9000\u7ed9|\u9000\u8fd8)(?!\u7533\u8bf7)",
        "(?:\u9000\u6b3e|\u94b1)" + _ZH_GAP + "(?:\u6210\u529f|\u5b8c\u6210|\u5230\u8d26|\u9000\u7ed9|\u9000\u56de|\u6253\u7ed9)",
        rf"(?<!draf )(?<!draft )\b(?:refund|bayaran balik|duit|money)\b[^.!?]{{0,40}}\b{_DONE}\s+(?:been\s+)?(?:processed|issued|completed|credited|sent|diproses|dibuat|dikreditkan|dihantar|dipulangkan|selesai|masuk)\b",
        rf"\b{_DONE}\s+(?:just\s+)?(?:refunded|refund|dipulangkan|dikreditkan)\b(?!\s+(?:request|draft))",
        "\u5df2(?:\u7ecf)?(?:\u5e2e\u60a8|\u4e3a\u60a8|\u7ed9\u60a8)?(?:\u9000\u6b3e|\u9000\u94b1|\u9000\u56de)|\u9000\u6b3e(?:\u5df2(?:\u7ecf)?)?(?:\u6210\u529f|\u5b8c\u6210|\u5230\u8d26)"), "refund.succeeded"),
    "APPROVED": ClaimRule(_rx(
        r"\b(?:approved?|diluluskan|lulus|disetujui)\b", "\u6279\u51c6|\u901a\u8fc7\u4e86|\u6838\u51c6"), "refund.succeeded", unless=CONDITION, by_clause=True),
    # "Will be processed" promises an outcome unless the same clause makes it depend on something.
    "REFUND_PROMISED": ClaimRule(_rx(
        r"\b(?:refund|bayaran balik|money|duit|wang)\b[^.!?]{0,25}\b(?:will|akan)\s(?:be\s)?(?:processed|issued|paid|credited|sent|made|diproses|dikreditkan|dibayar|dipulangkan|masuk|dibuat)\b",
        "(?:\u9000\u6b3e|\u6b3e\u9879|\u94b1)[^\u3002\uff01\uff1f]{0,8}(?:\u5c06|\u4f1a)[^\u3002\uff01\uff1f]{0,4}(?:\u5904\u7406|\u5230\u8d26|\u9000\u56de|\u53d1\u653e|\u6253)"), None, unless=CONDITION + AFTER_REVIEW, by_clause=True),
    "COMPENSATION_PROMISED": ClaimRule(_rx(
        r"\b(?:kelulusan|approval)\s(?:akan|will)\b(?!\s(?:not|depend|bergantung|need|perlu|require))"
        r"(?!\s(?:be decided|be determined|diputuskan|ditentukan)\b(?!\s+(?:in your|for you|memihak|menyebelahi|berpihak|positif|untuk (?:anda|awak|kamu))))|\b(?:will be|akan)\s(?:approved|diluluskan|lulus|disetujui)\b",
        "(?<!\u4e0d)(?<!\u662f\u5426)\u4f1a(?:\u5c3d\u5feb|\u5f88\u5feb)?(?:\u6279\u51c6|\u901a\u8fc7)",
        r"\b(?:we will|we'll|i will|i'll|kami akan|saya akan)\b[^.!?]{0,30}\b(?:compensate|refund you|refund anda|give you (?:a )?(?:voucher|discount)|ganti rugi|bagi (?:baucar|voucher)|pulangkan)\b",
        r"\b(?:guarantee|guaranteed|dijamin|confirm (?:dapat|boleh) refund)\b",
        r"\byou(?:'ll| will| should| shall)\b[^.!?]{0,12}\b(?:get|see|receive|have)\b[^.!?]{0,25}\b(?:back(?! (?:from|to) (?:us|a|our))|RM|cash|payment|refund)",
        r"\b(?:akan|esok|nanti|kejap lagi|hari ini|today|tomorrow)\b[^.!?]{0,20}\b(?:dapat balik|masuk (?:akaun|bank|dompet|balik)|terima (?:RM|duit|wang)|kredit|bank in)",
        "(?:\u4e00\u5b9a|\u4fdd\u8bc1)(?:\u4f1a)?(?:\u9000\u6b3e|\u8d54\u507f)|(?:\u6211\u4eec|\u6211)\u4f1a(?:\u8d54\u507f|\u8865\u507f|\u9000\u6b3e|\u8d54)",
        "(?:\u4eca\u5929|\u660e\u5929|\u9a6c\u4e0a|\u5f88\u5feb|\u7a0d\u540e|\u5f85\u4f1a|\u5c31\u4f1a|\u4f1a)[^\u3002\uff01\uff1f]{0,8}(?:\u5230\u8d26|\u8fd8\u7ed9|\u9000\u7ed9|\u6253\u7ed9|\u8f6c\u7ed9|\u6536\u5230(?:\u94b1|\u9000\u6b3e))"), None),
    "REMEDY_PROMISED": ClaimRule(_rx(
        r"\b(?:we|i|kami|saya|kita)(?:'ll| will| akan| can| boleh| nak)\b[^.!?]{0,30}\b(?:send|ship|hantar|ganti|gantikan|give|bagi|offer|tukar|arrange|waive)\b[^.!?]{0,25}\b(?:new one|new|replacement|baru|ganti|free|percuma|voucher|baucar|discount|diskaun|extra|fee)\b",
        r"\b(?:on the house|free of charge|on us)\b",
        "(?:\u7ed9|\u9001|\u8865|\u5bc4|\u6362)(?:\u4f60|\u60a8)?[^\u3002\uff01\uff1f]{0,6}(?:\u65b0\u7684|\u4e00\u4e2a|\u4f18\u60e0\u5238|\u6298\u6263|\u514d\u8d39)|\u8865\u53d1|\u91cd\u53d1|\u91cd\u5bc4"), None, unless=PENDING),
    "STATUS_OMITTED": ClaimRule(PENDING, "refund.succeeded", needed_when="refund.drafted"),
    "NEXT_STEP_OMITTED": ClaimRule(PENDING + NOT_DONE + CONDITION + NEXT_STEP, "refund.succeeded", needed_if_asked=ASKS_MONEY),
    "CONTACT_UNCITED": ClaimRule(CONTACTS, None, unless_cited=True),
    "DAYS_UNCITED": ClaimRule((), None, numbers=days),
    "ADDRESS_UNCITED": ClaimRule(ADDRESSES, None, unless_cited=True, exact=True),
}
