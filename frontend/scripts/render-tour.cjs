// Run from frontend with @napi-rs/canvas available and FFMPEG pointing to ffmpeg.
const { createCanvas, loadImage } = require("@napi-rs/canvas")
const fs = require("node:fs")
const { spawn } = require("node:child_process")
const { once } = require("node:events")
const { tmpdir } = require("node:os")
const { join } = require("node:path")
const canvas = createCanvas(1280,720), c = canvas.getContext("2d")
const cream="#fff8e9", green="#113e34", gold="#f5c574", clay="#a44235", sage="#d8e9db"
const clamp=x=>Math.max(0,Math.min(1,x))
const ease=x=>1-(1-clamp(x))**3
function label(str,x,y,size,col=green,style="500",font="Segoe UI",align="center"){
  c.fillStyle=col
  c.textAlign=align
  c.textBaseline="middle"
  c.font=style+" "+size+"px '"+font+"'"
  c.fillText(str,x,y)
}
function box(x,y,w,h,r,fill){
  c.beginPath();c.roundRect(x,y,w,h,r);c.fillStyle=fill;c.fill()
}
function dot(x,y,r,col){
  c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fillStyle=col;c.fill()
}
function layer(p,x,y,draw,zoom=0){
  const a=ease(p)
  c.save();c.globalAlpha*=a;c.translate(x,y+45*(1-a));c.scale(1-zoom*(1-a),1-zoom*(1-a));draw();c.restore()
}
let faces
function portrait(i,x,y,r){
  dot(x,y,r+6,gold)
  c.save();c.beginPath();c.arc(x,y,r,0,7);c.clip();c.drawImage(faces[i],x-r,y-r,2*r,2*r);c.restore()
}
function tick(x,y,t){
  dot(x,y,35,"#218253")
  c.save();c.strokeStyle="white";c.lineWidth=6;c.lineCap="round";c.lineJoin="round"
  c.setLineDash([54*clamp(t),100]);c.beginPath();c.moveTo(x-15,y);c.lineTo(x-4,y+11);c.lineTo(x+17,y-12);c.stroke();c.restore()
}
const names=["Meera","Arjun"]
let wedding, table
const wine="#5a132b", blush="#ffd3ba", black="#1c1016"
function photo(img,x,y,w,h,z){
  c.save();c.beginPath();c.rect(x,y,w,h);c.clip()
  const scale=Math.max(w/img.width,h/img.height)*z
  const a=img.width*scale,b=img.height*scale
  c.drawImage(img,x+(w-a)/2,y+(h-b)/2,a,b);c.restore()
}
function line(x,y,str,size,color=cream,italic=false){
  label(str,x,y,size,color,italic?"italic":"normal","Georgia","left")
}
function card(x,y,w,h,r=32){
  c.save();c.shadowColor="#29000e44";c.shadowBlur=42;c.shadowOffsetY=20
  box(x,y,w,h,r,cream);c.restore()
}
function click(x,y,t){
  layer(t/.3,x+160*(1-ease(t/.8)),y+120*(1-ease(t/.8)),()=>{
    const u=clamp((t-.8)/.6)
    c.save();c.globalAlpha*=1-u;dot(0,0,55*u,"#ffb26baa");c.restore()
    c.scale(1-.27*Math.sin(u*Math.PI),1-.27*Math.sin(u*Math.PI))
    c.beginPath();c.moveTo(0,0);c.lineTo(12,50);c.lineTo(22,30);c.lineTo(45,26);c.closePath()
    c.fillStyle=black;c.fill();c.strokeStyle="white";c.lineWidth=3;c.stroke()
  })
}
function render(time){
  const n=Math.floor(time/5),t=time%5
  const grad=c.createLinearGradient(0,0,1280,720)
  grad.addColorStop(0,n===3?"#271020":wine);grad.addColorStop(1,"#180c11")
  box(0,0,1280,720,0,grad)
  if(n===0 || n===5){
    photo(wedding,0,0,1280,720,1.15-time*.004)
    const shade=c.createLinearGradient(0,0,1280,0)
    shade.addColorStop(0,"#17050ef7");shade.addColorStop(1,"#30081344")
    box(0,0,1280,720,0,shade)
  }
  if(n===2) { photo(table,0,0,1280,720,1+t*.02);box(0,0,1280,720,0,"#220914be") }
  for(let i=0;i<68;i++){
    const x=(i*719+24*Math.sin(time+i))%1310,y=(i*279+time*(10+i%19))%740
    dot(x,y,1+i%4,"#ffc48355")
  }
  label("Samjhauta.",75,62,36,cream,"bold","Georgia","left")
  if(n===0){
    for(const [i,word] of ["Two families.","One budget.","Two yeses."].entries())
      layer((t-.28-i*.79)/.66,80,230+i*117,()=>line(0,0,word,105,i===2?gold:cream,i===2))
    for(let i=0;i<2;i++)layer((t-1.45-i*.4)/.9,950+(i?1:-1)*(68+210*(1-ease((t-1.5)/1.7))),360+Math.sin(t*2+i)*9,()=>{
      c.rotate((i?1:-1)*.45);c.strokeStyle=gold;c.lineWidth=10;c.beginPath();c.arc(0,0,115,0,Math.PI*2*ease((t-1.5)/1.7));c.stroke()
    })
    layer((t-2.85)/.55,80,600,()=>line(0,0,"A wedding plan you agree on together.",37))
  }else if(n===1){
    line(75,234,"One link.",88)
    layer((t-.42)/.6,75,340,()=>line(0,0,"Just for you.",84,gold,true))
    layer((t-.92)/.55,75,460,()=>line(0,0,"Invite the other family.",38))
    layer(t/.7,932,356,()=>{
      c.rotate(.045*Math.sin(t))
      card(-227,-301,454,602,48)
      label("Wedding invitation",0,-227,36,wine,"bold","Georgia")
      portrait(0,-80,-89,75);portrait(1,80,-89,75)
      label("Meera & Arjun",0,48,45,wine,"normal","Georgia")
      label("Mumbai",0,105,30,black)
      box(-170,160,340,82,41,t<2.55?wine:green)
      label(t<2.55?"Join the plan":"Arjun joined  ✓",0,201,32,cream,"bold")
    },.42)
    click(1030,566,t-1.75)
  }else if(n===2){
    label("What can each family spend?",640,155,65,cream,"normal","Georgia")
    for(let i=0;i<2;i++)layer((t-.22-i*.28)/.72,365+550*i,391,()=>{
      card(-246,-153,492,319)
      portrait(i,-168,-81,40);line(-103,-80,names[i],39,wine)
      const v=ease((t-.86-i*.32)/1.65)
      label("₹"+Math.round((i?220:330)*v*1000).toLocaleString("en-IN"),0,19,61,black,"bold")
      box(-184,92,368,9,4,"#e7d9c4");box(-184,92,Math.max(1,368*v*(i?.55:.825)),9,4,wine)
      dot(-184+368*v*(i?.55:.825),96,16,wine)
      if(t>2.9+i*.47)layer((t-2.9-i*.47)/.45,191,-105,()=>tick(0,0,3*(t-2.9-i*.47)),.8)
    },.2)
    layer((t-1.26)/.6,640,624,()=>label("Private until both families save.",0,0,39,cream))
  }else if(n===3 || n===4){
    const retry=n===4,p=retry?ease(t/1.85):0,count=150-Math.round(30*p)
    label("ROUND  0"+(retry?2:1),74,189,31,gold,"bold","Segoe UI","left")
    line(72,295,retry?"Fewer guests.":"₹50,000",76)
    layer((t-.55)/.55,72,391,()=>line(0,0,retry?"Within reach.":"over budget.",76,gold,true))
    layer((t-1.28)/.6,72,523,()=>line(0,0,retry?"Both families say yes.":"Try another option.",39))
    layer(retry?1:t/.6,920,360,()=>{
      card(-280,-282,560,564)
      label("Wedding & reception",0,-214,37,wine,"bold","Georgia")
      label("Mumbai   ·   "+count+" guests",0,-150,31,black)
      label("₹"+(300000+count*2000).toLocaleString("en-IN"),0,-55,72,black,"bold")
      box(-210,15,420,15,7,"#e9dbc8")
      box(-210,15,420*(300+2*count)/660,15,7,count>125?clay:green)
      box(138,3,4,40,2,black)
      label("₹5,50,000 limit",0,78,29,black)
      if(!retry){
        box(-199,135,398,87,44,t<2.65?wine:green)
        label(t<2.65?"Retry round":"Retry requested",0,179,35,cream,"bold")
        click(124,190,t-1.85)
      }else for(let i=0;i<2;i++){
        const a=t-2.1-i*.72
        layer(a/.5,-113+i*226,179,()=>{
          portrait(i,-49,0,40);tick(5,0,a*3);label(names[i],-20,69,25,green,"bold")
        },.5)
      }
    },.2)
  }else{
    layer(t/.7,970,318,()=>{
      c.rotate(.08);card(-188,-217,395,450,10);c.rotate(-.17);card(-200,-227,400,454,10)
      label("Meera & Arjun",0,-157,40,wine,"bold","Georgia")
      label("Mumbai   ·   120 guests",0,-91,27,black)
      label("₹5,40,000",0,-18,55,black,"bold")
      label("Round 2 agreed",0,55,29,green)
      tick(0,144,(t-.73)*3)
    },.55)
    line(70,247,"It’s a",92)
    layer((t-.38)/.65,70,363,()=>line(0,0,"Samjhauta.",102,gold,true))
    layer((t-1.3)/.6,72,535,()=>{line(0,0,"Download the plan and every",42);line(0,57,"round in one document.",42)})
    for(let i=0;i<65;i++){
      c.save();c.translate((i*719+35*Math.sin(t+i))%1300,((i*73+175*t)%970)-150);c.rotate(i+t*2)
      box(-4,-10,8,20,4,[gold,blush,"#dd607d"][i%3]);c.restore()
    }
  }
  if(t>4.54 && n<5 && n!==3){
    const p=(t-4.54)/.46
    c.save();c.translate(1500-1650*p*p,0);c.transform(1,0,-.32,1,0,0)
    box(0,0,1900,720,0,gold);box(26,0,1900,720,0,wine);c.restore()
  }
}
// Original 96 BPM arrangement. Sixteen subdivisions per bar.
const rate=44100,samples=new Float32Array(rate*30)
let seed=721
function voice(at,key,len,vol,type){
  const hz=440*2**((key-69)/12)
  let phase=0,noise=0
  for(let j=0;j<len*rate;j++){
    const k=Math.round(at*rate)+j,t=j/rate,u=t/len
    if(k>=samples.length)break
    seed=(Math.imul(1664525,seed)+1013904223)>>>0
    noise=.46*noise+.54*(seed/2147483648-1)
    const drum=type==="bassDrum"||type==="tabla"
    phase+=6.283185*hz/rate*(drum?1+1.6*Math.exp(-t*36):1+.004*Math.sin(t*32)-.078*Math.exp(-t*46))
    const a=phase,s=Math.sin
    let y=s(a),env=Math.min(1,t*170)*Math.exp(-4*u)
    if(type==="reed"){
      y=s(a+.47*s(a))+.18*s(2*a)+.032*noise
      env=Math.min(1,t*19)*Math.min(1,(1-u)*3)
    }else if(type==="strings"){
      y=(s(a)+s(a*1.004)+.35*s(2*a))*.55
      env=Math.sin(Math.PI*u)**.7
    }else if(type==="pluck"){
      y=s(a+1.9*Math.exp(-t*6)*s(2*a))+.26*s(a*3.01)+.16*s(4*a)
    }else if(type==="hat"){y=noise;env=Math.exp(-5*u)}
    else if(drum)y+=.34*noise*Math.exp(-80*t)+.35*s(2.51*a)
    samples[k]+=vol*y*env*Math.min(1,(len-t)*100)
  }
}
const melody=[[74,76,81,83,81],[78,76,74,71,69],[71,74,76,78,81],[83,81,78,76,74],[74,76,78,81,83],[86,83,81,78,76],[71,74,76,78,76],[69,71,74,76,81],[81,83,86,88,86],[83,81,78,76,74],[78,81,83,86,81],[78,76,74]]
for(let bar=0;bar<12;bar++){
  const start=bar*2.5,root=[38,35,31,33,38,35,31,33,35,31,33,38][bar]
  const chord=[root+12,root+19,root+(root===35?15:16),root+26]
  chord.forEach((note,i)=>{
    voice(start,note,2.49,.064,"strings")
    voice(start+i*.045,note+12,1.9,.087,"pluck")
  })
  melody[bar].forEach((key,i)=>{
    const at=start+[0,3,6,8,12][i]*.15625
    voice(at,key,bar===11&&i===2?1.5:.55,.116,bar%3===1||bar===11?"reed":"pluck")
    voice(at+.3125,key,.63,.032,"pluck")
  })
  if(bar===11)continue
  for(const step of [0,6,10])voice(start+step*.15625,root,.75,.16,"bass")
  if(bar<1)continue
  for(const step of [0,6,8,14])voice(start+step*.15625,35,.36,.24,"bassDrum")
  for(const step of [3,4,7,11,12,15])voice(start+step*.15625,step%2?55:62,.21,.115,"tabla")
  for(let i=0;i<8;i++)voice(start+i*.3125,.1,.094,.073,"hat")
}
for(let i=0;i<samples.length;i++){
  samples[i]=.88*Math.tanh(1.7*(samples[i]+(i>16400?.17*samples[i-16400]:0)))*Math.min(1,(samples.length-i)/26000)
}
async function run(){
  wedding=await loadImage("public/wedding-table.webp")
  table=await loadImage("public/planning-table.webp")
  faces=await Promise.all(["dulhan","dulha"].map(n=>loadImage("public/"+n+"-portrait.svg")))
  const audio=join(tmpdir(),"samjhauta-"+process.pid+".f32")
  fs.writeFileSync(audio,Buffer.from(samples.buffer))
  const proc=spawn(process.env.FFMPEG||"ffmpeg",["-hide_banner","-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgba","-s","1280x720","-r","30","-i","pipe:0","-f","f32le","-ar","44100","-ac","1","-i",audio,"-c:v","libx264","-threads","4","-preset","veryfast","-crf","17","-pix_fmt","yuv420p","-c:a","aac","-b:a","128k","-movflags","+faststart","public/samjhauta-tour.mp4"],{stdio:["pipe","inherit","inherit"]})
  for(let i=0;i<900;i++){
    render(i/30)
    if(i===110)fs.writeFileSync("public/tour-poster.jpg",canvas.toBuffer("image/jpeg",92))
    if(!proc.stdin.write(Buffer.from(c.getImageData(0,0,1280,720).data.buffer)))await once(proc.stdin,"drain")
  }
  proc.stdin.end()
  const [exit]=await once(proc,"close")
  fs.unlinkSync(audio)
  process.exitCode=exit
}
run()
