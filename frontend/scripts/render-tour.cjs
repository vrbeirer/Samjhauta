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
function flower(x,y,r,angle,color){
  c.save();c.translate(x,y);c.rotate(angle);c.strokeStyle=color;c.lineWidth=2
  for(let j=0;j<16;j++){c.rotate(Math.PI/8);c.beginPath();c.ellipse(0,r*.53,r*.12,r*.46,0,0,7);c.stroke()}
  c.restore()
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
function render(time){
  const scene=Math.floor(time/5), t=time%5, dark=scene%2===0
  const bg=dark?green:cream, ink=dark?cream:green, accent=dark?gold:clay
  box(0,0,1280,720,0,bg)
  for(const i of [0,1])flower(i*1280,i?710:10,260,time*.06*(i?1:-1),dark?"#285848":"#efe3cd")
  label("Samjhauta.",72,57,32,ink,"bold","Georgia","left")
  for(let i=0;i<6;i++){
    box(908+i*50,54,41,5,2,dark?"#547365":"#d7cdb9")
    const p=clamp(time/5-i)
    if(p) box(908+i*50,54,41*p,5,2,accent)
  }
  function title(str){layer(t/.58,640,156,()=>label(str,0,0,64,ink,"normal","Georgia"))}
  function caption(str){layer((t-.95)/.52,640,621,()=>label(str,0,0,32,ink))}
  if(scene===0){
    for(let i=0;i<2;i++)layer((t-i*.16)/.8,640+(i?1:-1)*(145+185*(1-ease(t/1.5))),233,()=>portrait(i,0,0,109),.45)
    layer((t-.7)/.6,640,233,()=>label("&",0,0,55,gold,"italic","Georgia"))
    layer((t-.55)/.7,640,444,()=>label("Two families.",0,0,88,cream,"normal","Georgia"))
    layer((t-1.02)/.7,640,548,()=>label("One wedding.",0,0,95,gold,"italic","Georgia"))
    layer((t-1.65)/.6,640,651,()=>label("Find a plan both families can say yes to.",0,0,32,cream))
  } else if(scene===1){
    title("Start with a private invitation.")
    for(let i=0;i<2;i++)layer((t-.25-i*.25)/.55,275+i*730,350,()=>{
      portrait(i,0,0,89);label(names[i],0,135,38,green,"bold")
    })
    const p=ease((t-1)/2.4)
    c.save();c.strokeStyle="#af8c50";c.lineWidth=4;c.setLineDash([8,12]);c.beginPath();c.moveTo(390,350);c.quadraticCurveTo(640,170,890,350);c.stroke();c.restore()
    layer((t-.64)/.38,420+p*440,337-155*p*(1-p)*2,()=>{
      c.rotate(.48*(p-.5));box(-62,-42,124,84,10,green)
      c.beginPath();c.moveTo(-59,-39);c.lineTo(0,5);c.lineTo(59,-39);c.strokeStyle=gold;c.lineWidth=3;c.stroke();dot(0,5,10,gold)
    })
    layer((t-2.85)/.4,1067,415,()=>tick(0,0,(t-3)/.45),.6)
    caption("Share one link. Each family signs in separately.")
  } else if(scene===2){
    title("Set your priorities privately.")
    for(let i=0;i<2;i++)layer((t-.27-i*.23)/.6,370+i*540,382,()=>{
      box(-238,-144,476,304,24,cream);portrait(i,-162,-76,38)
      label(names[i],-95,-75,36,green,"bold","Georgia","left")
      layer((t-.8-i*.2)/.6,0,23,()=>label(i?"₹2,20,000":"₹3,30,000",0,0,50,green,"bold"))
      layer((t-1.35-i*.2)/.55,0,103,()=>label(i?"110–150 guests":"100–150 guests",0,0,29,green))
    })
    caption("Your answers are shared only after both sides save.")
  } else if(scene===3 || scene===4){
    const retry=scene===4
    title(retry?"Round 2. A smaller gathering.":"Round 1. Over budget.")
    const p=retry?ease((t-.3)/1.7):ease((t-.38)/1.15)
    const count=retry?150-Math.round(p*30):150
    const total=300000+count*2000
    layer((t-.24)/.57,640,271,()=>label("Mumbai   /   "+count+" guests   /   Wedding & reception",0,0,32,ink))
    layer((t-.37)/.6,640,370,()=>label("₹"+total.toLocaleString("en-IN"),0,0,88,ink,"bold"))
    box(235,451,810,18,9,dark?"#456b60":"#e2d6bd")
    const w=810*total/660000*(retry?1:p)
    if(w>1)box(235,451,w,18,9,retry?gold:clay)
    box(908,436,4,47,1,ink)
    label("₹5,50,000 limit",910,516,26,ink)
    if(retry){
      for(let i=0;i<2;i++)layer((t-2-i*.44)/.54,414+i*434,618,()=>{
        tick(-140,0,(t-2.1-i*.44)/.4);label(names[i]+" accepted",37,0,31,cream,"bold")
      })
    }else{
      layer((t-1.5)/.5,640,615,()=>{
        box(-265,-44,530,88,44,t>3.25?green:clay)
        label(t>3.25?"Retry requested":"Meera asks to retry",0,0,33,cream,"bold")
      })
      if(t>3.2){c.save();c.globalAlpha=1-clamp((t-3.2)/.85);c.strokeStyle=gold;c.lineWidth=6;c.beginPath();c.arc(865,612,95*ease((t-3.2)/.85),0,7);c.stroke();c.restore()}
    }
  } else {
    for(let i=0;i<44;i++){
      c.save();c.translate((i*127+Math.sin(t*1.8+i)*46)%1280,((i*57+95*t)%850)-90);c.rotate(t+i)
      box(-5,-9,10,18,5,[gold,"#bd6455","#8ab29b"][i%3]);c.restore()
    }
    layer(t/.65,640,269,()=>{
      c.rotate(-.05);box(-170,-147,340,306,12,"#e4d4b7")
      c.rotate(.09);box(-165,-151,340,306,12,"white")
      label("Wedding plan",5,-94,38,green,"bold","Georgia")
      label("120 guests   ·   ₹5,40,000",5,-32,24,green)
      box(-112,6,234,10,5,sage);box(-112,6,141,10,5,green)
      tick(5,82,(t-.55)/.44)
    },.28)
    layer((t-.45)/.55,640,513,()=>label("Both families agree.",0,0,67,green,"normal","Georgia"))
    layer((t-.95)/.5,640,607,()=>label("Download the plan and every round in one PDF.",0,0,32,green))
  }
  if(t>4.62 && scene<5){
    const p=clamp((t-4.62)/.38)
    dot(640,360,750*p*p*(3-2*p),dark?cream:green)
  }
}
// Original plucked chords and a soft melodic response, 96 beats per minute.
const rate=44100
const samples=new Float32Array(rate*30)
function note(at,midi,duration,volume){
  const f=440*2**((midi-69)/12)
  for(let j=0;j<duration*rate;j++){
    const t=j/rate, k=Math.floor(at*rate)+j, a=t*f*2*Math.PI
    if(k>=samples.length)break
    samples[k]+=volume*Math.min(1,t*85)*Math.exp(-3.8*t/duration)*Math.min(1,(duration-t)*8)*(Math.sin(a)+.27*Math.sin(2*a)+.09*Math.sin(3*a))
  }
}
for(let i=0;i<12;i++){
  const chord=[[50,57,62,66,69],[47,54,59,62,66],[43,50,55,59,62],[45,52,57,62,64]][i===11?0:i%4]
  chord.forEach((n,j)=>note(i*2.5+j*.068,n,2.42,.087))
  ;[3,4,2,3].forEach((j,k)=>{if(i<11 || k===0)note(i*2.5+.3125+k*.625,chord[j]+12,1.12,.063)})
}
async function run(){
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
