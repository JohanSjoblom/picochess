"""Host of one engine family; loaded by the generic adapter."""
import io,sys
from historic_host import send
def create(channel,pn,hooks):
    class PionierHost(pn.UCI):
        def send(self,line): send(channel,line)
        def start(self,limits):
            board=self.board.copy()
            limits=limits.at_skill(self.skill)
            cap=0.35 if limits.infinite or limits.ponder else 4.0
            limits.seconds=cap if limits.seconds is None else min(limits.seconds,cap)
            limits.infinite=False
            limits.ponder=False
            if self.historical:
                if self.adaptive or self.positional or self.safety or self.linked:
                    cls=pn.LinkedGoalSearch if self.linked else pn.EnhancedSearch
                    search=cls(board,limits,self.width,self.send,self.trace,self.trace_depth,
                               self.promotion_review,self.adaptive,self.positional,self.safety,
                               self.safety_depth,self.safety_reserve)
                else:
                    search=pn.HistoricalSearch(board,limits,self.width,self.send,self.trace,self.trace_depth,
                                               self.promotion_review)
            else:
                search=pn.Search(board,limits,self.width,self.send,self.trace,self.tactical_extension)
            self.search=search
            try:
                result=search.run()
                if result not in self.board.legal_moves and not self.board.is_game_over():
                    raise RuntimeError("Pionier returned no legal move")
                self.send(f"bestmove {result.uci() if result else '0000'}")
            finally:
                search.static_scores.cache_clear()
                if isinstance(search,pn.HistoricalSearch):
                    search.models.cache_clear();search.square_results.cache_clear()
                if isinstance(search,pn.EnhancedSearch):search.position_bonus.cache_clear()
                self.search=None
        def handle(self,line):
            # Reuse the desktop protocol parser unchanged for each complete UCI line.
            old=sys.stdin
            try:
                sys.stdin=io.StringIO(line+"\n")
                self.run()
            finally: sys.stdin=old

    return PionierHost()

