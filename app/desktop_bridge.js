async (tools,root) => {
 const step=async action=>{
  let r=await tools.exec_command({workdir:root,cmd:'/opt/homebrew/opt/python@3.13/bin/python3.13 app/cloud_sync.py '+action,yield_time_ms:10000})
  while(r.session_id)r=await tools.write_stdin({session_id:r.session_id,chars:'',yield_time_ms:10000})
  if(r.exit_code)throw Error('cloud_sync failed at '+action.split(' ')[0])
  return JSON.parse(r.output)
 }
 const get=r=>{if(r.isError)throw Error('Desktop access unavailable');return JSON.parse(r.content[0].text)}
 const {run,since}=await step('begin')
 if(!/^[a-f0-9]{32}$/.test(run))throw Error('run')
 const write=async(name,data)=>{let r=await tools.apply_patch('*** Begin Patch\n*** Add File: '+root+'/.tmp/'+run+'/'+name+'.json\n+'+JSON.stringify(data).replace(/\u2028/g,'\\u2028').replace(/\u2029/g,'\\u2029')+'\n*** End Patch');if(r?.isError)throw Error('stage')}
 let rows=[]
 const lists=await Promise.allSettled([false,true].map(async archived=>{
  let cursor
  do{
   let p=get(await tools.mcp__codex_app__list_threads({mode:'history',source:'chatgpt',archived,limit:50,cursor}))
   for(let t of p.threads)if(t.status!=='active'&&t.updatedAt>=since)rows.push([t.id,t.updatedAt])
   if(!p.threads.length||p.threads.at(-1).updatedAt<since)break
   if(cursor&&cursor===p.nextCursor)throw Error('listing stalled')
   cursor=p.nextCursor
  }while(cursor)
 }))
 if(lists.some(r=>r.status==='rejected'))throw Error('Check desktop connection')
 await write('list',rows)
 let {ids}=await step('plan '+run)
 for(let start=0;start<ids.length;start+=3){
  let reads=await Promise.allSettled(ids.slice(start,start+3).map(async threadId=>{
   let pages=[],cursor
   do{
    let p=get(await tools.mcp__codex_app__read_thread({threadId,cursor,turnLimit:10,itemLimit:100,maxOutputCharsPerItem:20000,includeOutputs:false}))
    if(p.thread.id!==threadId||pages.length>=150)throw Error('Page limit or mismatch')
    pages.push(p)
    if(cursor&&cursor===p.page.nextCursor)throw Error('read stalled')
    cursor=p.page.nextCursor
   }while(cursor)
   return pages
  }))
  for(let [n,r] of reads.entries())if(r.status==='fulfilled')await write(start+n,r.value)
 }
 return await step('finish '+run)
}
