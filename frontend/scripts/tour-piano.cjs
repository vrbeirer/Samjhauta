// Set PIANO_DIR to a folder with the Salamander MP3s from Tonejs/audio.
// Each measure lasts 2.5s. The final cadence is allowed to ring out.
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
  for(let j=0;j<(hold+.55)*rate;j++){
    const p=j*ratio,i=Math.floor(p)*2,k=2*(Math.round(at*rate)+j)
    if(i+3>=pcm.length||k>=mix.length)break
    const gain=velocity/peak*Math.min(1,j/90)*Math.min(1,(hold+.55-j/rate)/.55)**2
    for(let ch=0;ch<2;ch++)mix[k+ch]+=gain*(pcm[i+ch]+(pcm[i+ch+2]-pcm[i+ch])*(p%1))
  }
}
const harmony=[
  [48,55,64,67],[47,55,62,67],[45,52,60,64],[41,48,57,64],
  [48,55,64,67],[43,50,59,62],[45,52,60,64],[41,48,57,60],
  [50,57,62,65],[43,50,59,65],[41,48,57,64],[48,55,60,64]
]
const tune=[
  [[0,76],[2,74],[3,72],[5,67]],[[0,71],[3,67],[6,69]],
  [[0,72],[2,76],[4,79],[6,76]],[[0,74],[2,72],[5,69]],
  [[0,67],[2,72],[3,74],[4,76],[7,79]],[[0,81],[2,79],[4,74]],
  [[0,76],[3,72],[4,71],[6,69]],[[0,67],[4,69],[6,72]],
  [[0,74],[2,76],[3,77],[5,81]],[[0,79],[3,77],[5,74]],
  [[0,76],[2,72],[4,69],[6,67]],[[0,72]]
]
harmony.forEach((chord,b)=>{
  const start=b*2.5
  const strength=[.78,.71,.8,.72,.87,.85,.72,.64,.86,.97,.81,.68][b]
  const pattern=b===11?[0,1,2,3]:[0,1,2,3,2,1]
  pattern.forEach((idx,i)=>play(start+(b===11?i*.065:[0,.33,.64,1.26,1.59,1.91][i]),chord[idx],strength*[.29,.115,.14,.14,.105,.08][i],i===0||b===11?2.25:1.05))
  tune[b].forEach(([beat,n],i)=>{
    const dur=((tune[b][i+1]?.[0]??8)-beat)*.3125
    play(start+beat*.3125+.038+.014*Math.sin(b+i),n,strength*(i===0?.42:.33),dur)
  })
})
let peak=0
for(const x of mix)peak=Math.max(peak,Math.abs(x))
for(let i=0;i<mix.length;i++)mix[i]*=.86/peak*Math.min(1,(mix.length-i)/(2.4*rate))
module.exports=mix
