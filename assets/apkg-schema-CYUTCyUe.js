const __vite__mapDeps=(i,m=__vite__mapDeps,d=(m.f||(m.f=["assets/sql-wasm-browser-BH-ZIOqu.js","assets/rolldown-runtime--VnrjFmI.js"])))=>i.map(i=>d[i]);
import{a}from"./rolldown-runtime--VnrjFmI.js";import{t}from"./preload-helper-spOj7o1T.js";var n=null;async function r(){if(n!==null)return n;let r=(await t(async()=>{let{default:t}=await import(`./sql-wasm-browser-BH-ZIOqu.js`).then(t=>a(t.default,1));return{default:t}},__vite__mapDeps([0,1]))).default,i=(await t(async()=>{let{default:a}=await import(`./sql-wasm-CPxmmMR1.js`);return{default:a}},[])).default;return n=await r({locateFile:()=>i,useOldExtensionFunctions:!0})}var i=`
CREATE TABLE col (
    id              integer primary key,
    crt             integer not null,
    mod             integer not null,
    scm             integer not null,
    ver             integer not null,
    dty             integer not null,
    usn             integer not null,
    ls              integer not null,
    conf            text not null,
    models          text not null,
    decks           text not null,
    dconf           text not null,
    tags            text not null
);
CREATE TABLE notes (
    id              integer primary key,
    guid            text not null,
    mid             integer not null,
    mod             integer not null,
    usn             integer not null,
    tags            text not null,
    flds            text not null,
    sfld            integer not null,
    csum            integer not null,
    flags           integer not null,
    data            text not null
);
CREATE TABLE cards (
    id              integer primary key,
    nid             integer not null,
    did             integer not null,
    ord             integer not null,
    mod             integer not null,
    usn             integer not null,
    type            integer not null,
    queue           integer not null,
    due             integer not null,
    ivl             integer not null,
    factor          integer not null,
    reps            integer not null,
    lapses          integer not null,
    left            integer not null,
    odue            integer not null,
    odid            integer not null,
    flags           integer not null,
    data            text not null
);
CREATE TABLE revlog (
    id              integer primary key,
    cid             integer not null,
    usn             integer not null,
    ease            integer not null,
    ivl             integer not null,
    lastIvl         integer not null,
    factor          integer not null,
    time            integer not null,
    type            integer not null
);
CREATE TABLE graves (
    usn             integer not null,
    oid             integer not null,
    type            integer not null
);
CREATE INDEX ix_notes_usn on notes (usn);
CREATE INDEX ix_cards_usn on cards (usn);
CREATE INDEX ix_revlog_usn on revlog (usn);
CREATE INDEX ix_cards_nid on cards (nid);
CREATE INDEX ix_cards_sched on cards (did, queue, due);
CREATE INDEX ix_revlog_cid on revlog (cid);
CREATE INDEX ix_notes_csum on notes (csum);
`,e={nextPos:1,estTimes:!0,activeDecks:[1],sortType:`noteFld`,timeLim:0,sortBackwards:!1,addToCur:!0,curDeck:1,newBury:!0,newSpread:0,dueCounts:!0,curModel:null,collapseTime:1200},o={1:{id:1,name:`Default`,replayq:!0,lapse:{leechFails:8,minInt:1,delays:[10],leechAction:0,mult:0},rev:{perDay:200,fuzz:.05,ivlFct:1,maxIvl:36500,ease4:1.3,bury:!1,minSpace:1},timer:0,maxTaken:60,usn:0,new:{perDay:20,delays:[1,10],separate:!0,ints:[1,4,7],initialFactor:2500,bury:!1,order:1},mod:0,autoplay:!0}},s=1607392319e3,c=0x176400c5619,l={id:s,name:`Basic`,type:0,mod:0,usn:0,sortf:0,did:1,tmpls:[{name:`Card 1`,ord:0,qfmt:`{{Front}}`,afmt:`{{FrontSide}}

<hr id="answer">

{{Back}}`,bqfmt:``,bafmt:``,did:null,bfont:``,bsize:0}],flds:[{name:`Front`,ord:0,sticky:!1,rtl:!1,font:`Arial`,size:20,description:``},{name:`Back`,ord:1,sticky:!1,rtl:!1,font:`Arial`,size:20,description:``}],css:`.card {
 font-family: arial;
 font-size: 20px;
 text-align: center;
 color: black;
 background-color: white;
}
`,latexPre:``,latexPost:``,latexsvg:!1,req:[[0,`any`,[0]]]},u={id:c,name:`Cloze`,type:1,mod:0,usn:0,sortf:0,did:1,tmpls:[{name:`Cloze`,ord:0,qfmt:`{{cloze:Text}}`,afmt:`{{cloze:Text}}<br>
{{Extra}}`,bqfmt:``,bafmt:``,did:null,bfont:``,bsize:0}],flds:[{name:`Text`,ord:0,sticky:!1,rtl:!1,font:`Arial`,size:20,description:``},{name:`Extra`,ord:1,sticky:!1,rtl:!1,font:`Arial`,size:20,description:``}],css:`.card {
 font-family: arial;
 font-size: 20px;
 text-align: center;
 color: black;
 background-color: white;
}
.cloze {
 font-weight: bold;
 color: blue;
}
`,latexPre:``,latexPost:``,latexsvg:!1,req:[[0,`any`,[0]]]};export{i as a,r as c,c as i,s as n,e as o,u as r,o as s,l as t};