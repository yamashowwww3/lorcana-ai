import random, time, collections, traceback
from engine import Game, DECKS
def total(p):
    return sum(len(x.get("cards",[])) for x in G.pending if G.P[G.active] is p)+len(p.deck)+len(p.hand)+p.ink+len(p.discard)+sum(1+len(c.under) for z in (p.chars,p.items,p.locs) for c in z)
res=collections.Counter(); steps=0; t=time.time(); lens=[]
for s in range(3000):
    g=Game(seed=s); global G; G=g
    r=random.Random(s)
    g.do_mulligan([]); g.do_mulligan([])
    n=0
    try:
        while g.winner is None and n<3000:
            acts=g.legal_actions()
            # bias to non-end to make progress
            a=r.choice(acts)
            if a==('end',) and len(acts)>1 and r.random()<0.7: a=r.choice(acts)
            g.step(a); n+=1
            for i,p in enumerate(g.P):
                assert total(p)==len(DECKS[p.side]), (i,total(p))
    except Exception as e:
        traceback.print_exc(); print('seed',s,g.describe(a)); break
    steps+=n; lens.append(g.turn)
    res[(g.P[g.winner].side if g.winner is not None else None, g.win_reason)]+=1
print(res, 'steps/game',steps/3000,'turns',sum(lens)/len(lens),'sec',time.time()-t)
