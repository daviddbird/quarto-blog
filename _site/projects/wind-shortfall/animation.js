// The wind shortfall animation, shared by the page and the LinkedIn video.
//
// WindShortfall.scene(data) returns draw(ctx, t), a pure function of time in seconds on a
// 1080 x 1350 canvas. The video films all of it. The page shows part of the same drawing
// (map and chart, or the map alone on a phone) and puts the words in HTML.
//
// data: D hourly GB totals (f forecast, m metered, c switched off, MW), G wind grid
// (u, v in m/s), F wind farms (hourly MW switched off), LAND coastline rings of lon, lat.
// Built by python -m src.wind_shortfall.animation_data
(function(){
function scene({D,G,F,LAND},streaks=620){
const W=1080,H=1350,L=64,R=1016;
const C={paper:'#f6efe5',ink:'#1f2a37',muted:'#56616f',grid:'#d9d2c4',blue:'#235a8c',amber:'#ee9a3f',rust:'#c65d1b',card:'#ffffff',amberPanel:'#ffeed8',bluePanel:'#dfecf5'};
const INTRO=2.2,SWEEP=20,HOLD=6,DUR=INTRO+SWEEP+HOLD;
const N=D.length,DAYS=['Tue 24','Wed 25','Thu 26','Fri 27'];
const sans=(s,w=400)=>`${w} ${s}px Inter`,serif=s=>`700 ${s}px "Source Serif 4"`;
const cum=k=>{let a=[0];for(const d of D)a.push(a[a.length-1]+k(d)/1000);return a};
const GAP=cum(d=>d.f-d.m),OFF=cum(d=>d.c);
const lerp=(a,x)=>{const i=Math.min(Math.floor(x),a.length-2);return a[i]+(a[i+1]-a[i])*(x-i)};
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v));
const at=(k,x)=>{const p=clamp(x-.5,0,N-1),i=Math.min(Math.floor(p),N-2);return k(D[i])+(k(D[i+1])-k(D[i]))*(p-i)};
const hourAt=t=>clamp((t-INTRO)/SWEEP)*N, endAt=t=>clamp((t-INTRO-SWEEP)/.8);
const CAP=[ // from this hour: caption with the chart, caption for the map alone (phones)
 [0,'Blue reached the grid. Amber was told to switch off.','Each amber circle is a wind farm told to turn down.'],
 [18,'A real shortfall overnight, of up to 2 GW.'],[26,'More wind was available than forecast.'],
 [54,'Amber climbs again as more is switched off.','The circles grow again as more is switched off.'],
 [66,'Over 5 GW switched off at the evening peak.'],[71,'Overnight, available wind beats the forecast.'],
 [83,'The wind drops, and less is switched off.'],[91,'Almost nothing is switched off now.']];
function text(c,s,x,y,f,col,al='left'){c.font=f;c.fillStyle=col;c.textAlign=al;c.fillText(s,x,y)}

// ---- map: Web Mercator, wind field, moving streaks, circles
const M={x:64,y:270,w:540,h:770,lon0:-9.5,lat0:49.85};M.s=M.w/13.65;
const merc=a=>Math.log(Math.tan(Math.PI/4+a*Math.PI/360))*180/Math.PI,MY0=merc(M.lat0);
const mx=o=>M.x+(o-M.lon0)*M.s,my=a=>M.y+M.h-(merc(a)-MY0)*M.s;
const ilon=x=>(x-M.x)/M.s+M.lon0,ilat=y=>(Math.atan(Math.exp(((M.y+M.h-y)/M.s+MY0)*Math.PI/180))*360/Math.PI)-90;
const nx=G.lons.length,ny=G.lats.length,np=nx*ny;
const mean=k=>{const o=new Float32Array(np);for(const r of G[k])for(let i=0;i<np;i++)o[i]+=r[i]/N;return o};
const MU=mean('u'),MV=mean('v'),MS=new Float32Array(np);for(let k=0;k<N;k++)for(let i=0;i<np;i++)MS[i]+=Math.hypot(G.u[k][i],G.v[k][i])/N;
const cache=new Map();
function field(t){ // wind at time t, easing to the four-day average at the end
 const key=Math.round(t*30);if(cache.has(key))return cache.get(key);
 const p=clamp(hourAt(key/30),0,N-1),i=Math.min(Math.floor(p),N-2),w=p-i,e=endAt(key/30),u=new Float32Array(np),v=new Float32Array(np),s=new Float32Array(np);
 for(let j=0;j<np;j++){const a=G.u[i][j]*(1-w)+G.u[i+1][j]*w,b=G.v[i][j]*(1-w)+G.v[i+1][j]*w;u[j]=a*(1-e)+MU[j]*e;v[j]=b*(1-e)+MV[j]*e;s[j]=Math.hypot(a,b)*(1-e)+MS[j]*e}
 const f={u,v,s};cache.set(key,f);if(cache.size>200)cache.delete(cache.keys().next().value);return f}
function samp(a,o,l){const x=clamp((o-G.lons[0])/.5,0,nx-1.001),y=clamp((l-G.lats[0])/.5,0,ny-1.001),i=x|0,j=y|0,p=x-i,q=y-j,k=j*nx+i;
 return (a[k]*(1-p)+a[k+1]*p)*(1-q)+(a[k+nx]*(1-p)+a[k+nx+1]*p)*q}
const STOPS=[[0,[240,243,243]],[8,[203,220,233]],[15,[137,174,205]],[22,[66,120,170]],[30,[25,66,106]]];
function ramp(v){v=clamp(v,0,30);let i=0;while(i<3&&v>STOPS[i+1][0])i++;const [a,p]=STOPS[i],[b,q]=STOPS[i+1],w=(v-a)/(b-a);return p.map((z,k)=>z+(q[k]-z)*w)}
const off=document.createElement('canvas');off.width=108;off.height=152;const ox=off.getContext('2d');
let seed=7;const rnd=()=>{seed=(seed*16807)%2147483647;return seed/2147483647};
const PT=Array.from({length:streaks},()=>({off:rnd()*2.4,s:Array.from({length:14},()=>[rnd(),rnd()])})),LIFE=2.4;
const land=new Path2D();for(const r of LAND){r.forEach(([o,a],i)=>i?land.lineTo(mx(o),my(a)):land.moveTo(mx(o),my(a)));land.closePath()}
const B6=[[-3.6,54.72],[-3.05,54.98],[-2,55.78],[-1.0,56.2]];
const isNorth=q=>q.lat>54.98+(q.lon+3.05)*(55.78-54.98)/1.05,NORTH=F.filter(isNorth).reduce((a,q)=>a+q.avg,0)/F.reduce((a,q)=>a+q.avg,0);
let CLOCK='';
function map(c,t){
 const f=field(t),im=ox.createImageData(108,152);
 for(let j=0;j<152;j++){const la=ilat(M.y+(j+.5)*M.h/152);for(let i=0;i<108;i++){const q=ramp(samp(f.s,ilon(M.x+(i+.5)*5),la)),k=(j*108+i)*4;im.data[k]=q[0];im.data[k+1]=q[1];im.data[k+2]=q[2];im.data[k+3]=255}}
 ox.putImageData(im,0,0);
 c.save();c.beginPath();c.roundRect(M.x,M.y,M.w,M.h,14);c.clip();c.imageSmoothingEnabled=true;c.imageSmoothingQuality='high';c.drawImage(off,M.x,M.y,M.w,M.h);
 c.fillStyle='rgba(253,248,238,.42)';c.fill(land);
 // streaks: each one starts at a seeded point and is carried by the wind until it fades
 c.lineCap='round';c.lineWidth=2;const T=t+LIFE,dt=1/15;
 for(const p of PT){const a=T+p.off,n=Math.floor(a/LIFE),age=a-n*LIFE,b=t-age,[sx,sy]=p.s[n%14];let x=M.x-60+sx*(M.w+120),y=M.y-60+sy*(M.h+120);const tr=[[x,y]];
  for(let q=0;q<age-1e-6;q+=dt){const st=Math.min(dt,age-q),g=field(Math.max(0,b+q)),o=ilon(x),l=ilat(y);x+=samp(g.u,o,l)*6.2*st;y-=samp(g.v,o,l)*6.2*st;tr.push([x,y])}
  const al=Math.min(1,age/.4,(LIFE-age)/.5)*.8;const z=tr.slice(-7);if(z.length<2)continue;
  for(let k=1;k<z.length;k++){c.beginPath();c.moveTo(...z[k-1]);c.lineTo(...z[k]);c.strokeStyle=`rgba(255,255,255,${al*k/(z.length-1)})`;c.stroke()}}
 c.strokeStyle='rgba(31,42,55,.75)';c.lineWidth=1.4;c.stroke(land);
 c.beginPath();B6.forEach(([o,a],i)=>i?c.lineTo(mx(o),my(a)):c.moveTo(mx(o),my(a)));c.setLineDash([9,7]);c.lineWidth=3.5;c.strokeStyle=C.ink;c.stroke();c.setLineDash([]);
 // circles: area is proportional to MW switched off
 const h=hourAt(t),e=endAt(t),g=clamp((t-INTRO+.5)/.5),p=clamp(h-.5,0,N-1),i=Math.min(Math.floor(p),N-2),w=p-i;
 for(const q of F){const v=((q.mw[i]*(1-w)+q.mw[i+1]*w)*(1-e)+q.avg*e)*g;if(v<1)continue;c.beginPath();c.arc(mx(q.lon),my(q.lat),1.12*Math.sqrt(v),0,7);c.fillStyle='rgba(238,154,63,.86)';c.fill();c.lineWidth=1.8;c.strokeStyle='#ffffff';c.stroke()}
 const lab=(s,o,a,dx,dy,al='left',sz=22)=>{c.font=sans(sz,600);c.textAlign=al;c.lineWidth=5;c.strokeStyle='rgba(241,236,226,.92)';c.strokeText(s,mx(o)+dx,my(a)+dy);c.fillStyle=C.ink;c.fillText(s,mx(o)+dx,my(a)+dy)};
 lab('B6',-1,56.2,6,6);lab('Moray Firth farms',-2.9,58.15,44,-34);lab('Seagreen',-1.97,56.57,34,-6);lab('Viking',-1.25,60.3,-32,8,'right');
 c.restore();
 if(CLOCK){c.font=sans(25,700);const w=c.measureText('Wed 25 Nov, 20:00').width+34;c.fillStyle='rgba(255,255,255,.94)';c.beginPath();c.roundRect(M.x+14,M.y+M.h-60,w,46,10);c.fill();text(c,CLOCK,M.x+31,M.y+M.h-28,sans(25,700),C.ink)}
 // keys
 const gr=c.createLinearGradient(L,0,L+150,0);for(let k=0;k<=10;k++)gr.addColorStop(k/10,`rgb(${ramp(k*3).map(Math.round)})`);c.fillStyle=gr;c.fillRect(L,1053,150,16);
 text(c,'Wind 0–30 m/s',L+162,1068,sans(21),C.muted);
 c.beginPath();c.arc(L+376,1062,1.12*Math.sqrt(250),0,7);c.fillStyle=C.amber;c.fill();c.strokeStyle='#ffffff';c.lineWidth=1.5;c.stroke();text(c,'250 MW off',L+402,1068,sans(21),C.muted);
}
// ---- chart, in a white card
const card=(c,x,y0,w,h,col)=>{c.fillStyle=col;c.beginPath();c.roundRect(x,y0,w,h,14);c.fill()};
const caps=(c,s,x,yy,f,col)=>{c.letterSpacing='1.6px';text(c,s,x,yy,f,col);c.letterSpacing='0px'};
const RX=622,RW=R-RX,PX=682,PR=R-20,X=h=>PX+(PR-PX)*h/N,CY0=700,CY1=424,y=v=>CY0-(CY0-CY1)*v/22000;
function path(c,k,to){c.moveTo(X(0),y(at(k,0)));for(let i=0;i<N&&i+.5<to;i++)c.lineTo(X(i+.5),y(k(D[i])));c.lineTo(X(to),y(at(k,to)))}
function band(c,lo,hi,to,col){c.beginPath();path(c,hi,to);c.lineTo(X(to),y(at(lo,to)));for(let i=N-1;i>=0;i--)if(i+.5<to)c.lineTo(X(i+.5),y(lo(D[i])));c.lineTo(X(0),y(at(lo,0)));c.closePath();c.fillStyle=col;c.fill()}
function key(c,s,yy,col,line){c.fillStyle=col;if(line)c.fillRect(RX+20,yy-10,28,4.5);else{c.beginPath();c.arc(RX+34,yy-8,10,0,7);c.fill()}text(c,s,RX+60,yy,sans(23,500),C.ink)}
const BEAT=D.filter(d=>d.m+d.c>d.f).length;
function state(t){ // the words and running totals at time t
 const h=hourAt(t),done=t>=INTRO+SWEEP;let when='Day ahead',cap='The forecast, made the morning before.',mapCap='Wind over Britain at the start of Tuesday.';
 if(h>0){const i=Math.min(N-1,Math.floor(h));when=`${DAYS[Math.floor(i/24)]} Nov, ${String(i%24).padStart(2,'0')}:00`;const q=CAP.filter(q=>q[0]<=h).pop();cap=q[1];mapCap=q[2]||q[1]}
 if(done){when='Four-day average';cap=`Add it back: estimated available wind was 3% over forecast, and beat it in ${BEAT} of the ${N} hours.`;mapCap=cap}
 return {when,cap,mapCap,done,gap:lerp(GAP,h),off:lerp(OFF,h)}}
function draw(c,t){
 const h=hourAt(t),done=t>=INTRO+SWEEP,e=endAt(t);
 c.fillStyle=C.paper;c.fillRect(0,0,W,H);c.textBaseline='alphabetic';c.lineJoin='round';
 caps(c,"BRITAIN'S ELECTRICITY GRID · 24–27 NOVEMBER 2026",L,66,sans(22,700),C.blue);
 text(c,'The wind was there.',L,134,serif(66),C.ink);text(c,'It was switched off.',L,186,serif(42),C.blue);
 text(c,'Wind output came in 16% below the day-ahead forecast. Here is why.',L,234,sans(27),C.ink);
 const {when,cap}=state(t);
 CLOCK=when;map(c,t);
 card(c,RX,270,RW,484,C.card);
 key(c,'Day-ahead forecast',312,C.ink,1);key(c,'Switched off',346,C.amber);key(c,'Reached the grid',380,C.blue);
 for(const v of [0,5,10,15,20]){c.fillStyle='#e6e3dc';c.fillRect(PX,y(v*1000)-1,PR-PX,v?1.5:2.5);text(c,''+v,PX-10,y(v*1000)+7,sans(20),C.muted,'right')}
 text(c,'GW',PX-10,y(20000)-16,sans(20),C.muted,'right');
 if(h>0){band(c,d=>0,d=>d.m,h,C.blue);band(c,d=>d.m,d=>d.m+d.c,h,C.amber)}
 c.beginPath();path(c,d=>d.f,Math.max(.6,Math.min(1,.35+t/INTRO*.75)*N));c.strokeStyle='#fff';c.lineWidth=8;c.stroke();c.strokeStyle=C.ink;c.lineWidth=4;c.stroke();
 for(let k=0;k<4;k++){text(c,DAYS[k].slice(0,3),X(k*24+12),732,sans(21,500),C.muted,'center');if(k){c.fillStyle='#e6e3dc';c.fillRect(X(k*24)-.75,CY0,1.5,36)}}
 if(h>0&&!done){c.fillStyle=C.ink;c.globalAlpha=.55;c.fillRect(X(h)-1,CY1-8,2,CY0-CY1+8);c.globalAlpha=1}
 // running totals, bars on one shared scale
 const g=lerp(GAP,h),o=lerp(OFF,h),bw=(RW-40)/290;
 const tot=(y0,lab,v,bg,col,bar)=>{card(c,RX,y0,RW,137,bg);caps(c,lab,RX+20,y0+34,sans(19,700),C.muted);text(c,Math.round(v)+' GWh',RX+20,y0+88,serif(50),col);c.fillStyle=bar;c.fillRect(RX+20,y0+104,Math.max(0,v)*bw,16)};
 tot(766,'SHORT OF THE FORECAST',g,C.bluePanel,C.ink,C.ink);tot(915,'WIND SWITCHED OFF',o,C.amberPanel,C.rust,C.amber);
 if(e){c.globalAlpha=e;text(c,Math.round(100*NORTH)+'% of it',R-20,983,sans(20,600),C.ink,'right');text(c,'north of B6',R-20,1007,sans(20,600),C.ink,'right');c.globalAlpha=1}
 // narration card
 card(c,L,1094,R-L,138,C.card);
 if(!done){text(c,cap,L+28,1175,serif(36),C.ink)}
 else{c.globalAlpha=Math.max(.001,e);text(c,'Add it back: an estimated 3% more than forecast.',L+28,1152,serif(36),C.rust);text(c,`Estimated available wind beat the forecast in ${BEAT} of the ${N} hours.`,L+28,1200,sans(26),C.ink);c.globalAlpha=1}
 const q=sans(18);
 text(c,'Switched off = accepted bids, measured against the output wind farms said they expected.',L,1270,q,C.muted);
 text(c,'Contains BMRS data © Elexon Limited copyright and database right. Wind: Open-Meteo.com (CC BY 4.0).',L,1296,q,C.muted);
 text(c,'ERA5: generated using Copernicus Climate Change Service information 2026.',L,1322,q,C.muted);
 text(c,'David Bird · davidbird.org',R,1322,sans(19,700),C.ink,'right');
}
return {draw,state,DUR,INTRO,SWEEP,NORTH};
}

