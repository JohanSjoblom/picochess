'use strict';
// The six original DOS programs of this package.
const dosRegistry=Object.freeze({
 'kaissa-dos-original':{name:'Kaissa 1.10',create:(...a)=>new LocalDosEngine(...a),load:loadKaissaLocal,importFile:importKaissaLocal},
 'fritz1-dos-original':{name:'Fritz 1.00',create:(...a)=>new FritzDosEngine(...a),load:loadFritzLocal,importFile:importFritzLocal},
 'gambit-dos-original':{name:'Kasparov’s Gambit 1.1',create:(...a)=>new GambitDosEngine(...a),load:loadGambitLocal,importFile:importGambitLocal},
 'battle88-dos-original':{name:'Battle Chess 1988',create:(...a)=>new Battle88DosEngine(...a),load:loadBattle88Local,importFile:importBattle88Local},
 'battle4000-dos-original':{name:'Battle Chess 4000',create:(...a)=>new Battle4000DosEngine(...a),load:loadBattle4000Local,importFile:importBattle4000Local},
 'chessmaster3000-dos-original':{name:'Chessmaster 3000',create:(...a)=>new ChessmasterDosEngine(...a),load:loadChessmasterLocal,importFile:importChessmasterLocal}
});
