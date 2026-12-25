// Keeps only the program itself (page, scripts, styles, icons) so the app opens without a network.
// Answers of /api are never read or stored here. What the page itself keeps for recording without a network
// (src/offline.js) is removed at sign-out, except for entries that still have to be sent.
const CACHE='wealth-os-shell-2'
const PAGE='/'

self.addEventListener('install',event=>{self.skipWaiting();event.waitUntil(fresh().catch(()=>{}))})
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()))

// The page names its own hashed files: fetch those that are missing, drop those of older versions.
async function fresh(){
 const answer=await fetch(PAGE,{cache:'no-store'})
 if(answer.status>=500)throw new Error('server unavailable')
 if(!answer.ok||!(answer.headers.get('content-type')||'').includes('text/html'))return answer
 const cache=await caches.open(CACHE),html=await answer.clone().text(),wanted=[...html.matchAll(/(?:src|href)="(\/(?:assets|icons)\/[^"]+|\/manifest\.webmanifest)"/g)].map(m=>m[1])
 for(const path of wanted)if(!await cache.match(path)){const file=await fetch(path);if(file.ok)await cache.put(path,file)}
 await cache.put(PAGE,answer.clone())
 for(const request of await cache.keys()){const path=new URL(request.url).pathname;if(path!==PAGE&&!wanted.includes(path))await cache.delete(request)}
 for(const name of await caches.keys())if(name!==CACHE)await caches.delete(name)   // a former copy goes only once this one can open the app without a network
 return answer
}

self.addEventListener('fetch',event=>{
 const url=new URL(event.request.url)
 if(event.request.method!=='GET'||url.origin!==location.origin||url.pathname.startsWith('/api/'))return
 // The newest page whenever the server answers, so an update is never held back.
 if(event.request.mode==='navigate'){if(url.pathname===PAGE)event.respondWith(fresh().catch(async()=>await (await caches.open(CACHE)).match(PAGE)||await caches.match(PAGE)||Response.error()));return}
 if(url.pathname.startsWith('/assets/')||url.pathname.startsWith('/icons/'))event.respondWith(caches.match(event.request).then(hit=>hit||fetch(event.request)))
})
