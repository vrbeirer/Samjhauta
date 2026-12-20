// Set PIANO_DIR to a folder with the Salamander MP3s from Tonejs/audio.
// Three bars per five-second shot. The last chord rings out under the end card.
const {execFileSync} = require("node:child_process")
const {join} = require("node:path")
const rate=44100
const mix=new Float32Array(30*rate*2)
const recordings=new Map()
function play(at,note,velocity,hold){
  const base=Math.round(note/3)*3
  if(!recordings.has(base)){
    const filename=["C","Ds","Fs","A"][base%12/3]+(Math.floor(base/12)-1)+".mp3"
    const raw=execFileSync(process.env.FFMPEG||"ffmpeg",["-loglevel","error","-i",join(process.env.PIANO_DIR,filename),"-ar","44100","-ac","2","-f","f32le","pipe:1"],{maxBuffer:16000000})
    const pcm=new Float32Array(raw.buffer,raw.byteOffset,raw.length/4)
    let peak=0
    for(const x of pcm)peak=Math.max(peak,Math.abs(x))
    recordings.set(base,{pcm,peak})
  }
  const {pcm,peak}=recordings.get(base)
  const ratio=2**((note-base)/12)
  for(let j=0;j<(hold+.15)*rate;j++){
    const p=j*ratio,i=Math.floor(p)*2,k=2*(Math.round(at*rate)+j)
    if(i+3>=pcm.length||k>=mix.length)break
    const gain=velocity/peak*Math.min(1,j/90)*Math.min(1,(hold+.15-j/rate)/.15)**2
    for(let ch=0;ch<2;ch++)mix[k+ch]+=gain*(pcm[i+ch]+(pcm[i+ch+2]-pcm[i+ch])*(p%1))
  }
}
const beat=60/144
let seed=104
function percussion(at,type,level,pan=0) {
  const length={kick:.29,clap:.135,hat:.084,tap:.086,swell:.36}[type]
  let last=0,low=0
  for(let j=0;j<length*rate;j++){
    const t=j/rate,u=t/length,k=2*(Math.round(at*rate)+j)
    seed=(Math.imul(seed,1664525)+1013904223)>>>0
    const noise=seed/2147483648-1
    low+=.22*(noise-low)
    let v=0
    if(type==="kick"){
      const phase=2*Math.PI*(56*t+1.5*(1-Math.exp(-70*t)))
      v=Math.sin(phase)*Math.exp(-14*t)
    }else if(type==="hat") v=(noise-last)*.55*Math.exp(-4*u)
    else if(type==="clap"){
      const bursts=t<.024?Math.exp(-290*(t%.008)):Math.exp(-35*(t-.024))
      v=(noise*.32+low*.68)*bursts
    }else if(type==="tap")v=(Math.sin(2*Math.PI*930*t)+.38*Math.sin(2*Math.PI*1480*t))*Math.exp(-63*t)
    else v=low*Math.sin(Math.PI*u**2)**2
    last=noise
    v*=level*Math.min(1,j/32)*Math.min(1,(1-u)*20)
    mix[k]+=v*(1-pan)
    mix[k+1]+=v*(1+pan)
  }
}
// Bass, chord tones and upper melody. A shortened motif leaves room for the retry.
const chords={
  C:[48,60,64,67],G:[43,59,62,67],Am:[45,60,64,69],
  F:[41,57,60,65],Dm:[50,57,62,65],Em:[52,59,64,67]
}
const bars=[
  ["C", [76,79,81,79]],["G",[74,71,74]],["Am",[72,76,79,81]],
  ["F",[77,76,72]],["C",[76,79,84]],["G",[83,79,74]],
  ["Am",[76,72,69,72]],["Em",[71,76,79]],["F",[81,79,77,76]],
  ["Dm",[74,77]],["Am",[76,72]],["G",[71,74,79,83]],
  ["C",[84,79,76,79]],["F",[81,77,79]],["G",[79,83,86]],
  ["Am",[84,81,79,76]],["F",[77,76,72]],["C",[84]]
]
bars.forEach(([name,melody],bar)=>{
  const start=bar*4*beat,chord=chords[name]
  const at=n=>start+n*beat
  const end=bar===17,breakdown=bar===9||bar===10
  if(end){
    chord.forEach((key,i)=>play(start+i*.026,key,.24,1.5))
    play(start+.11,84,.31,1.42)
    percussion(start,"kick",.26)
    return
  }
  const lift=breakdown?.63:bar>=12?1.04:.91
  for(const b of [0,2.5])play(at(b),chord[0],.32*lift,.36)
  for(const b of breakdown?[.5,2]:[.5,1.5,2.75,3.5]){
    chord.slice(1).forEach((note,i)=>play(at(b)+i*.008,note,.105*lift,b===1.5?.18:.095))
  }
  melody.forEach((note,i)=>{
    const b=([0,.75,1.5,3])[i]
    play(at(b),note,(i===0?.34:.265)*lift,i===melody.length-1?.32:.155)
  })
  for(const b of breakdown?[0,2.5]:[0,1,2,3])percussion(at(b),"kick",.43*lift)
  for(const b of [1,3]){
    percussion(at(b),"clap",.31*lift,-.14)
    percussion(at(b)+.013,"clap",.18*lift,.32)
  }
  if(!breakdown)for(let i=0;i<8;i++){
    percussion(at(i*.5),"hat",i%2?.106:.041,i%2?.2:-.2)
  }
  if(bar%3===2 && bar!==11)percussion(at(4)-.36,"swell",.16)
})
// Contacts are timed to the cursor, budget checkmarks, approvals and final seal.
for(const t of [7.55,12.9,13.37,17.65,22.1,22.82,25.73])percussion(t,"tap",.105)
for(const [at,note] of [[22.1,81],[22.82,83],[25.73,84]])play(at,note,.205,.35)
let peak=0
for(let i=0;i<mix.length;i++){
  mix[i]=Math.tanh(mix[i]*1.65)
  peak=Math.max(peak,Math.abs(mix[i]))
}
for(let i=0;i<mix.length;i++)mix[i]*=.84/peak*Math.min(1,(mix.length-i)/(1.6*rate))
module.exports=mix
