/* Everything that belongs to one installation is here. The rest of the app is the same for everyone.
 *   libraryUrl  Home server that offers the packs. Empty: the server this app was loaded from.
 *               Another server needs https with a certificate the iPad trusts, and must list this
 *               app in allowed-origins.json. The address can also be changed on the start page.
 *   movedTo     New https address when this app moves to another server. The app then shows a link.
 *   packs       Rows on the start page. The first row whose rule matches takes an engine; the
 *               row with rest:true takes everything else. */
self.PICO_CONFIG={
 libraryUrl:'',
 movedTo:'',
 libraryNote:'Optional: engines, ROMs, artwork, books and voices from your own Home Server.',
 packs:[
  {id:'keepStandard',section:'Engine packs',name:'Built-in Engines',label:'Built-in engines, required',engine:true,required:true,manufacturers:['Standard Engines (A–H)']},
  {id:'keepRetro',name:'Retro',label:'Retro — emulated chess computers with ROMs and artwork',engine:true,category:'retro'},
  {id:'keepModern',name:'Modern',label:'Modern',engine:true,category:'modern'},
  {id:'keepSpecial',name:'Special',label:'Special — historical and other engines',engine:true,rest:true},
  {id:'keepBooks',section:'Shared resources',name:'Opening Books',label:'Opening Books'},
  {id:'keepVoices',name:'Voice Packs',label:'Voice Packs'}
 ]
};

self.PICO_CONFIG.localMarker="local-home-server-mode-marker-not-a-credential-v1";

self.PICO_CONFIG.preferenceAliases={"stockfish19-full":{"target":"a-stockf"},"c-patricia":{"target":"patricia-wasm","levelTransform":"numbered-skill-v1"},"rodent-wasm":{"target":"d-rodent4","levelTransform":"rating-grid-v1"},"patricia-wasm":{"levelTransform":"numbered-skill-v1"}};
self.PICO_CONFIG.cachedEngineAssets=[{key:'cache:/engine/full/stockfish-19-single.js',sha256:'e0e7d840d43fdd3070ff90390573dc75f89ff36798ac94b9daf1e5a83343fd08',size:28260},{key:'cache:/engine/full/stockfish-19-single.wasm',sha256:'991bede2f253ebb08ff01fcc48270f4b9c8e66b12d5bd5f8d6f52eb3e3b3a740',size:99169054}].map(e=>({...e,owners:[{"group":"keepStandard","label":"Stockfish 19 Full"}]}));

self.PICO_CONFIG.defaultPreferences={};
self.PICO_CONFIG.serviceWorkerMessagePrefix="PICO_PWA";

self.PICO_CONFIG.showRestartControl=true;

self.PICO_CONFIG.enginePackPage={};
