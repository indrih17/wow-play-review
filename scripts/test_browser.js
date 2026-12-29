// Run with Node.js. The adapter only sees the local tab doubles below.
const assert=require("node:assert/strict")
const path=require("node:path")
const adapter=require("node:fs").readFileSync(path.join(__dirname,"browser.js"),"utf8")
const collectReview=require("node:vm").runInNewContext(adapter+"\ncollectReview",{URL})

// Stand-in for the documented browser interface. No navigation or HTTP.
const rootUrl="https://www.warcraftlogs.com/reports/AAAAAAAAAAAAAAAA?fight=2&source=3"
const waitFor=async()=>{}
const locator={waitFor,first(){return this},last(){return this},count:async()=>0}
async function probe(mode){
    let current="",record=null
    const saved=[]
    const inbox={
        url:async()=>"http://127.0.0.1:7777/localtest",
        playwright:{
            evaluate:async(_,n)=>n===undefined?"Saved "+saved.length+" batches locally":true,
            getByLabel:()=>({fill:async s=>{record=JSON.parse(s)}}),
            getByRole:()=>({click:async()=>saved.push(record)}),
            getByText:()=>locator
        }
    }
    const tab={
      url:async()=>current,
      goto:async url=>{
        current=url
        if(mode==="actor"&&url.includes("view=events")) current=url.replace("source=3","source=7")
        if(mode==="redirect"&&url.includes("ability=93622")) current=url.replace("ability=93622","ability=102558")
      },
      playwright:{
        getByText:()=>mode==="timeout"&&current.includes("ability=93622")
          ? {last:()=>({waitFor:async()=>{throw Error("Timeout waiting for CSV")}})} : locator,
        getByRole:()=>locator,
        evaluate:async()=>{
            if(current===rootUrl)return {deaths:"No data"}
            if(!current.includes("view=events"))return [["Teach Me! 100% 1\t1","33917"]]
            if(mode==="no-casts"&&current.includes("type=casts"))return []
            if(current.includes("type=auras")&&current.includes("93622")){
                if(mode==="empty")return []
                return [["0:00.500\tApply Buff\tGore","93622","3/3"]]
            }
            return [["0:01.000\tCast\tMangle","33917","3/5"]]
        }
      }
    }
    try{
      if(mode==="full")await collectReview(tab,inbox,rootUrl,"full")
      else if(mode==="guardian")await collectReview(tab,inbox,rootUrl,true)
      else await collectReview(tab,inbox,rootUrl,false,[["gore","auras&ability=93622"],["inc","auras&ability=102558"]])
    }
    catch(e){return {message:e.message,saved:saved.map(s=>s.kind)}}
    return saved
}

async function test(){
  for(const mode of ["redirect","actor"]){
    const failure=await probe(mode)
    assert.match(failure.message,/Changed report view or filters/)
    assert(!failure.saved.includes("gore"))
  }
  assert.match((await probe("no-casts")).message,/empty page: casts/)
  for(const mode of ["empty","timeout","ok"]){
    const saved=await probe(mode)
    assert.deepEqual(saved.map(x=>x.kind),["summary","counts","casts","incoming","gore","inc"])
    const gore=saved[4]
    assert.equal(Boolean(gore.gap),mode!=="ok")
    assert.equal(Boolean(gore.terminal),mode==="ok")
    assert.equal(saved[5].terminal,true)
  }
  const captured=await probe("guardian")
  assert(captured.some(s=>s.kind==="inc"&&s.view.includes("ability=102558")))
  const full=await probe("full")
  assert(full.some(s=>s.kind==="ravage"&&s.view.includes("auras&view=events&ability=441602")))
  assert(full.some(s=>s.kind==="rotation_wound"&&s.view.includes("ability=451177")))
  for(const key of ["dream","galactic","rotation_auto","rotation_beam","rotation_beam2","rotation_frenzy","rotation_interrupts","rotation_dispels"])
    assert.equal(full.filter(s=>s.kind===key).length,1)
  console.log("OK: 8 offline browser cases")
}
test().catch(error=>{console.error(error);process.exitCode=1})
