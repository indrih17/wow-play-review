// Use in the agent's browser REPL with authorized Playwright-style tabs.
// Reads rendered tables and optional Rage chart. A tab is {goto, url, playwright, ...}.
async function collectReview(tab, inbox, link, includeGuardian=true, extra=[], copyExport=false, graph=null) {
  const pw=tab.playwright, root=new URL(link)
  const digits=/^[1-9][0-9]*$/
  if(root.protocol!=="https:"||!/^([a-z0-9-]+\.)?warcraftlogs\.com$/.test(root.host)||
    !/^\/reports\/(view-anonymous\/)?[a-zA-Z0-9]{16}\/?$/.test(root.pathname)||
    root.username||root.password||root.hash||["source","fight"].some(k=>!digits.test(root.searchParams.get(k)))||
    [...root.searchParams.keys()].some(k=>!["source","fight","phase","start","end","target"].includes(k)||
      root.searchParams.getAll(k).length!==1))
    throw Error("Resolve an unambiguous HTTPS summary URL first")
  const saved=[]
  async function save(obj) {
    if(!/^http:\/\/127\.0\.0\.1:\d+\/[a-zA-Z0-9_-]+$/.test(await inbox.url())) throw Error("Use only your local inbox")
    const ui=inbox.playwright
    const n=Number((await ui.evaluate(()=>document.querySelector("p").innerText)).match(/\d+/)[0])
    const text=JSON.stringify(obj)
    await ui.getByLabel("Observed JSON").fill(text,{timeoutMs:15000})
    if(!await ui.evaluate(count=>document.querySelector("textarea").value.length===count,text.length))throw Error("Short transfer")
    await ui.getByRole("button",{name:"Save locally"}).click({timeoutMs:5000})
    await ui.getByText("Saved "+(n+1)+" batches locally",{exact:true}).waitFor({state:"visible",timeoutMs:12000})
    saved.push([obj.kind,obj.pages.length])
  }
  async function verify(expected=link, paged=false) {
    const current=new URL(await tab.url())
    const wanted=new URL(expected)
    if(current.origin!==root.origin||current.pathname!==root.pathname||current.hash||
       current.username||current.password) throw Error("Changed report scope")
    if(paged){
      for(const key of ["page","cursor","eventstart"]){
        const values=current.searchParams.getAll(key)
        if(values.length>1||values.length===1&&(!values[0]||key==="eventstart"&&!/^[0-9]+$/.test(values[0])))
          throw Error("Invalid page cursor")
        current.searchParams.delete(key)
      }
    }
    current.searchParams.sort()
    wanted.searchParams.sort()
    if(current.search!==wanted.search) throw Error("Changed report view or filters")
  }
  const loaded=()=>pw.getByText("CSV",{exact:true}).last().waitFor({state:"visible",timeoutMs:15000})
  const read=view=>pw.evaluate(view=>{
    const report=new URL(view)
    const params=a=>{
      const u=new URL(a.href,view)
      const query=u.searchParams
      if(u.hash)for(const [k,v] of new URL("?"+u.hash.slice(1).replace(/^\?/,""),view).searchParams)query.append(k,v)
      if((u.pathname.startsWith("/reports/")&&u.pathname.replace(/\/$/,"")!==report.pathname.replace(/\/$/,""))||
         query.getAll("fight").some(id=>id!==report.searchParams.get("fight")))
        throw Error("Row link belongs to another report or fight")
      for(const key of ["source","target"]){
        if(query.getAll(key).length>1||query.has(key)&&!/^(-1|\d+(?:\.\d+)?)$/.test(query.get(key)))
          throw Error("Ambiguous actor link")
      }
      return query
    }
    return Array.from(document.querySelectorAll("tr"))
      .filter(r=>/^\d+:\d+\.\d+/.test(r.innerText)).map(r=>{
        const sources=Array.from(r.querySelectorAll('a[href*="source="]'),params).filter(q=>q.has("source"))
        const targets=Array.from(r.querySelectorAll('a[href*="target="]'),params).filter(q=>q.has("target"))
        // A target link may repeat the selected player's source filter. It cannot
        // establish the caster or victim on its own.
        const outgoing=["casts","damage-done","healing","interrupts","dispels"].includes(report.searchParams.get("type"))
        const owner=outgoing?sources[0]:sources.at(-1)
        const actor=owner&&!owner.has("target") ? sources.map(q=>q.get("source")).join("/") : ""
        return [r.innerText.trimEnd(),r.querySelector('a[href*="spell="]')?.href.match(/spell=(\d+)/)?.[1]||"",
                actor,targets.map(q=>q.get("target"))]
      })
  },view)
  await tab.goto(link)
  const btn=pw.getByRole("link",{name:/Export to SimC/})
  if(copyExport) await btn.waitFor({state:"visible",timeoutMs:15000})
  else await pw.getByText(/Item Level:|Export to SimC|Killing Blow/).first().waitFor({state:"visible",timeoutMs:15000})
  await verify()
  const profile=await pw.evaluate(()=>{
    const s=document.body.innerText, links=Array.from(document.links)
    return {stats:s.split("Stats\n").at(-1).split("Talents")[0].slice(0,320),
      gear:s.split("Gear  Export to SimC").at(-1).split("Damage Done")[0].slice(0,2500),
      deaths:s.split("\nDeaths\n").at(-1)?.split("Interrupts")[0].slice(0,1200)??"",
      talents:links.find(x=>x.href.includes("/talent-calc/blizzard/"))?.href.split("/").at(-1),
      items:links.filter(x=>x.href.includes("?pcs=")).map(x=>[x.closest("tr")?.innerText.split("\t").slice(0,2),x.href])}
  })
  if(copyExport&&tab.clipboard){
    await btn.click({timeoutMs:5000})
    const t=await tab.clipboard.readText()
    if(t.startsWith("# Warcraft Logs: ")&&t.includes(root.pathname+"#fight="+root.searchParams.get("fight")+"\n")&&
      t.includes("talents="+profile.talents+"\n")) profile.export=t
  }
  await save({url:link,kind:"summary",pages:[profile],terminal:true})
  await tab.goto(link+"&type=casts")
  await loaded()
  await verify(link+"&type=casts")
  const counts=await pw.evaluate(()=>Array.from(document.querySelectorAll("tr"))
    .filter(x=>x.innerText.includes("Teach Me!")&&x.innerText.includes("%"))
    .map(x=>[x.innerText,x.querySelector('a[href*="spell="]')?.href.match(/spell=(\d+)/)?.[1]]))
  if(!counts.some(x=>x[1]))throw Error("Inspect English Casts table")
  await save({url:link,kind:"counts",pages:[counts],terminal:true})
  // Full review keeps outcome tables separate from canonical casts.
  const jobs=[["casts","casts"]]
  if(!/^(?:Name\s+Killing Blow\s+Time\s+)?No data(?: available in table)?$/i.test(profile.deaths.trim()))jobs.push(["death","deaths"])
  if(includeGuardian){
    for(const [name,id] of Object.entries({inc:102558,gore:93622,ironfur:192081,bear:5487,barkskin:22812,survival:61336}))
      if(!extra.some(([kind])=>kind===name))jobs.push([name,"auras&ability="+id])
    jobs.push(["rage","resources&spell=101"])
    for(const [name,id] of Object.entries({swipe:213771,thrash:77758,mangle:33917,ravage_hit:441605,raze_hit:400254}))
      if(counts.some(x=>x[1]===String(id)))jobs.push([name,"damage-done&ability="+id])
  }
  if(includeGuardian==="full"){
    const add=(name,filter)=>{
      if(!extra.some(([k])=>k===name))jobs.push([name,filter])
    }
    for(const [name,id] of Object.entries({dream:1308176,calling:1308647,claws:1301286,galactic:213708,ravage:441602}))
      add(name,"auras&ability="+id)
    const effects={auto:1,beam:414613,beam2:1270292,moon:164812,bleed:192090,wound:451177,maul:6807,morsel:1305374,fury:211545}
    for(const [name,id] of Object.entries(effects))add("rotation_"+name,"damage-done&ability="+id)
    for(const [name,id] of Object.entries({frenzy:22842,resilience:1278800,regen:8936}))
      add("rotation_"+name,"healing&ability="+id)
    for(const kind of ["interrupts","dispels"])add("rotation_"+kind,kind)
  }
  if(!extra.some(([kind])=>kind==="incoming")) jobs.push(["incoming","damage-taken"])
  for(const [kind,filter] of jobs.concat(extra)){
    const view=link+"&type="+filter.replace("&","&view=events&")+(filter.includes("&")?"":"&view=events")
    const obj={url:link,view,kind,pages:[],cursors:[]}
    const optional=!["casts","death"].includes(kind)
    await tab.goto(view)
    for(let n=0;n<150;n++){
      try {
        await loaded()
      } catch(error) {
        if(!optional||n!==0||!/timeout|timed out/i.test(String(error))) throw error
        await verify(view)
        obj.gap="table unavailable, verify manually"
        await save(obj)
        break
      }
      await verify(view,n>0)
      let rows=await read(view)
      const current=await tab.url()
      if(!rows.length&&n===0&&optional){
        obj.gap="empty or unavailable, verify manually"
        await save(obj)
        break
      }
      if(!rows.length||obj.cursors.includes(current)||obj.pages.some(p=>p.length===rows.length&&p[0][0]===rows[0][0]&&JSON.stringify(p)===JSON.stringify(rows)))
        throw Error("Stalled or empty page: "+kind)
      obj.cursors.push(current)
      obj.pages.push(rows)
      const next=pw.getByRole("link",{name:"Next Page >",exact:true})
      if(!await next.count()){
        obj.terminal=true
        await save(obj)
        break
      }
      await next.first().click({timeoutMs:8000})
      await pw.getByText(rows[0][0].split("\t")[0],{exact:true}).first().waitFor({state:"hidden",timeoutMs:7000}).catch(()=>{})
    }
    if(!obj.terminal&&!obj.gap)throw Error("Page cap: "+kind)
  }
  if(includeGuardian && graph){
    if(["start","end","phase","target"].some(k=>root.searchParams.has(k)))
      throw Error("Use scoped manual graph capture")
    const {origin,duration}=graph
    if(!Number.isSafeInteger(origin)||origin<0||!Number.isSafeInteger(duration)||duration<1)
      throw Error("Verify fight origin and duration in milliseconds")
    const pages=[]
    for(let start=0; start<duration; start+=55000){
      const end=Math.min(start+59000,duration)
      const view=link+"&type=resources&spell=101&start="+(origin+start)+"&end="+(origin+end)
      await tab.goto(view)
      await pw.locator('g.highcharts-series path[stroke-width="2"]').first().waitFor({state:"visible",timeoutMs:15000})
      await verify(view)
      const current=new URL(await tab.url())
      if([...new URL(view).searchParams].some(([k,v])=>current.searchParams.get(k)!==v))
        throw Error("Changed graph scope")
      const values=await pw.evaluate(({start,end})=>{
        const lines=document.querySelectorAll('g.highcharts-series path[stroke-width="2"]')
        if(lines.length!==1)throw Error("Verify a single Rage series")
        const line=lines[0], svg=line.closest("svg"), box=svg.querySelector("clipPath rect")
        const h=+box.getAttribute("height"),w=+box.getAttribute("width")
        const ys=[...svg.querySelectorAll("text")].filter(e=>/^\d+$/.test(e.textContent))
          .map(e=>[+e.textContent,+e.getAttribute("y")]).sort((a,b)=>a[0]-b[0])
        const scale=(ys[0][1]-ys[1][1])/(ys[1][0]-ys[0][0])
        if(ys[0][0]!==0||!(scale>0&&w>0&&h>0))throw Error("Verify Rage axis")
        const xy=line.getAttribute("d").split(/\s+/).filter(x=>x!=="M"&&x!=="L").map(Number)
        const result=[]
        for(let i=0;i<xy.length;i+=2){
          const t=start+Math.round(xy[i]*(end-start)/w), v=(h-xy[i+1])/scale
          if(!Number.isFinite(t+v)||Math.abs(v-Math.round(v))>.01)throw Error("Check grouping and zoom")
          if(t>=start&&t<=end)result.push([t,Math.round(v)])
        }
        return result
      },{start,end})
      pages.push({start,end,values})
      if(end===duration)break
    }
    await save({url:link,kind:"rage_graph",origin,pages,terminal:true})
  }
  return saved
}
