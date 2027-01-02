"""Generate bounded named UCI levels from options the actual engine reports."""

# Static Elo entries of PicoChess's Stockfish profile, without its desktop Auto formula.
STOCKFISH_ELOS = (1600, 2000, 2500, 3000)


def capabilities(options):
    result = {}
    for key in ("UCI_LimitStrength", "UCI_Elo", "Skill Level", "Threads"):
        opt = options.get(key)
        if opt and opt.type == "check" and key == "UCI_LimitStrength":
            result[key] = True
        elif (opt and opt.type == "spin" and key != "UCI_LimitStrength"
              and type(opt.min) is int and type(opt.max) is int):
            result[key] = [opt.min, opt.max]
    return result


def levels(caps, stockfish=False):
    result = {"Default": {"UCI_LimitStrength": "false"}
              if caps.get("UCI_LimitStrength") is True else {}}
    def bounds(key, lo, hi):
        p = caps.get(key)
        if (isinstance(p, list) and len(p) == 2 and
                all(type(x) is int for x in p) and lo <= p[0] <= p[1] <= hi):
            return p
        return None

    elo = bounds("UCI_Elo", 100, 10000)
    if caps.get("UCI_LimitStrength") is True and elo:
        lo, hi = elo
        choices = STOCKFISH_ELOS if stockfish else sorted({lo, (lo+hi)//2, hi})
        for rating in choices:
            if lo <= rating <= hi:
                result[f"Elo@{rating}"] = {"UCI_LimitStrength": "true", "UCI_Elo": str(rating)}
    skill = bounds("Skill Level", -100, 100)
    if skill and not stockfish and len(result) == 1:
        lo, hi = skill
        for n in sorted({lo, (lo+hi)//2, hi}):
            result[f"Skill {n}"] = {"Skill Level": str(n)}
    if not stockfish and len(result) == 1 and caps.get("verified_search_depth") is True:
        result = {"Full strength": {"PicoChess_SearchDepth": "0"},
                  "Easy (depth 3)": {"PicoChess_SearchDepth": "3"},
                  "Medium (depth 7)": {"PicoChess_SearchDepth": "7"}}
    return result


def stockfish19_levels(caps):
    """The native Mac A19 level set, gated by exact actual UCI capabilities.

    Existing Android Default and Elo@1600/2000/2500/3000 retain their names.
    The built-in trusted Auto uses PicoChess's original safe rating evaluator.
    Restrict only upper saturation at the actual engine max, as the original
    formula rounds up and may otherwise exceed UCI's advertised bound.
    """
    if caps.get("UCI_LimitStrength") is not True or caps.get("UCI_Elo") != [1320,3190]:
        return levels(caps,stockfish=True)
    threads=caps.get("Threads")
    if not isinstance(threads,list) or len(threads)!=2 or not (threads[0]<=1 and threads[1]>=3):
        return levels(caps,stockfish=True)
    out={"Default":{"UCI_LimitStrength":"false","Threads":"1"},
         "Auto":{"UCI_LimitStrength":"true","UCI_Elo":"min(3190, max(1320, int(auto / 50 + 1) * 50))","Threads":"1"}}
    for rating in [1320,*range(1400,3200,100),3190]:
        out[f"Elo@{rating}"]={"UCI_LimitStrength":"false" if rating==3190 else "true",
                             "UCI_Elo":str(rating),"Threads":"3" if rating==3190 else "2" if rating>=3000 else "1"}
    return out
