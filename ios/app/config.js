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
