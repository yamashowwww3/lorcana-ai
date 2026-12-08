"""Import a deck from the Takara Tomy deck builder (Japanese official site).

  python deck_import.py NAME INK "URL"        -> data/NAME.json

URL is a deck page link such as
https://www.takaratomy.co.jp/products/disneylorcana/deckbuilder/deck/?cs=...&ds=...
`ds` lists the cards: each entry is base-32 text (alphabet below, the digits
1 8 9 0 are random padding) of the digits SSS NNN CCC (set, collector number,
count), last three digits first. This is decode() of the site's useDeck.js and
the reading in DeckView.vue. The card data comes from the site's own API
(card-search/get-cards-from-keys), in the format of data/emerald_steel.json.
"""
import http.cookiejar
import json
import os
import sys
import urllib.parse
import urllib.request

SITE = "https://www.takaratomy.co.jp"
API = SITE + "/products/disneylorcana/api1.0/card-search/"
MAP = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567="
PADDS = "1890"


def decode(txt):
    txt = "".join(ch for ch in txt if ch not in PADDS)
    ret = ""
    for j in range(0, len(txt), 2):
        n1, n2 = MAP.index(txt[j]), MAP.index(txt[j + 1])
        ret = (f"{n2:03d}" if n1 == 0 else str(n1 * 32 + n2)) + ret
        ret = "0" * (-len(ret) % 3) + ret
    return ret


def parse_ds(ds):
    """[(sets_order, collector_number, count)] as DeckView.vue reads them."""
    out = []
    for s in ds.split(","):
        d = decode(s)
        if len(s) == 4:
            ss, cn, num = d[0:2], d[2:5], d[5:6]
        else:
            ss, cn, num = d[0:3], d[3:6], d[6:9]
        so = int(ss) * 100 if int(ss) < 10 else int(ss) * 10
        out.append((so, int(cn), int(num)))
    return out


def fetch_cards(keys):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    hdr = {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Mozilla/5.0",
           "X-Requested-With": "XMLHttpRequest",
           "Referer": SITE + "/products/disneylorcana/deckbuilder/deck/"}
    tok = json.load(op.open(urllib.request.Request(API + "token.json", data=b"", headers=hdr)))["csrf"]
    body = urllib.parse.urlencode({"card_keys": json.dumps(keys)}).encode()
    req = urllib.request.Request(API + "get-cards-from-keys", data=body, headers=dict(hdr, **{"X-CSRF-Token": tok}))
    return json.load(op.open(req))["cards"]


def main():
    name, ink, url = sys.argv[1:4]
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    entries = parse_ds(q["ds"][0])
    cards = fetch_cards([[cn, so] for so, cn, _ in entries])
    out = []
    for so, cn, num in entries:
        c = next(c for c in cards if int(c["collector_number"]) == cn and int(c["sets_order"]) == so)
        c = dict(c)
        c["classifications"] = [x["classification"] if isinstance(x, dict) else x for x in c.get("classifications") or []]
        c["faqs"] = [x["faq"] if isinstance(x, dict) else x for x in c.get("faqs") or []]
        out.append({"count": num, **c})
    deck = {"name": name, "ink": ink, "colors": q.get("cs", [""])[0].split(","), "source": url, "cards": out}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", name + ".json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(deck, f, ensure_ascii=False, indent=1)
    print(f"{path}: {sum(c['count'] for c in out)} cards, {len(out)} kinds")
    for c in out:
        print(f"  {c['count']} x {c['card_name']} - {c['version']} ({c['ink_cost']}) {c['card_file']}")


if __name__ == "__main__":
    main()