// ---- the player on the page
const WIDE={x:52,y:258,w:976,h:826},NARROW={x:52,y:258,w:564,h:826};   // parts of the drawing shown
async function mount(root){
 const q=s=>root.querySelector(s),cv=q('canvas'),cx=cv.getContext('2d'),play=q('.ws-play'),range=q('input'),
  when=q('.ws-when'),cap=q('.ws-cap'),gap=q('.ws-gap'),off=q('.ws-off');
 let sc;
 try{const r=await fetch(root.dataset.src);if(!r.ok)throw r.status;sc=scene(await r.json(),matchMedia('(max-width: 640px)').matches?300:420)}
 catch(e){cap.textContent='The animation could not be loaded. The charts below show the same data.';cv.hidden=true;return}
 try{await Promise.all(['700 20px "Source Serif 4"','400 20px Inter','500 20px Inter','600 20px Inter'].map(f=>document.fonts.load(f)))}catch(e){}
 const calm=matchMedia('(prefers-reduced-motion: reduce)').matches,small=matchMedia('(max-width: 640px)');
 let t=calm?sc.DUR:0,last=null,on=false,V;
 range.max=sc.DUR;
 function size(){V=small.matches?NARROW:WIDE;const k=small.matches?1.6:1.5;cv.width=Math.round(V.w*k);cv.height=Math.round(V.h*k);show()}
 function show(){const k=cv.width/V.w;cx.setTransform(k,0,0,k,-V.x*k,-V.y*k);sc.draw(cx,t);const s=sc.state(t);
  when.textContent=s.when;cap.textContent=small.matches?s.mapCap:s.cap;gap.textContent=Math.round(s.gap)+' GWh';off.textContent=Math.round(s.off)+' GWh';
  range.value=t;range.setAttribute('aria-valuetext',s.when)}
 function label(){play.textContent=on?'Pause':t>=sc.DUR?'Play again':'Play'}
 function step(now){if(!on)return;if(last!==null)t=Math.min(sc.DUR,t+Math.min(.1,(now-last)/1000));last=now;show();if(t>=sc.DUR)on=false;label();if(on)requestAnimationFrame(step)}
 function start(){if(t>=sc.DUR)t=0;on=true;last=null;label();requestAnimationFrame(step)}
 play.addEventListener('click',()=>{touched=true;if(on){on=false;label()}else start()});
 range.addEventListener('input',()=>{touched=true;on=false;t=+range.value;show();label()});
 small.addEventListener('change',size);
 let touched=false;size();label();play.disabled=range.disabled=false;
 // play once when it first comes into view, unless the reader prefers less motion
 if(!calm){const io=new IntersectionObserver(es=>{if(es.some(e=>e.isIntersecting)){io.disconnect();if(!touched)start()}},{threshold:.35});io.observe(cv)}
}
window.WindShortfall={scene,mount};
document.querySelectorAll('.ws-player').forEach(mount);
})();
