"""Generate bounded named UCI levels from options the actual engine reports."""

# Static Elo entries of PicoChess's Stockfish profile, without its desktop Auto formula.
STOCKFISH_ELOS = (1600, 2000, 2500, 3000)


def capabilities(options):
    result = {}
    for key in ("UCI_LimitStrength", "UCI_Elo", "Skill Level"):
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
