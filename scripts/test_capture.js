// Sanitized WCL markup and pagination. Feed the resulting JSON to the Python importer.
const assert=require("node:assert/strict")
const fs=require("node:fs"), path=require("node:path")
const url="https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=15&source=1"
const rows=(innerText,hrefs)=>({
  innerText,
  querySelector(q){return this.querySelectorAll(q)[0]},
  querySelectorAll(q){
    const token=q.match(/"(\w+=)"/)[1]
    return hrefs.filter(h=>h.includes(token)).map(h=>({href:h}))
  }
})
const targets="331.18 335.3 331.15 344.3 344.5 345.1 344.4 331.4 345.2 331.16 335.2 331.3 331.17 344.6 344.2 335.1 335.4".split(" ")
const doc={
  body:{innerText:"Summary\nDeaths\nInterrupts\nGear\nDeaths\nName\tKilling Blow\tTime\t\nNo data available in table\nInterrupts\n"},
  links:[],
  querySelectorAll(q){
    assert.equal(q,"tr")
    const view=new URL(current).searchParams
    if(!view.has("view"))return [["77758","Thrash"],["213771","Swipe"]].map(([id,name])=>
      rows(name+" Teach Me! 100% 1\t1",["?spell="+id]))
    if(view.get("type")==="casts"){
      if(view.has("eventstart"))return [rows("00:48.036\tCast\tSwipe",["?source=1","?spell=213771"])]
      return [rows("00:46.899\tCast\tThrash",["?source=1","?spell=77758"])]
    }
    if(view.get("type")==="damage-taken")
      return [rows("00:11.093\tFelwyrm 1 Melee Bear (A: 131586) (U: 527395, M: 395809, 75.05%)",
        ["?target=331","?target=331.1","?by=ability&source=1"])]
    if(view.get("ability")==="77758")return targets.map(id=>rows("00:46.900\tBear Thrash Enemy 43374",
        ["?source=1","?spell=77758","?source=1&target="+id.split(".")[0],"?source=1&target="+id]))
    return []
  }
}
const code=fs.readFileSync(path.join(__dirname,"browser.js"),"utf8")
const collect=require("node:vm").runInNewContext(code+"\ncollectReview",{URL,document:doc})
let current,record
const saved=[]
const locator={first(){return this},last(){return this},async waitFor(){},async count(){return 0}}
const inbox={url:async()=>"http://127.0.0.1:7777/localtest",playwright:{
  evaluate:async(_,n)=>n===undefined?"Saved "+saved.length+" batches locally":true,
  getByLabel:()=>({fill:async s=>{record=JSON.parse(s)}}),
  getByRole:()=>({click:async()=>saved.push(record)}),getByText:()=>locator}}
const tab={url:async()=>current,goto:async u=>{current=u},playwright:{
  evaluate:async(fn,arg)=>fn(arg),getByText:()=>locator,
  getByRole:(_,opts)=>opts.name==="Next Page >"?
    {...locator,count:async()=>Number(current.endsWith("type=casts&view=events")),
     click:async()=>{current+="&eventstart=13054416"}}:locator}}
async function test(){
  await collect(tab,inbox,url,false,[["thrash","damage-done&ability=77758"]])
  assert.deepEqual(saved.map(s=>s.kind),["summary","counts","casts","incoming","thrash"])
  assert.equal(saved[2].pages.length,2)
  assert.deepEqual(saved[3].pages[0][0].slice(2),["1",["331","331.1"]])
  assert.deepEqual(saved[4].pages[0][0].slice(2),["1/1/1",["331","331.18"]])
  process.stdout.write(JSON.stringify({kind:"bundle",pages:saved}))
}
test().catch(err=>{console.error(err);process.exitCode=1})
